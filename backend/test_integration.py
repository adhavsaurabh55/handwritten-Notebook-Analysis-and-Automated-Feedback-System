
from src.evaluator import AnswerEvaluator

evaluator = AnswerEvaluator(backend="llm")

result = evaluator.evaluate(
    student_answer="The parrot wanted freedom and wanted to fly outside.",
    question="Why did the parrot want to leave the golden cage?",
    subject="english",
    model="meta",
    max_marks=2,
    reference_answer="The parrot wanted freedom and wanted to fly in the open sky.",
    marking_scheme=[
        {"point":"The parrot wanted freedom","marks":1},
        {"point":"The parrot wanted to fly in the open sky","marks":1}
    ],
    use_rag=False
)

print(result.model_dump_json(indent=2))
