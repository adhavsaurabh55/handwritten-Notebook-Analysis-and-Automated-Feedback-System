import csv
import io
import mimetypes
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from src.evaluator import EvaluationOutputError, MODEL_CHOICES
from src.llm_grader import ModelUnavailableError
from src.plagiarism import PlagiarismDetector
from src.syllabus import NoEvidenceError, validate_subject

from .. import models, schemas, services
from ..auth import require_teacher
from ..database import get_db
from .student import _answers_from_text, page_image_response, store_evaluation_report

router = APIRouter(prefix="/teacher", tags=["teacher"])
_detector = None


def _percentage(submission: models.Submission):
    marks = submission.final_marks
    if marks is None or not submission.max_marks:
        return None
    return marks / submission.max_marks * 100


def _needs_review(submission: models.Submission) -> bool:
    if submission.reviewed_at is not None:
        return False
    if submission.status in {"REVIEW_REQUIRED", "FAILED"}:
        return True
    evaluation = submission.evaluation or {}
    if evaluation.get("ocr_confidence_warning"):
        return True
    return any(answer.get("low_evidence") for answer in evaluation.get("answers", []))


def _get_submission(db: Session, submission_id: int) -> models.Submission:
    submission = db.query(models.Submission).filter(models.Submission.id == submission_id).first()
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found.")
    return submission


@router.get("/dashboard")
def get_teacher_dashboard(current_user: dict = Depends(require_teacher), db: Session = Depends(get_db)):
    submissions = db.query(models.Submission).all()
    total_students = db.query(models.User).filter(models.User.role == "student").count()
    percentages = [p for p in (_percentage(s) for s in submissions if s.status == "COMPLETED") if p is not None]
    return {
        "classStats": {
            "totalStudents": total_students,
            "totalSubmissions": len(submissions),
            "averageScore": round(sum(percentages) / len(percentages), 2) if percentages else 0,
            "pendingReviews": sum(_needs_review(s) or s.status == "PROCESSING" for s in submissions),
        }
    }


@router.get("/class-results", response_model=list[schemas.SubmissionResponse])
def get_class_results(current_user: dict = Depends(require_teacher), db: Session = Depends(get_db)):
    return db.query(models.Submission).order_by(models.Submission.created_at.desc()).all()


@router.put("/submissions/{submission_id}/review", response_model=schemas.SubmissionResponse)
def review_submission(
    submission_id: int,
    review: schemas.ReviewRequest,
    current_user: dict = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    submission = _get_submission(db, submission_id)
    if submission.status == "PROCESSING":
        raise HTTPException(status_code=409, detail="This submission is still being processed.")
    maximum = submission.max_marks or 5
    if review.marks > maximum:
        raise HTTPException(status_code=422, detail=f"Marks cannot exceed {maximum:g}.")
    teacher = db.query(models.User).filter(models.User.id == int(current_user["sub"])).first()
    submission.teacher_marks = review.marks
    submission.max_marks = maximum
    submission.teacher_comment = review.comment.strip() or None
    submission.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    submission.reviewed_by = teacher.name if teacher else "Teacher"
    if submission.status in {"REVIEW_REQUIRED", "FAILED"}:
        submission.status = "COMPLETED"
        submission.error_message = None
    db.commit()
    db.refresh(submission)
    return submission


@router.put("/submissions/{submission_id}/regrade", response_model=schemas.SubmissionResponse)
def regrade_submission(
    submission_id: int,
    body: schemas.RegradeRequest,
    current_user: dict = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    """Re-grade a submission with teacher-corrected OCR text while preserving the original OCR output & confidence."""
    submission = _get_submission(db, submission_id)
    if submission.status == "PROCESSING":
        raise HTTPException(status_code=409, detail="This submission is still being processed.")
    corrected_text = body.extracted_text.strip()
    question = (body.question if body.question is not None else submission.question) or ""
    chapter = (body.chapter if body.chapter is not None else submission.chapter) or ""
    model = (body.model or submission.model_choice or "auto").lower().replace("-", "_")
    if model not in MODEL_CHOICES:
        raise HTTPException(status_code=422, detail=f"Unknown model '{model}'. Choose one of: {', '.join(MODEL_CHOICES)}.")

    pairs = _answers_from_text(corrected_text, question, submission.default_max_marks or 5)
    if not pairs:
        raise HTTPException(
            status_code=422,
            detail="Provide a question or 'Q1: ... Answer: ...' labels so the corrected text can be graded.",
        )

    subject_key = submission.subject or "auto"
    if subject_key == "auto":
        identified = services.get_retriever().identify_subject_chapter(pairs[0]["question"] or corrected_text[:300], chapter)
        subject_key, chapter = identified["subject"], chapter or identified["chapter"]
    else:
        subject_key = validate_subject(subject_key)

    prev_eval = submission.evaluation or {}
    original_ocr_text = prev_eval["original_ocr_text"] if "original_ocr_text" in prev_eval else submission.extracted_text
    original_ocr_confidence = (
        prev_eval["original_ocr_confidence"] if "original_ocr_confidence" in prev_eval else submission.ocr_confidence
    )
    teacher = db.query(models.User).filter(models.User.id == int(current_user["sub"])).first()
    try:
        report = services.get_evaluator().evaluate_many(
            pairs, subject_key, chapter=chapter, ocr_confidence=1.0, model=model
        )
    except (NoEvidenceError, EvaluationOutputError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ModelUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    submission.subject = subject_key
    submission.chapter = chapter
    submission.question = question
    submission.model_choice = model
    submission.teacher_marks = None
    submission.reviewed_at = None
    submission.reviewed_by = None
    store_evaluation_report(
        db,
        submission,
        report,
        extra={
            "original_ocr_text": original_ocr_text,
            "original_ocr_confidence": original_ocr_confidence,
            "corrected_ocr_text": corrected_text,
            "ocr_corrected_by": teacher.name if teacher else "Teacher",
        },
    )
    db.commit()
    db.refresh(submission)
    return submission


@router.get("/submissions/{submission_id}/pdf")
def download_submission_pdf(submission_id: int, current_user: dict = Depends(require_teacher), db: Session = Depends(get_db)):
    submission = _get_submission(db, submission_id)
    path = Path(submission.pdf_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The original answer sheet is no longer available.")
    media_type = "application/pdf" if path.suffix.lower() == ".pdf" else mimetypes.guess_type(path.name)[0]
    return FileResponse(path, media_type=media_type or "application/octet-stream", filename=f"submission_{submission.id}{path.suffix.lower()}")


@router.get("/submissions/{submission_id}/page-image")
def get_teacher_submission_page_image(
    submission_id: int,
    page: int = Query(1, ge=1, le=20),
    current_user: dict = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    submission = _get_submission(db, submission_id)
    return page_image_response(submission.pdf_path, page)


@router.get("/analytics")
def get_class_analytics(current_user: dict = Depends(require_teacher), db: Session = Depends(get_db)):
    submissions = db.query(models.Submission).all()
    completed = [s for s in submissions if s.status == "COMPLETED" and _percentage(s) is not None]
    distribution = {"0-20": 0, "21-40": 0, "41-60": 0, "61-80": 0, "81-100": 0}
    by_subject = defaultdict(list)
    for submission in completed:
        percentage = _percentage(submission)
        by_subject[submission.subject].append(percentage)
        key = "0-20" if percentage <= 20 else "21-40" if percentage <= 40 else "41-60" if percentage <= 60 else "61-80" if percentage <= 80 else "81-100"
        distribution[key] += 1

    # How closely do AI marks agree with the teacher's final marks? (the validation the docs ask for)
    pairs = [(s.marks, s.teacher_marks, s.max_marks) for s in submissions if s.marks is not None and s.teacher_marks is not None and s.max_marks]
    agreement = {
        "reviewedCount": len(pairs),
        "meanAbsoluteErrorPercent": round(sum(abs(a - t) / m * 100 for a, t, m in pairs) / len(pairs), 1) if pairs else None,
        "exactMatchPercent": round(sum(abs(a - t) < 1e-9 for a, t, _ in pairs) / len(pairs) * 100, 1) if pairs else None,
        "withinOneMarkPercent": round(sum(abs(a - t) <= 1.0 + 1e-9 for a, t, _ in pairs) / len(pairs) * 100, 1) if pairs else None,
    }
    percentages = [_percentage(s) for s in completed]
    status_counts = defaultdict(int)
    for submission in submissions:
        status_counts[submission.status] += 1
    return {
        "distribution": distribution,
        "average": round(sum(percentages) / len(percentages), 2) if percentages else 0,
        "completedCount": len(completed),
        "bySubject": [
            {"subject": subject, "average": round(sum(v) / len(v), 2), "count": len(v)} for subject, v in sorted(by_subject.items())
        ],
        "statusCounts": dict(status_counts),
        "needsReview": sum(_needs_review(s) for s in submissions),
        "aiTeacherAgreement": agreement,
    }


def _detector_instance() -> PlagiarismDetector:
    global _detector
    if _detector is None:
        _detector = PlagiarismDetector()
    return _detector


@router.get("/plagiarism")
def check_plagiarism(current_user: dict = Depends(require_teacher), db: Session = Depends(get_db)):
    """Compare different students' answers to the same question across all evaluated submissions."""
    groups = defaultdict(list)
    for submission in db.query(models.Submission).filter(models.Submission.evaluation_json.isnot(None)).all():
        for answer in (submission.evaluation or {}).get("answers", []):
            text = (answer.get("student_answer") or "").strip()
            if len(text.split()) >= 5:
                key = (submission.subject, " ".join((answer.get("question") or "").lower().split()))
                groups[key].append(
                    {"student_name": submission.student_name or f"Student #{submission.student_id}", "student_id": submission.student_id,
                     "submission_id": submission.id, "answer": text, "question": answer.get("question")}
                )
    detector = _detector_instance()
    findings = []
    compared = 0
    for (subject, _), answers in groups.items():
        compared += len(answers)
        for pair in detector.flag_pairs(answers):
            a, b = answers[pair["index_a"]], answers[pair["index_b"]]
            if a["student_id"] == b["student_id"]:
                continue
            findings.append(
                {"subject": subject, "question": a["question"], "student_a": a["student_name"], "student_b": b["student_name"],
                 "submission_a": a["submission_id"], "submission_b": b["submission_id"], "similarity": pair["score"],
                 "word_overlap": pair["word_overlap"], "risk": pair["risk"], "answer_a": a["answer"], "answer_b": b["answer"]}
            )
    findings.sort(key=lambda item: item["similarity"], reverse=True)
    return {"answersCompared": compared, "findings": findings, "threshold": detector.threshold}


@router.get("/reports/summary")
def report_summary(current_user: dict = Depends(require_teacher), db: Session = Depends(get_db)):
    per_student = defaultdict(lambda: {"name": "", "email": "", "submissions": 0, "scores": []})
    for submission in db.query(models.Submission).all():
        row = per_student[submission.student_id]
        row["name"] = submission.student_name or f"Student #{submission.student_id}"
        row["email"] = submission.student.email if submission.student else ""
        row["submissions"] += 1
        if submission.status == "COMPLETED" and _percentage(submission) is not None:
            row["scores"].append(_percentage(submission))
    students = [
        {"studentId": sid, "name": r["name"], "email": r["email"], "submissions": r["submissions"],
         "completed": len(r["scores"]), "averagePercent": round(sum(r["scores"]) / len(r["scores"]), 1) if r["scores"] else None}
        for sid, r in per_student.items()
    ]
    students.sort(key=lambda r: (r["averagePercent"] is None, -(r["averagePercent"] or 0)))
    return {"students": students}


def _safe_cell(value):
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in {"=", "+", "-", "@"} else text  # block spreadsheet formula injection


@router.get("/reports/export.csv")
def export_csv(current_user: dict = Depends(require_teacher), db: Session = Depends(get_db)):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["submission_id", "student", "email", "subject", "chapter", "status", "ai_marks", "teacher_marks",
                     "final_marks", "max_marks", "percent", "ocr_confidence", "ocr_method", "reviewed_by", "submitted_at"])
    for s in db.query(models.Submission).order_by(models.Submission.id).all():
        percentage = _percentage(s)
        writer.writerow([_safe_cell(v) for v in [
            s.id, s.student_name, s.student.email if s.student else "", s.subject, s.chapter, s.status, s.marks, s.teacher_marks,
            s.final_marks, s.max_marks, "" if percentage is None else round(percentage, 1), s.ocr_confidence, s.ocr_method,
            s.reviewed_by, s.created_at.isoformat() if s.created_at else "",
        ]])
    return Response(
        buffer.getvalue(), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="class_report.csv"'},
    )
