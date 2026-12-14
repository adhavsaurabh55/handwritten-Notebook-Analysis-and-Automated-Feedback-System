import json
import logging
import mimetypes
import re
import uuid
from pathlib import Path
from statistics import mean

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from PIL import Image
from sqlalchemy.orm import Session

from src.evaluator import EvaluationOutputError, MODEL_CHOICES
from src.llm_grader import ModelUnavailableError
from src.ocr import OCRUnavailableError, pdf_page_count, render_pdf_page_png
from src.segmenter import QuestionSegmenter
from src.syllabus import IndexUnavailableError, NoEvidenceError, validate_subject

from .. import models, schemas, services
from ..auth import require_student
from ..config import SUBMISSION_DIR
from ..database import SessionLocal, get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/student", tags=["student"])
logger = logging.getLogger(__name__)
MAX_UPLOAD_SIZE = 20 * 1024 * 1024
IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}


def _own_submission(submission_id: int, user_id: int, db: Session) -> models.Submission:
    submission = (
        db.query(models.Submission)
        .filter(models.Submission.id == submission_id, models.Submission.student_id == user_id)
        .first()
    )
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found.")
    return submission


def _save_answer_sheet(file: UploadFile, destination: Path):
    suffix = Path(file.filename.replace("\\", "/")).suffix.lower() if file.filename else ""
    if suffix != ".pdf" and suffix not in IMAGE_FORMATS:
        raise HTTPException(status_code=422, detail="Upload a PDF, PNG, JPEG, or WEBP answer sheet.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    head = b""
    try:
        with destination.open("wb") as output:
            while chunk := file.file.read(1024 * 1024):
                if not head:
                    head = chunk[:5]
                size += len(chunk)
                if size > MAX_UPLOAD_SIZE:
                    raise HTTPException(status_code=413, detail="Answer sheets must be 20 MB or smaller.")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        file.file.close()
    if size == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="The uploaded answer sheet is empty.")
    if suffix == ".pdf":
        if not head.startswith(b"%PDF"):
            destination.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail="The uploaded file is not a valid PDF.")
    else:
        try:
            with Image.open(destination) as image:
                if image.format != IMAGE_FORMATS[suffix]:
                    raise HTTPException(status_code=422, detail="The image content does not match its file extension.")
                image.verify()
        except (OSError, Image.DecompressionBombError) as error:
            destination.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail="The uploaded answer-sheet image is invalid or too large.") from error


_MARKS_TAG = re.compile(r"[\(\[]\s*(\d{1,2}(?:\.5)?)\s*(?:marks?|m)?\s*[\)\]]\s*$|[\(\[]\s*(\d{1,2}(?:\.5)?)\s*(?:marks?)\s*[\)\]]", re.I)


def split_marks_tag(question: str, default_marks: float) -> tuple[str, float]:
    """'Define a noun. (3 marks)' -> ('Define a noun.', 3.0). Marks written in the notebook override the form default."""
    match = _MARKS_TAG.search(question)
    if not match:
        return question, default_marks
    value = float(match.group(1) or match.group(2))
    if value <= 0 or value > 20 or abs(value * 2 - round(value * 2)) > 1e-6:
        return question, default_marks
    return (question[: match.start()] + question[match.end():]).strip(" -:"), value


def _answers_from_text(text: str, supplied_question: str, default_marks: float = 5) -> list[dict]:
    segments = QuestionSegmenter().segment_questions_answers(text)
    q_nos = [segment["q_no"] for segment in segments]
    ans_bounds = [(segment["q_no"], bool(segment["answer"].strip())) for segment in segments]
    if any(
        segment["numbered"] and (not segment["question"].strip() or not segment["answer"].strip())
        for segment in segments
    ):
        logger.warning(
            "Segmentation failed: empty_question_or_answer_on_numbered_segment | q_nos=%s | ans_bounds=%s | text_preview=%r",
            q_nos, ans_bounds, (text or "")[:240],
        )
        return []
    explicit_numbers = [
        int(segment["q_no"])
        for segment in segments
        if segment["numbered"] and segment["q_no"].isdigit()
    ]
    if explicit_numbers:
        unique_explicit = sorted(set(explicit_numbers))
        all_numbers = [int(segment["q_no"]) for segment in segments if segment["q_no"].isdigit()]
        if (
            len(unique_explicit) != len(explicit_numbers)
            or len(set(all_numbers)) != len(all_numbers)
            or sorted(all_numbers) != list(range(min(all_numbers), max(all_numbers) + 1))
        ):
            logger.warning(
                "Segmentation failed: duplicate_or_non_contiguous_question_numbers | explicit=%s | all=%s | ans_bounds=%s",
                explicit_numbers, all_numbers, ans_bounds,
            )
            return []
    detected = []
    for segment in segments:
        question = segment["question"] or supplied_question
        if segment["answer"].strip() and question:
            question, marks = split_marks_tag(question, default_marks)
            detected.append({
                "question": question,
                "student_answer": segment["answer"],
                "max_marks": marks,
                "question_number": int(segment["q_no"]) if segment["q_no"].isdigit() else None,
            })
    if detected:
        logger.info("Segmented %d questions and %d answers | q_nos=%s", len(segments), len(detected), q_nos)
        return detected
    if supplied_question.strip():
        question, marks = split_marks_tag(supplied_question.strip(), default_marks)
        return [{"question": question, "student_answer": text.strip(), "max_marks": marks}]
    logger.warning("Segmentation failed: no_valid_qa_pairs | q_nos=%s | text_preview=%r", q_nos, (text or "")[:240])
    return []


def store_evaluation_report(db: Session, submission: models.Submission, report, extra: dict | None = None):
    """Persist EvaluationReport JSON, headline marks, and feedback while preserving original OCR metadata."""
    payload = report.model_dump()
    payload.setdefault("original_ocr_text", submission.extracted_text)
    payload.setdefault("original_ocr_confidence", submission.ocr_confidence)
    if extra:
        payload.update(extra)
    submission.evaluation_json = json.dumps(payload)
    submission.marks = report.marks_obtained
    submission.max_marks = report.maximum_marks
    submission.error_message = None
    for old in list(submission.feedback):
        db.delete(old)
    db.add(
        models.Feedback(
            submission_id=submission.id,
            criteria="Syllabus-grounded evaluation",
            text=report.teacher_feedback,
            score=report.marks_obtained,
        )
    )
    submission.status = "COMPLETED"


def page_image_response(pdf_path: str, page: int = 1) -> Response:
    """Return the original upload page for side-by-side OCR inspection."""
    path = Path(pdf_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The original answer sheet is no longer available.")
    image_type = IMAGE_FORMATS.get(path.suffix.lower())
    if image_type:
        if page != 1:
            raise HTTPException(status_code=422, detail="The uploaded image has only one page.")
        media_type = mimetypes.guess_type(path.name)[0] or f"image/{image_type.lower()}"
        return Response(
            content=path.read_bytes(),
            media_type=media_type,
            headers={"Cache-Control": "private, max-age=300", "X-Page-Count": "1"},
        )
    try:
        page_count = pdf_page_count(path)
        png = render_pdf_page_png(path, page_number=page)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300", "X-Page-Count": str(page_count)},
    )


def process_submission_task(submission_id: int, pdf_path: str, subject: str, question: str, chapter: str,
                            model: str = "auto", default_marks: float = 5):
    """Background job: OCR -> split into question/answer pairs -> grade -> store."""
    db = SessionLocal()
    try:
        submission = db.query(models.Submission).filter(models.Submission.id == submission_id).first()
        if not submission:
            return
        try:
            reader = services.get_reader()
            ocr = reader.read_pdf(pdf_path) if Path(pdf_path).suffix.lower() == ".pdf" else reader.read_image(pdf_path)
            submission.extracted_text = ocr.text
            submission.ocr_confidence = round(ocr.confidence, 4)
            submission.ocr_method = "+".join(ocr.methods)
            if not ocr.text:
                submission.status = "REVIEW_REQUIRED"
                submission.error_message = "No readable answer text was recognised. A teacher should review the original answer sheet."
                db.commit()
                return

            pairs = _answers_from_text(ocr.text, question, default_marks)
            if not pairs:
                logger.warning(
                    "Submission #%s marked REVIEW_REQUIRED | ocr_confidence=%.4f | text_len=%d",
                    submission.id, ocr.confidence, len(ocr.text or ""),
                )
                submission.status = "REVIEW_REQUIRED"
                submission.error_message = (
                    "Question and answer boundaries could not be identified reliably. Review the original answer sheet "
                    "or correct the recognized text before grading."
                )
                db.commit()
                return

            if subject == "auto":  # identify subject / chapter from the question (or the start of the answer text)
                probe = pairs[0]["question"] or ocr.text[:300]
                identified = services.get_retriever().identify_subject_chapter(probe, chapter)
                subject, chapter = identified["subject"], chapter or identified["chapter"]
                submission.subject, submission.chapter = subject, chapter
            report = services.get_evaluator().evaluate_many(
                pairs, validate_subject(subject), chapter=chapter, ocr_confidence=ocr.confidence, model=model
            )
            store_evaluation_report(db, submission, report)
            db.commit()
        except NoEvidenceError as error:
            submission.status = "REVIEW_REQUIRED"
            submission.error_message = f"{error} A teacher should review this answer."
            db.commit()
        except (OCRUnavailableError, IndexUnavailableError, EvaluationOutputError, ModelUnavailableError) as error:
            logger.warning("Submission %s failed: %s", submission_id, error)
            submission.status = "FAILED"
            submission.error_message = str(error)[:1000]
            db.commit()
        except Exception as error:  # never leave a submission stuck in PROCESSING
            logger.exception("Unexpected failure processing submission %s", submission_id)
            db.rollback()
            submission = db.query(models.Submission).filter(models.Submission.id == submission_id).first()
            submission.status = "FAILED"
            submission.error_message = f"Unexpected error: {str(error)[:900]}"
            db.commit()
    finally:
        db.close()


@router.post("/upload", status_code=202)
def upload_notebook(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    subject: str = Form("auto"),
    question: str = Form(""),
    chapter: str = Form(""),
    model: str = Form("auto"),
    max_marks: float = Form(5),
    current_user: dict = Depends(require_student),
    db: Session = Depends(get_db),
):
    try:
        subject_key = "auto" if subject.strip().lower() in {"auto", ""} else validate_subject(subject)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    model = (model or "auto").lower().replace("-", "_")
    if model not in MODEL_CHOICES:
        raise HTTPException(status_code=422, detail=f"Unknown model '{model}'. Choose one of: {', '.join(MODEL_CHOICES)}.")
    if not 0 < max_marks <= 20 or abs(max_marks * 2 - round(max_marks * 2)) > 1e-6:
        raise HTTPException(status_code=422, detail="Marks per question must be between 0.5 and 20 in steps of 0.5.")
    user_id = int(current_user["sub"])
    suffix = Path(file.filename.replace("\\", "/")).suffix.lower() if file.filename else ""
    file_path = SUBMISSION_DIR / f"{user_id}_{uuid.uuid4()}{suffix}"
    _save_answer_sheet(file, file_path)
    submission = models.Submission(
        student_id=user_id, pdf_path=str(file_path), status="PROCESSING", subject=subject_key,
        chapter=chapter.strip(), question=question.strip(), model_choice=model, default_max_marks=max_marks,
    )
    try:
        db.add(submission)
        db.commit()
        db.refresh(submission)
    except Exception:
        file_path.unlink(missing_ok=True)
        raise
    background_tasks.add_task(process_submission_task, submission.id, str(file_path), subject_key, question.strip(), chapter.strip(), model, max_marks)
    return {"message": "Upload received; OCR and syllabus-grounded grading started.", "submission_id": submission.id}


@router.post("/submissions/{submission_id}/retry", status_code=202)
def retry_submission(
    submission_id: int,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(require_student),
    db: Session = Depends(get_db),
):
    submission = _own_submission(submission_id, int(current_user["sub"]), db)
    if submission.status == "PROCESSING":
        raise HTTPException(status_code=409, detail="This submission is already being processed.")
    if submission.reviewed_at is not None:
        raise HTTPException(status_code=409, detail="A teacher has already reviewed this submission.")
    if not Path(submission.pdf_path).is_file():
        raise HTTPException(status_code=410, detail="The original PDF is no longer available; please upload again.")
    submission.status, submission.error_message = "PROCESSING", None
    db.commit()
    background_tasks.add_task(
        process_submission_task, submission.id, submission.pdf_path, submission.subject, submission.question or "",
        submission.chapter or "", submission.model_choice or "auto", submission.default_max_marks or 5,
    )
    return {"message": "Re-processing started.", "submission_id": submission.id}


@router.get("/submissions/{submission_id}/status", response_model=schemas.StatusResponse)
def get_submission_status(submission_id: int, current_user: dict = Depends(require_student), db: Session = Depends(get_db)):
    submission = _own_submission(submission_id, int(current_user["sub"]), db)
    return {"status": submission.status, "error_message": submission.error_message}


@router.get("/marks", response_model=list[schemas.SubmissionResponse])
def get_student_marks(current_user: dict = Depends(require_student), db: Session = Depends(get_db)):
    return (
        db.query(models.Submission)
        .filter(models.Submission.student_id == int(current_user["sub"]))
        .order_by(models.Submission.created_at.desc())
        .all()
    )


@router.get("/feedback/{submission_id}", response_model=schemas.SubmissionResponse)
def get_student_feedback(submission_id: int, current_user: dict = Depends(require_student), db: Session = Depends(get_db)):
    return _own_submission(submission_id, int(current_user["sub"]), db)


@router.get("/submissions/{submission_id}/page-image")
def get_student_submission_page_image(
    submission_id: int,
    page: int = Query(1, ge=1, le=20),
    current_user: dict = Depends(require_student),
    db: Session = Depends(get_db),
):
    submission = _own_submission(submission_id, int(current_user["sub"]), db)
    return page_image_response(submission.pdf_path, page)


@router.get("/dashboard")
def get_student_dashboard(current_user: dict = Depends(require_student), db: Session = Depends(get_db)):
    submissions = db.query(models.Submission).filter(models.Submission.student_id == int(current_user["sub"])).all()
    scores = [
        s.final_marks / s.max_marks * 100
        for s in submissions
        if s.status == "COMPLETED" and s.final_marks is not None and s.max_marks
    ]
    return {
        "totalSubmissions": len(submissions),
        "averageScore": round(mean(scores), 2) if scores else 0,
        "pendingReviews": sum(s.status in {"PROCESSING", "REVIEW_REQUIRED"} for s in submissions),
    }
