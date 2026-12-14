from fastapi import APIRouter, Depends, HTTPException

from src.evaluator import EvaluationOutputError
from src.llm_grader import ModelUnavailableError
from src.syllabus import NoEvidenceError

from .. import schemas, services
from ..auth import get_current_user

router = APIRouter(tags=["evaluation"])


@router.get("/models")
def list_models():
    """Grader choices for the UI: auto, Microsoft, Meta, rule-based - with availability and the reason if unavailable."""
    return {"models": services.get_evaluator().models(), "default": services.get_evaluator().default_choice()}


@router.post("/evaluate")
def evaluate(req: schemas.EvaluationRequest, current_user: dict = Depends(get_current_user)):
    """Grade typed answer text against the syllabus (no OCR). Any signed-in user may call it."""
    evaluator = services.get_evaluator()
    subject, chapter, identified = req.subject, req.chapter, None
    try:
        if subject.lower() in {"auto", ""}:
            identified = services.get_retriever().identify_subject_chapter(req.question, req.chapter)
            subject, chapter = identified["subject"], req.chapter or identified["chapter"]
        result = evaluator.evaluate(
            req.student_answer, req.question, subject, chapter=chapter, model=req.model, max_marks=req.max_marks,
            question_type=req.question_type, reference_answer=req.reference_answer,
        )
    except ModelUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except EvaluationOutputError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except NoEvidenceError as error:
        raise HTTPException(status_code=422, detail=f"{error} Try naming the chapter or rewording the question.") from error
    except (FileNotFoundError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except RuntimeError as error:  # includes IndexUnavailableError
        raise HTTPException(status_code=503, detail=str(error)) from error
    response = result.model_dump()
    response["identified"] = identified
    return response
