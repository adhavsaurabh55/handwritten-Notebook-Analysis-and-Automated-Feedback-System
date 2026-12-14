import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi import Response

from src.syllabus import new_document_id, validate_subject

from .. import services
from ..auth import require_teacher
from ..config import SYLLABUS_UPLOAD_DIR


router = APIRouter(prefix="/teacher/syllabus", tags=["syllabus"])
logger = logging.getLogger(__name__)
UPLOAD_ROOT = SYLLABUS_UPLOAD_DIR
MAX_PDF_SIZE = 50 * 1024 * 1024


def _retriever():
    return services.get_retriever()


def _safe_pdf_name(filename: str) -> str:
    name = Path((filename or "").replace("\\", "/")).name
    if not name or Path(name).suffix.lower() != ".pdf":
        raise HTTPException(status_code=422, detail="Only PDF chapter files are accepted.")
    return name


async def _save_pdf(file: UploadFile, destination: Path):
    _safe_pdf_name(file.filename or "")
    destination.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with destination.open("wb") as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_PDF_SIZE:
                    raise HTTPException(status_code=413, detail="Chapter PDFs must be 50 MB or smaller.")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    if size == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="The uploaded PDF is empty.")


def _is_managed_upload(path: Path) -> bool:
    try:
        path.resolve().relative_to(UPLOAD_ROOT.resolve())
        return True
    except ValueError:
        return False


def _index_document(document_id: str):
    try:
        with _retriever()._index_lock:
            _retriever().index_document(document_id)
    except Exception as error:
        logger.exception("Failed to index syllabus document %s", document_id)
        _retriever().fail_document(document_id, str(error))


@router.get("/{subject}/documents")
def list_syllabus_documents(
    subject: str,
    current_user: dict = Depends(require_teacher),
):
    try:
        return {"documents": _retriever().list_documents(subject)}
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/{subject}/documents", status_code=202)
async def upload_syllabus_document(
    subject: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    chapter: str = Form(...),
    current_user: dict = Depends(require_teacher),
):
    try:
        subject_key = validate_subject(subject)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if not chapter.strip():
        raise HTTPException(status_code=422, detail="A chapter name is required.")
    source_pdf = _safe_pdf_name(file.filename or "")
    document_id = new_document_id()
    destination = UPLOAD_ROOT / subject_key / f"{document_id}.pdf"
    await _save_pdf(file, destination)
    try:
        _retriever().create_document(
            document_id,
            subject_key,
            chapter.strip(),
            source_pdf,
            destination,
            managed=True,
        )
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    background_tasks.add_task(_index_document, document_id)
    return {
        "id": document_id,
        "subject": subject_key,
        "chapter": chapter.strip(),
        "source_pdf": source_pdf,
        "status": "queued",
    }


@router.put("/{subject}/documents/{document_id}", status_code=202)
async def update_syllabus_document(
    subject: str,
    document_id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    chapter: str = Form(...),
    current_user: dict = Depends(require_teacher),
):
    try:
        subject_key = validate_subject(subject)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    existing = _retriever().get_document(document_id)
    if existing is None or existing["subject"] != subject_key:
        raise HTTPException(status_code=404, detail="Syllabus document not found.")
    if not existing["managed"]:
        raise HTTPException(status_code=409, detail="Bundled chapter PDFs cannot be replaced here.")
    if not chapter.strip():
        raise HTTPException(status_code=422, detail="A chapter name is required.")
    source_pdf = _safe_pdf_name(file.filename or "")
    destination = UPLOAD_ROOT / subject_key / f"{uuid.uuid4()}.pdf"
    await _save_pdf(file, destination)
    background_tasks.add_task(
        _replace_syllabus_document,
        document_id,
        chapter.strip(),
        source_pdf,
        destination,
        Path(existing["file_path"]),
    )
    return {
        "id": document_id,
        "subject": subject_key,
        "chapter": chapter.strip(),
        "source_pdf": source_pdf,
        "status": "updating",
    }


def _replace_syllabus_document(
    document_id: str,
    chapter: str,
    source_pdf: str,
    new_path: Path,
    old_path: Path,
):
    try:
        _retriever().replace_document(document_id, chapter, source_pdf, new_path)
    except Exception as error:
        logger.exception("Failed to update syllabus document %s", document_id)
        _retriever().set_update_error(document_id, str(error))
        new_path.unlink(missing_ok=True)
        return
    if _is_managed_upload(old_path):
        old_path.unlink(missing_ok=True)


@router.delete("/{subject}/documents/{document_id}", status_code=204)
def delete_syllabus_document(
    subject: str,
    document_id: str,
    current_user: dict = Depends(require_teacher),
):
    try:
        subject_key = validate_subject(subject)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    document = _retriever().get_document(document_id)
    if document is None or document["subject"] != subject_key:
        raise HTTPException(status_code=404, detail="Syllabus document not found.")
    removed = _retriever().remove_document(document_id)
    if removed and removed["managed"] and _is_managed_upload(Path(removed["file_path"])):
        Path(removed["file_path"]).unlink(missing_ok=True)
    return Response(status_code=204)
