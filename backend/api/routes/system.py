from fastapi import APIRouter

from .. import services

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status")
def system_status():
    """Public health/status: which grader, OCR and embedding backends are active and how far indexing is."""
    from src.embeddings import get_encoder

    retriever = services.get_retriever()
    stats = retriever.stats()
    pending = sum(s["pending"] for s in stats["subjects"].values())
    return {
        "status": "ok",
        "grader": services.get_evaluator().describe(),
        "searchBackend": stats.get("search_backend"),
        "ocr": services.get_reader().describe(),
        "embeddings": stats["encoder"] or get_encoder().name,
        "syllabus": stats["subjects"],
        "syllabusIndexing": pending > 0,
    }
