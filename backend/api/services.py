"""Process-wide singletons shared by all routes (one syllabus index, one grader, one OCR reader)."""
import logging
import threading

from src.evaluator import AnswerEvaluator
from src.ocr import DocumentReader
from src.syllabus import SyllabusRetriever

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_retriever = None
_evaluator = None
_reader = None


def get_retriever() -> SyllabusRetriever:
    global _retriever
    with _lock:
        if _retriever is None:
            _retriever = SyllabusRetriever()
        return _retriever


def get_evaluator() -> AnswerEvaluator:
    global _evaluator
    retriever = get_retriever()
    with _lock:
        if _evaluator is None:
            _evaluator = AnswerEvaluator(syllabus_retriever=retriever)
        return _evaluator


def get_reader() -> DocumentReader:
    global _reader
    with _lock:
        if _reader is None:
            _reader = DocumentReader()
        return _reader


def reset_for_tests():
    global _retriever, _evaluator, _reader
    _retriever = _evaluator = _reader = None
