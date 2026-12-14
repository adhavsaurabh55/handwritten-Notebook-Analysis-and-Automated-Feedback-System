"""Answer-similarity (copying) detection. Uses the shared encoder, so it works offline with the hashing fallback."""
from typing import Dict, List, Optional

from src.embeddings import Encoder, get_encoder
from src.textutils import content_terms


class PlagiarismDetector:
    """Flags answer pairs that are semantically near-identical AND share most of their wording."""

    def __init__(self, encoder: Optional[Encoder] = None, threshold: Optional[float] = None):
        self._encoder = encoder
        self._threshold = threshold

    @property
    def encoder(self) -> Encoder:
        if self._encoder is None:
            self._encoder = get_encoder()
        return self._encoder

    @property
    def threshold(self) -> float:
        if self._threshold is not None:
            return self._threshold
        return 0.9 if "MiniLM" in self.encoder.name else 0.75

    @staticmethod
    def overlap(answer_a: str, answer_b: str) -> float:
        a, b = set(content_terms(answer_a)), set(content_terms(answer_b))
        return len(a & b) / len(a | b) if a and b else 0.0

    def similarity(self, answer_a: str, answer_b: str) -> float:
        if not answer_a.strip() or not answer_b.strip():
            return 0.0
        vectors = self.encoder.encode([answer_a, answer_b])
        return round(max(0.0, float(vectors[0] @ vectors[1])), 4)

    def flag_pairs(self, answers: List[Dict[str, str]]) -> List[Dict[str, object]]:
        flagged = []
        usable = [(i, a) for i, a in enumerate(answers) if a.get("answer", "").strip()]
        if len(usable) < 2:
            return flagged
        vectors = self.encoder.encode([a["answer"] for _, a in usable])
        similarities = vectors @ vectors.T
        for x in range(len(usable)):
            for y in range(x + 1, len(usable)):
                i, a = usable[x]
                j, b = usable[y]
                score = float(similarities[x, y])
                lexical = self.overlap(a["answer"], b["answer"])
                if score >= self.threshold and lexical >= 0.6:
                    percent = round(score * 100, 1)
                    flagged.append(
                        {
                            "student_a": a.get("student_name", f"student_{i + 1}"),
                            "student_b": b.get("student_name", f"student_{j + 1}"),
                            "score": percent,
                            "word_overlap": round(lexical * 100, 1),
                            "risk": "HIGH_RISK" if score >= min(0.98, self.threshold + 0.07) and lexical >= 0.8 else "SUSPICIOUS",
                            "index_a": i,
                            "index_b": j,
                        }
                    )
        return sorted(flagged, key=lambda item: item["score"], reverse=True)
