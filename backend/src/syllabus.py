"""Syllabus RAG store.

Chapter PDFs are split into topical passages, embedded and stored in SQLite together with
subject / chapter / topic / source PDF / page metadata. Retrieval is always scoped to one subject.
"""
import hashlib
import logging
import re
import sqlite3
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import numpy as np

try:
    import faiss as _faiss
except ImportError:  # pragma: no cover - numpy fallback keeps retrieval working
    _faiss = None

try:  # PyMuPDF >= 1.24 exposes `pymupdf`; older builds only expose `fitz`.
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz

from src.embeddings import Encoder, as_encoder, get_encoder
from src.locks import TESSERACT_LOCK
from src.paths import DEFAULT_INDEX_PATH, DEFAULT_PDF_DIR
from src.textutils import content_terms

logger = logging.getLogger(__name__)

SUBJECTS = {"english", "maths", "evs"}
SUBJECT_ALIASES = {
    "mathematics": "maths",
    "math": "maths",
    "environmentalstudies": "evs",
    "environmentalscience": "evs",
}


class NoEvidenceError(ValueError):
    """No syllabus passage was relevant enough to ground a grade."""


class IndexUnavailableError(RuntimeError):
    """The syllabus index is empty or does not match the active embedding model."""


@dataclass(frozen=True)
class SyllabusPassage:
    passage_id: int
    subject: str
    chapter: str
    topic: str
    page_number: int
    source_pdf: str
    text: str
    similarity: float

    def as_dict(self):
        return asdict(self)


def normalize_subject(subject: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "", (subject or "").lower())
    return SUBJECT_ALIASES.get(key, key)


def validate_subject(subject: str) -> str:
    normalized = normalize_subject(subject)
    if normalized not in SUBJECTS:
        raise ValueError(f"Unknown subject '{subject}'. Choose one of: {', '.join(sorted(SUBJECTS))}.")
    return normalized


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- text extraction / chunking
def _is_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 80 or len(stripped.split()) > 10:
        return False
    if re.match(r"^(chapter|unit|lesson|topic|section)\s+[\w.-]+", stripped, re.IGNORECASE):
        return True
    if stripped.endswith((".", "?", "!", ";", ",", ":")):
        return False
    letters = [char for char in stripped if char.isalpha()]
    return len(letters) > 3 and sum(char.isupper() for char in letters) / len(letters) > 0.75


def _split_long_text(text: str, max_words: int) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    chunks, current, word_count = [], [], 0
    for sentence in sentences:
        words = sentence.split()
        if not words:
            continue
        if len(words) > max_words:
            if current:
                chunks.append(" ".join(current))
                current, word_count = [], 0
            chunks.extend(" ".join(words[start : start + max_words]) for start in range(0, len(words), max_words))
            continue
        if current and word_count + len(words) > max_words:
            chunks.append(" ".join(current))
            current, word_count = [], 0
        current.append(sentence)
        word_count += len(words)
    if current:
        chunks.append(" ".join(current))
    return chunks


def split_semantic_chunks(text: str, max_words: int = 220) -> list[tuple[str, str]]:
    """Return (chunk_text, topic) pairs. A new chunk starts at every heading."""
    chunks: list[tuple[str, str]] = []
    topic = "General"
    current: list[str] = []
    current_words = 0

    def flush():
        nonlocal current, current_words
        body = " ".join(current).strip()
        if body:
            chunks.append((body, topic))
        current, current_words = [], 0

    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        if _is_heading(line):
            flush()
            topic = line
            current = [line]
            current_words = len(line.split())
            continue
        for paragraph in _split_long_text(line, max_words):
            paragraph_words = len(paragraph.split())
            if current and current_words + paragraph_words > max_words:
                carry = " ".join(current).split()[-35:]
                flush()
                current = ([topic] if topic != "General" else []) + carry
                current_words = len(current)
            current.append(paragraph)
            current_words += paragraph_words
    flush()
    return [(chunk, name) for chunk, name in chunks if len(chunk.split()) >= 8]


def extract_pdf_pages(pdf_path: Path, ocr_language: str = "eng") -> list[tuple[int, str]]:
    """Text per page. Pages without a text layer are OCRed when Tesseract is installed, else skipped."""
    extracted: list[tuple[int, str]] = []
    skipped_scans = 0
    with fitz.open(pdf_path) as document:
        if document.is_encrypted:
            raise ValueError(f"PDF is encrypted and cannot be indexed: {pdf_path.name}")
        for page_number, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
            if len(re.sub(r"\W", "", text)) < 20:
                try:
                    with TESSERACT_LOCK:  # Leptonica is not thread-safe
                        text_page = page.get_textpage_ocr(language=ocr_language, dpi=200, full=True)
                        text = page.get_text("text", textpage=text_page).strip()
                except Exception:  # Tesseract missing / language data missing / blank page
                    skipped_scans += 1
                    continue
            if text:
                extracted.append((page_number, text))
    if skipped_scans:
        logger.warning(
            "%s: %d page(s) had no text layer and could not be OCRed (install Tesseract to include them).",
            pdf_path.name,
            skipped_scans,
        )
    if not extracted:
        raise ValueError(
            f"No readable text found in PDF '{pdf_path.name}'. If it is scanned, install Tesseract OCR "
            "with English language data and retry."
        )
    return extracted


def derive_chapter_title(first_page_text: str, fallback: str) -> str:
    """Pick a human chapter title from a PDF's first page.

    Handles "1 Papa's Spectacles", "6. Every Drop Counts", "Chapter / Far and Near" and
    two-line titles such as "We the / Travellers - I". Falls back to the file name.
    """
    lines = [re.sub(r"\s+", " ", line).strip() for line in first_page_text.splitlines()]
    lines = [line for line in lines if line][:14]
    for line in lines:
        match = re.match(r"^\d{1,2}[.)]?\s+([A-Z][^.]{2,60})$", line)
        if match:
            return match.group(1).strip()

    connective = {"the", "a", "an", "of", "and", "to", "in", "on", "by", "for", "with", "at", "is"}
    skip = re.compile(r"^(let us|note for|textbook|reprint|about the|\d+$|\W+$)", re.IGNORECASE)
    saw_chapter_label = any(line.lower() == "chapter" for line in lines)
    chapter_number = next((line for line in lines if line.isdigit() and len(line) <= 2), None)

    def looks_like_title(line: str) -> bool:
        words = line.split()
        return (
            1 <= len(words) <= 7
            and len(line) <= 60
            and line[0].isalpha()
            and not skip.match(line)
            and not line.lower() == "chapter"
            and not line.endswith((".", ",", ";", ":"))
        )

    for index, line in enumerate(lines):
        if not looks_like_title(line):
            continue
        words = line.split()
        if words[-1].lower() in connective:
            if index + 1 < len(lines) and len(lines[index + 1].split()) <= 4 and len(words) <= 5:
                return f"{line} {lines[index + 1]}"
            continue  # a sentence fragment, not a title
        if saw_chapter_label and len(words) > 5:
            continue
        return line
    if saw_chapter_label and chapter_number:
        return f"Chapter {chapter_number}"
    return fallback


# ---------------------------------------------------------------- retriever
class SyllabusRetriever:
    def __init__(
        self,
        pdf_dir: Path = DEFAULT_PDF_DIR,
        index_path: Path = DEFAULT_INDEX_PATH,
        encoder: Optional[Callable | Encoder] = None,
    ):
        self.pdf_dir = Path(pdf_dir)
        self.index_path = Path(index_path)
        self._encoder = as_encoder(encoder) if encoder is not None else None
        self._index_lock = threading.RLock()
        self._cache: dict[str, tuple] = {}
        self._initialize_store()

    # -- encoder ------------------------------------------------------------
    @property
    def encoder(self) -> Encoder:
        if self._encoder is None:
            self._encoder = get_encoder()
        return self._encoder

    # -- storage ------------------------------------------------------------
    def _connect(self):
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.index_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def _initialize_store(self):
        connection = self._connect()
        try:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS documents (
                        id TEXT PRIMARY KEY, subject TEXT NOT NULL, chapter TEXT NOT NULL,
                        source_pdf TEXT NOT NULL, file_path TEXT NOT NULL, managed INTEGER NOT NULL,
                        status TEXT NOT NULL, error TEXT, chunk_count INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS documents_subject_idx ON documents(subject);
                    CREATE TABLE IF NOT EXISTS chunks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                        subject TEXT NOT NULL, chapter TEXT NOT NULL, topic TEXT NOT NULL,
                        page_number INTEGER NOT NULL, source_pdf TEXT NOT NULL,
                        text TEXT NOT NULL, embedding BLOB NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS chunks_subject_idx ON chunks(subject);
                    """
                )
        finally:
            connection.close()

    def _execute(self, sql: str, params: tuple = ()):
        connection = self._connect()
        try:
            with connection:
                connection.execute(sql, params)
        finally:
            connection.close()

    def _get_meta(self, key: str, default: str = "") -> str:
        connection = self._connect()
        try:
            row = connection.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        finally:
            connection.close()
        return row["value"] if row else default

    def _set_meta(self, key: str, value: str):
        self._execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))

    def _bump_version(self):
        self._set_meta("version", str(int(self._get_meta("version", "0") or 0) + 1))

    def _requeue_all(self, reason: str):
        logger.warning("Re-indexing syllabus: %s", reason)
        connection = self._connect()
        try:
            with connection:
                connection.execute("DELETE FROM chunks")
                connection.execute("UPDATE documents SET status='queued', chunk_count=0, error=NULL")
        finally:
            connection.close()
        self._bump_version()

    def _record_encoder(self):
        """If the index was built with another embedding model, queue every document for re-indexing."""
        stored = self._get_meta("encoder")
        current = self.encoder.name
        if stored and stored != current:
            self._requeue_all(f"embedding model changed ({stored} -> {current})")
        self._set_meta("encoder", current)

    # -- document registry --------------------------------------------------
    def create_document(self, document_id: str, subject: str, chapter: str, source_pdf: str, file_path: Path, managed: bool = True):
        subject = validate_subject(subject)
        now = _utc_now()
        self._execute(
            """
            INSERT INTO documents (id, subject, chapter, source_pdf, file_path, managed, status, error, chunk_count, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'queued', NULL, 0, ?, ?)
            ON CONFLICT(id) DO UPDATE SET subject=excluded.subject, chapter=excluded.chapter,
                source_pdf=excluded.source_pdf, file_path=excluded.file_path, managed=excluded.managed,
                status='queued', error=NULL, updated_at=excluded.updated_at
            """,
            (document_id, subject, chapter, source_pdf, str(Path(file_path).resolve()), int(managed), now, now),
        )

    def register_bundled(self, subject: str) -> int:
        """Register bundled chapter PDFs as documents (fast; no indexing). Returns newly registered count."""
        subject = validate_subject(subject)
        subject_dir = self.pdf_dir / subject
        if not subject_dir.is_dir():
            return 0
        added = 0
        for pdf_path in sorted(subject_dir.rglob("*.pdf")):
            document_id = hashlib.sha256(f"bundled:{subject}/{pdf_path.name}".encode()).hexdigest()
            existing = self.get_document(document_id)
            if existing:
                if existing["file_path"] != str(pdf_path.resolve()):  # project folder was moved
                    self._execute("UPDATE documents SET file_path=? WHERE id=?", (str(pdf_path.resolve()), document_id))
                continue
            chapter = pdf_path.stem.replace("_", " ").replace("-", " ").strip()
            self.create_document(document_id, subject, chapter, pdf_path.name, pdf_path, managed=False)
            added += 1
        return added

    def _build_document_chunks(self, file_path: Path, subject: str, chapter: str, source_pdf: str, detect_title: bool):
        pages = extract_pdf_pages(file_path)
        if detect_title:
            chapter = derive_chapter_title(pages[0][1], chapter)
        page_chunks = [
            {"subject": subject, "chapter": chapter, "topic": topic, "page_number": page_number, "text": text}
            for page_number, page_text in pages
            for text, topic in split_semantic_chunks(page_text)
        ]
        for item in page_chunks:
            if item["topic"] == "General":
                item["topic"] = chapter
        if not page_chunks:
            raise ValueError(f"No useful passages could be extracted from '{source_pdf}'.")
        return chapter, page_chunks

    def _store_chunks(self, document_id: str, chapter: str, source_pdf: str, file_path: Path, page_chunks: list[dict]) -> int:
        self._record_encoder()
        vectors = self.encoder.encode([f"{chapter}\n{c['topic']}\n{c['text']}" for c in page_chunks])
        if vectors.shape[0] != len(page_chunks):
            raise ValueError("The embedding model returned an unexpected number of vectors.")
        connection = self._connect()
        try:
            with connection:
                connection.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
                connection.executemany(
                    """INSERT INTO chunks (document_id, subject, chapter, topic, page_number, source_pdf, text, embedding)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    [
                        (document_id, c["subject"], chapter, c["topic"], c["page_number"], source_pdf, c["text"],
                         vector.astype(np.float32).tobytes())
                        for c, vector in zip(page_chunks, vectors)
                    ],
                )
                connection.execute(
                    """UPDATE documents SET chapter=?, source_pdf=?, file_path=?, status='ready', error=NULL,
                       chunk_count=?, updated_at=? WHERE id=?""",
                    (chapter, source_pdf, str(Path(file_path).resolve()), len(page_chunks), _utc_now(), document_id),
                )
        finally:
            connection.close()
        self._bump_version()
        return len(page_chunks)

    def index_document(self, document_id: str) -> int:
        document = self.get_document(document_id)
        if document is None:
            raise FileNotFoundError(f"Syllabus document '{document_id}' was not found.")
        subject = validate_subject(document["subject"])
        chapter, page_chunks = self._build_document_chunks(
            Path(document["file_path"]), subject, document["chapter"], document["source_pdf"],
            detect_title=not document["managed"],
        )
        return self._store_chunks(document_id, chapter, document["source_pdf"], Path(document["file_path"]), page_chunks)

    def replace_document(self, document_id: str, chapter: str, source_pdf: str, file_path: Path) -> int:
        document = self.get_document(document_id)
        if document is None:
            raise FileNotFoundError(f"Syllabus document '{document_id}' was not found.")
        subject = validate_subject(document["subject"])
        chapter, page_chunks = self._build_document_chunks(Path(file_path), subject, chapter, source_pdf, detect_title=False)
        return self._store_chunks(document_id, chapter, source_pdf, Path(file_path), page_chunks)

    def set_update_error(self, document_id: str, error: str):
        self._execute("UPDATE documents SET error=?, updated_at=? WHERE id=?", (error[:1000], _utc_now(), document_id))

    def fail_document(self, document_id: str, error: str):
        self._execute(
            "UPDATE documents SET status='failed', error=?, updated_at=? WHERE id=?", (error[:1000], _utc_now(), document_id)
        )

    def list_pending(self, subject: str) -> list[str]:
        connection = self._connect()
        try:
            return [
                row["id"]
                for row in connection.execute(
                    "SELECT id FROM documents WHERE subject=? AND status IN ('queued','processing') ORDER BY source_pdf",
                    (subject,),
                )
            ]
        finally:
            connection.close()

    def index_pending(self, subject: Optional[str] = None) -> dict:
        """Index every queued document (bundled or uploaded). Safe to call concurrently."""
        subjects = [validate_subject(subject)] if subject else sorted(SUBJECTS)
        done = failed = 0
        with self._index_lock:
            self._record_encoder()
            for name in subjects:
                self.register_bundled(name)
                for document_id in self.list_pending(name):
                    try:
                        self._execute("UPDATE documents SET status='processing' WHERE id=?", (document_id,))
                        self.index_document(document_id)
                        done += 1
                    except Exception as error:
                        logger.exception("Failed to index document %s", document_id)
                        self.fail_document(document_id, str(error))
                        failed += 1
        return {"indexed": done, "failed": failed}

    def list_documents(self, subject: str) -> list[dict]:
        subject = validate_subject(subject)
        self.register_bundled(subject)
        connection = self._connect()
        try:
            rows = connection.execute(
                """SELECT id, subject, chapter, source_pdf, managed, status, error, chunk_count, created_at, updated_at
                   FROM documents WHERE subject=? AND status != 'removed' ORDER BY managed DESC, source_pdf""",
                (subject,),
            ).fetchall()
        finally:
            connection.close()
        return [{**dict(row), "managed": bool(row["managed"])} for row in rows]

    def get_document(self, document_id: str) -> Optional[dict]:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT id, subject, chapter, source_pdf, file_path, managed, status, error, chunk_count FROM documents WHERE id=?",
                (document_id,),
            ).fetchone()
        finally:
            connection.close()
        return {**dict(row), "managed": bool(row["managed"])} if row else None

    def remove_document(self, document_id: str) -> Optional[dict]:
        connection = self._connect()
        try:
            with connection:
                row = connection.execute("SELECT id, file_path, managed FROM documents WHERE id=?", (document_id,)).fetchone()
                if row is None:
                    return None
                if row["managed"]:
                    connection.execute("DELETE FROM documents WHERE id=?", (document_id,))
                else:  # bundled PDF: keep a tombstone so it is not silently re-registered on the next start
                    connection.execute("DELETE FROM chunks WHERE document_id=?", (document_id,))
                    connection.execute("UPDATE documents SET status='removed', chunk_count=0 WHERE id=?", (document_id,))
        finally:
            connection.close()
        self._bump_version()
        return dict(row)

    def stats(self) -> dict:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT subject, status, COUNT(*) AS documents, COALESCE(SUM(chunk_count),0) AS chunks FROM documents WHERE status != 'removed' GROUP BY subject, status"
            ).fetchall()
        finally:
            connection.close()
        result = {s: {"ready": 0, "pending": 0, "failed": 0, "passages": 0} for s in sorted(SUBJECTS)}
        for row in rows:
            bucket = result.setdefault(row["subject"], {"ready": 0, "pending": 0, "failed": 0, "passages": 0})
            key = "ready" if row["status"] == "ready" else "failed" if row["status"] == "failed" else "pending"
            bucket[key] += row["documents"]
            bucket["passages"] += row["chunks"]
        return {"encoder": self._get_meta("encoder") or None, "search_backend": self.search_backend, "subjects": result}

    # -- retrieval ----------------------------------------------------------
    @property
    def search_backend(self) -> str:
        return "faiss" if _faiss is not None else "numpy"

    def _subject_matrix(self, subject: str):
        """Per-subject (meta, matrix, stems, faiss index). Rebuilt only for a subject whose documents changed."""
        version = int(self._get_meta("version", "0") or 0)
        cached = self._cache.get(subject)
        if cached and cached[0] == version:
            return cached
        connection = self._connect()
        try:
            rows = connection.execute(
                """SELECT chunks.id, chunks.subject, chunks.chapter, chunks.topic, chunks.page_number,
                          chunks.source_pdf, chunks.text, chunks.embedding
                   FROM chunks JOIN documents ON documents.id=chunks.document_id
                   WHERE chunks.subject=? AND documents.status='ready'""",
                (subject,),
            ).fetchall()
        finally:
            connection.close()
        if not rows:
            return None
        matrix = np.ascontiguousarray(np.stack([np.frombuffer(row["embedding"], dtype=np.float32) for row in rows]))
        meta = [{key: row[key] for key in row.keys() if key != "embedding"} for row in rows]
        stems = [set(content_terms(f"{item['topic']} {item['text']}")) for item in meta]
        index = None
        if _faiss is not None:
            index = _faiss.IndexFlatIP(matrix.shape[1])  # exact inner product == cosine (vectors are L2-normalised)
            index.add(matrix)
        self._cache[subject] = (version, meta, matrix, stems, index)
        return self._cache[subject]

    def _ranked_candidates(self, subject: str, chapter: str, question: str, limit: int):
        """Hybrid ranking of one subject's passages: vector similarity + keyword overlap + chapter hint."""
        self.register_bundled(subject)
        self._record_encoder()  # re-queues everything if the embedding model changed since indexing
        if self.list_pending(subject):
            self.index_pending(subject)  # first use: index synchronously (serialised by the lock)
        cached = self._subject_matrix(subject)
        if cached is None:
            raise IndexUnavailableError(
                f"No indexed syllabus PDFs found for subject '{subject}'. "
                "Add chapter PDFs under ncert_data/ or upload them from the teacher Syllabus page."
            )
        _, meta, matrix, stems, index = cached
        query_vector = self.encoder.encode([f"{chapter}\n{question}".strip()])[0]
        if matrix.shape[1] != query_vector.shape[0]:
            raise IndexUnavailableError("Stored syllabus embeddings do not match the active embedding model; re-run indexing.")
        chapter_key = chapter.casefold().strip()
        if index is not None:
            k = min(len(meta), max(60, limit * 12))
            sims, ids = index.search(query_vector[None, :].astype(np.float32), k)
            pool = {int(i): float(v) for i, v in zip(ids[0], sims[0]) if i >= 0}
        else:
            all_sims = matrix @ query_vector
            top = np.argsort(-all_sims)[: min(len(meta), max(60, limit * 12))]
            pool = {int(i): float(all_sims[i]) for i in top}
        if chapter_key:  # always consider the chapter the student named, even if its vectors rank lower
            for i, item in enumerate(meta):
                name = item["chapter"].casefold()
                if i not in pool and (chapter_key in name or name in chapter_key):
                    pool[i] = float(matrix[i] @ query_vector)
        query_terms = set(content_terms(question)) | set(content_terms(chapter))
        ranked = []
        for i, cosine in pool.items():
            lexical = len(query_terms & stems[i]) / len(query_terms) if query_terms else 0.0
            name = meta[i]["chapter"].casefold()
            boost = 0.08 if chapter_key and (chapter_key in name or name in chapter_key) else 0.0
            ranked.append({"index": i, "cosine": cosine, "lexical": lexical, "score": cosine + 0.25 * lexical + boost})
        ranked.sort(key=lambda row: row["score"], reverse=True)
        return ranked, meta, matrix, stems

    def retrieve(
        self,
        subject: str,
        chapter: str,
        question: str,
        top_k: int = 5,
        minimum_similarity: Optional[float] = None,
        diversity: float = 0.25,
    ) -> list[SyllabusPassage]:
        """Top passages for a question, with near-duplicates (overlapping chunks) removed and diversity (MMR) applied."""
        subject = validate_subject(subject)
        if not question.strip() and not chapter.strip():
            raise ValueError("A chapter or question is required to retrieve syllabus context.")
        ranked, meta, matrix, stems = self._ranked_candidates(subject, chapter, question, top_k)
        threshold = self.encoder.min_similarity if minimum_similarity is None else minimum_similarity
        # A known chapter is a scope, not merely a ranking boost.
        chapter_key = chapter.casefold().strip()
        exact = {i for i, item in enumerate(meta) if item["chapter"].casefold().strip() == chapter_key} if chapter_key else set()
        if exact:
            ranked = [row for row in ranked if row["index"] in exact]
        candidates = [row for row in ranked if row["cosine"] >= threshold]

        selected: list[dict] = []
        for row in candidates:
            if len(selected) >= top_k:
                break
            terms = stems[row["index"]]
            duplicate = any(
                terms and stems[chosen["index"]] and len(terms & stems[chosen["index"]]) / len(terms | stems[chosen["index"]]) >= 0.6
                for chosen in selected
            )
            if duplicate:
                continue
            if selected and diversity:  # MMR: prefer passages that add something new
                redundancy = max(float(matrix[row["index"]] @ matrix[c["index"]]) for c in selected)
                if row["score"] - diversity * redundancy < 0.5 * candidates[0]["score"] - diversity:
                    continue
            selected.append(row)

        results = []
        for row in selected:
            item = meta[row["index"]]
            results.append(
                SyllabusPassage(
                    passage_id=int(item["id"]), subject=item["subject"], chapter=item["chapter"], topic=item["topic"],
                    page_number=int(item["page_number"]), source_pdf=item["source_pdf"], text=item["text"],
                    similarity=float(row["cosine"]),
                )
            )
        if not results:
            raise NoEvidenceError(f"No relevant syllabus passage found for '{chapter or question}' in {subject}.")
        return results

    def chapter_passages(self, subject: str, chapter: str, limit: int = 60) -> list[SyllabusPassage]:
        """Every indexed passage of one chapter (for broad questions whose answer may come from anywhere in the chapter)."""
        subject = validate_subject(subject)
        cached = self._subject_matrix(subject)
        if cached is None:
            return []
        _, meta, _, _, _ = cached
        key = chapter.casefold().strip()
        rows = [m for m in meta if m["chapter"].casefold().strip() == key]
        rows.sort(key=lambda m: (m["source_pdf"], m["page_number"], m["id"]))
        return [
            SyllabusPassage(int(m["id"]), m["subject"], m["chapter"], m["topic"], int(m["page_number"]), m["source_pdf"], m["text"], 0.0)
            for m in rows[:limit]
        ]

    def evidence_strength(self, passages: list[SyllabusPassage]) -> float:
        """0..1 confidence that the retrieved passages really relate to the question (used to flag weak grounding)."""
        if not passages:
            return 0.0
        low, high = self.encoder.min_similarity, self.encoder.paraphrase_threshold
        return float(np.clip((max(p.similarity for p in passages) - low) / max(high - low, 1e-6), 0.0, 1.0))

    def identify_subject_chapter(self, question: str, chapter_hint: str = "", subjects: Optional[list[str]] = None) -> dict:
        """Which subject / chapter does this question belong to? Scores every subject's best passages."""
        names = [validate_subject(s) for s in (subjects or sorted(SUBJECTS))]
        scores: dict[str, float] = {}
        best: dict[str, list] = {}
        for name in names:
            try:
                ranked, meta, _, _ = self._ranked_candidates(name, chapter_hint, question, 5)
            except IndexUnavailableError:
                continue
            top = ranked[:3]
            if top:
                scores[name] = sum(row["score"] for row in top) / len(top)
                best[name] = [meta[row["index"]] for row in ranked[:5]]
        if not scores:
            raise NoEvidenceError("Could not match the question to any indexed subject.")
        order = sorted(scores, key=scores.get, reverse=True)
        subject = order[0]
        margin = scores[subject] - (scores[order[1]] if len(order) > 1 else 0.0)
        chapter_votes: dict[str, float] = {}
        for rank, item in enumerate(best[subject]):
            chapter_votes[item["chapter"]] = chapter_votes.get(item["chapter"], 0.0) + 1.0 / (rank + 1)
        chapter = max(chapter_votes, key=chapter_votes.get)
        needs_review = margin < 0.05
        if subject == "maths" and not chapter_hint:
            # Ground chapter selection in actual indexed chapter contents rather than letting generic number vectors default to Fractions.
            try:
                _, all_meta, _, _ = self._ranked_candidates("maths", "", question, 200)
                indexed_chapters = {m["chapter"] for m in all_meta}
                ql = (question or "").lower()
                picked = None
                if re.search(r"\b(?:kg|kgs|kilograms?|g|gm|gms|grams?)\b", ql):
                    picked = next((c for c in ("Iron Almirah – 40 g",) if c in indexed_chapters), None)
                elif re.search(r"\b(?:ml|millilitres?|milliliters?|litres?|liters?)\b", ql):
                    picked = next((c for c in ("The Dairy Farm", "Iron Almirah – 40 g") if c in indexed_chapters), None)
                elif re.search(r"\b(?:dividend|divisor|quotient|divid(?:e|ed))\b|÷", ql) or (
                    re.search(r"\d+\s*/\s*\d+", ql)
                    and re.search(r"\b(?:calculate|solve|compute|evaluate|find)\b", ql)
                    and not re.search(r"\b(?:fraction|numerator|denominator|half|quarter|third|equivalent)\b", ql)
                ):
                    picked = next((c for c in ("Dividend (N) Divisor (D) Quotient (Q)",) if c in indexed_chapters), None)
                elif re.search(r"\b(?:fraction|numerator|denominator|half|halves|quarter|third|equivalent)\b", ql) or re.search(r"\d+\s*/\s*\d+\s*[+\-×*]", ql):
                    picked = next((c for c in ("Fractions",) if c in indexed_chapters), None)
                if picked:
                    chapter = picked
                    needs_review = False
            except IndexUnavailableError:
                pass
        return {"subject": subject, "chapter": chapter, "confidence": round(float(margin), 4),
                "needs_review": needs_review,
                "scores": {k: round(float(v), 4) for k, v in scores.items()}}


def new_document_id() -> str:
    return str(uuid.uuid4())
