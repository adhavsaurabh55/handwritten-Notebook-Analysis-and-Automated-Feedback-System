"""Microsoft + Meta integration: adapter compatibility, sequential loading, identical prompts, output validation.
No real model is loaded: the LLM layer is replaced by fakes. (Real-model checks are scripts/verify_models.py.)"""
import hashlib
import json

import pytest

from src import llm_grader, model_registry
from src.embeddings import HashingEncoder
from src.evaluator import AnswerEvaluator, EvaluationOutputError
from src.llm_grader import ModelManager, ModelUnavailableError
from src.syllabus import SyllabusRetriever

LLAMA = "meta-llama/Llama-3.1-8B-Instruct"
PHI = "microsoft/Phi-3.5-mini-instruct"


def make_adapter(path, base, modules=None, weights=True, peft="LORA", tokenizer=False):
    path.mkdir(parents=True, exist_ok=True)
    modules = modules or (["qkv_proj", "o_proj", "gate_up_proj", "down_proj"] if "phi" in base.lower() else
                          ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    (path / "adapter_config.json").write_text(json.dumps({"base_model_name_or_path": base, "peft_type": peft, "r": 16, "target_modules": modules}))
    if weights:
        (path / "adapter_model.safetensors").write_bytes(b"FAKE-WEIGHTS-DO-NOT-CHANGE")
    if tokenizer:
        (path / "tokenizer_config.json").write_text("{}")
    return path


def digest(path):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(path.iterdir())}


@pytest.fixture()
def models_dir(tmp_path, monkeypatch):
    root = tmp_path / "models"
    monkeypatch.setattr(model_registry, "MODELS_DIR", root)
    monkeypatch.setattr(model_registry, "GRADER_ADAPTER_DIR", root / "grader_adapter")
    for key in ("MICROSOFT_ADAPTER_DIR", "META_ADAPTER_DIR", "MICROSOFT_BASE_MODEL", "META_BASE_MODEL", "GRADER_ADAPTER_FAMILY", "ALLOW_BASE_WITHOUT_ADAPTER"):
        monkeypatch.delenv(key, raising=False)
    return root


# ------------------------------------------------------------------ registry / adapter compatibility
def test_nothing_installed_is_reported_not_faked(models_dir):
    for family in ("microsoft", "meta"):
        spec = model_registry.resolve(family)
        assert spec.status == "missing" and not spec.available and "adapters" in spec.issues[0]


def test_both_compatible_adapters_are_ready_and_use_their_own_base(models_dir):
    make_adapter(models_dir / "adapters" / "microsoft", PHI)
    make_adapter(models_dir / "adapters" / "meta", LLAMA)
    ms, meta = model_registry.resolve("microsoft"), model_registry.resolve("meta")
    assert (ms.status, ms.base_model) == ("ready", PHI) and (meta.status, meta.base_model) == ("ready", LLAMA)
    assert ms.adapter.target_modules == ["down_proj", "gate_up_proj", "o_proj", "qkv_proj"]


def test_legacy_grader_adapter_is_assigned_by_its_base_model(models_dir):
    make_adapter(models_dir / "grader_adapter", LLAMA)
    assert model_registry.resolve("meta").status == "ready" and model_registry.resolve("microsoft").status == "missing"
    make_adapter(models_dir / "grader_adapter", PHI)
    assert model_registry.resolve("microsoft").status == "ready"


def test_adapter_for_the_wrong_family_is_refused_not_forced(models_dir):
    folder = make_adapter(models_dir / "adapters" / "microsoft", LLAMA)  # Llama adapter in the Microsoft slot
    before = digest(folder)
    spec = model_registry.resolve("microsoft")
    assert spec.status == "incompatible" and not spec.available and "cannot be used with the microsoft family" in " ".join(spec.issues)
    assert digest(folder) == before  # inspection never modifies trained weights


def test_module_mismatch_phi3_vs_llama_style_is_detected(models_dir):
    make_adapter(models_dir / "adapters" / "microsoft", PHI, modules=["q_proj", "k_proj", "v_proj"])
    assert "fused" in " ".join(model_registry.resolve("microsoft").issues)
    make_adapter(models_dir / "adapters" / "meta", LLAMA, modules=["qkv_proj"])
    assert "Phi-3" in " ".join(model_registry.resolve("meta").issues)


def test_broken_adapters_are_reported(models_dir):
    make_adapter(models_dir / "adapters" / "meta", LLAMA, weights=False)
    assert "weights" in " ".join(model_registry.resolve("meta").issues)
    make_adapter(models_dir / "adapters" / "microsoft", PHI, peft="PREFIX_TUNING")
    assert "not supported" in " ".join(model_registry.resolve("microsoft").issues)
    (models_dir / "adapters" / "meta" / "adapter_config.json").write_text("{not json")
    assert "cannot be read" in " ".join(model_registry.resolve("meta").issues)


def test_pinned_base_model_must_match_the_adapter(models_dir, monkeypatch):
    make_adapter(models_dir / "adapters" / "meta", LLAMA)
    monkeypatch.setenv("META_BASE_MODEL", "meta-llama/Llama-3.2-3B-Instruct")
    assert model_registry.resolve("meta").status == "incompatible"
    monkeypatch.setenv("META_BASE_MODEL", "/data/hf/Llama-3.1-8B-Instruct")  # a local copy of the same base is fine
    assert model_registry.resolve("meta").status == "ready"


def test_base_only_requires_explicit_opt_in(models_dir, monkeypatch):
    monkeypatch.setenv("ALLOW_BASE_WITHOUT_ADAPTER", "1")
    spec = model_registry.resolve("meta")
    assert spec.status == "base_only" and spec.available and "UNTUNED" in spec.issues[0]


# ------------------------------------------------------------------ manager: sequential loading
class FakeGrader:
    instances = []

    def __init__(self, spec):
        self.spec, self.family, self.model_name, self.adapter_dir = spec, spec.family, spec.base_model, spec.adapter_dir
        self.loaded, self.adapter_loaded, self.calls = False, True, 0
        FakeGrader.instances.append(self)

    def generate(self, messages, max_new_tokens=500):
        self.loaded = True
        self.calls += 1
        return json.dumps(self.reply(messages))

    reply = staticmethod(lambda messages: {"marks_obtained": 1, "teacher_feedback": "ok"})

    def unload(self):
        self.loaded = False

    def memory_report(self):
        return {"loaded": self.loaded}


@pytest.fixture()
def two_models(models_dir, monkeypatch):
    make_adapter(models_dir / "adapters" / "microsoft", PHI)
    make_adapter(models_dir / "adapters" / "meta", LLAMA)
    FakeGrader.instances = []
    monkeypatch.setattr(llm_grader, "LLMGrader", FakeGrader)
    return models_dir


def test_manager_keeps_only_one_model_resident(two_models):
    manager = ModelManager(max_resident=1)
    manager.generate("microsoft", [])
    ms = manager._graders["microsoft"]
    assert ms.loaded
    manager.generate("meta", [])
    assert not ms.loaded and manager._graders["meta"].loaded  # Microsoft was unloaded before Meta ran
    manager.generate("microsoft", [])
    assert ms.loaded and not manager._graders["meta"].loaded
    assert {row["id"]: row["status"] for row in manager.status()} == {"microsoft": "ready", "meta": "ready"}


def test_manager_can_keep_both_when_hardware_allows(two_models):
    manager = ModelManager(max_resident=2)
    manager.generate("microsoft", [])
    manager.generate("meta", [])
    assert manager._graders["microsoft"].loaded and manager._graders["meta"].loaded


def test_unavailable_model_raises_with_reason(models_dir):
    with pytest.raises(ModelUnavailableError, match="no adapter found"):
        ModelManager().generate("meta", [])
    with pytest.raises(ModelUnavailableError):
        ModelManager().generate("gpt", [])


# ------------------------------------------------------------------ evaluator with both models
@pytest.fixture()
def retriever(tmp_path):
    from tests.conftest import SYLLABUS_DIR

    return SyllabusRetriever(SYLLABUS_DIR, tmp_path / "idx.sqlite3", HashingEncoder())


GOOD = {"marks_obtained": 1.5, "conceptual_understanding": "Good", "justification": "Point 1 correct.", "correct_points": ["a"],
        "missing_points": ["b"], "incorrect_points": [], "teacher_feedback": "Good start.", "suggestions": ["add b"], "reference_ids": [1]}


def run_both(retriever, reply):
    captured = {}
    FakeGrader.reply = staticmethod(lambda messages: reply)
    manager = ModelManager(max_resident=1)
    evaluator = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=manager)
    original = FakeGrader.generate

    def spy(self, messages, max_new_tokens=500):
        captured[self.family] = messages
        return original(self, messages, max_new_tokens)

    FakeGrader.generate = spy
    try:
        reports = {f: evaluator.evaluate("Animals can find food by smell.", "How do animals use their sense of smell?", "evs", model=f, max_marks=2)
                   for f in ("microsoft", "meta")}
    finally:
        FakeGrader.generate = original
    return reports, captured


def test_both_models_get_identical_inputs_and_return_identical_format(two_models, retriever):
    reports, captured = run_both(retriever, GOOD)
    assert captured["microsoft"] == captured["meta"]  # same question, evidence, scheme, rubric, output spec
    prompt = captured["meta"][1]["content"]
    for part in ("Maximum marks: 2", "Retrieved syllabus evidence", "Marking scheme", "Expected answer", "Marking rubric", "justification"):
        assert part in prompt
    a, b = reports["microsoft"].answers[0], reports["meta"].answers[0]
    assert set(a.model_dump()) == set(b.model_dump())
    assert (a.marks_obtained, a.maximum_marks, a.grader) == (1.5, 2, "microsoft") and b.grader == "meta"
    assert reports["meta"].model_source.startswith("meta:meta-llama/Llama-3.1-8B-Instruct+adapter")
    assert a.marking_scheme and a.reference_answer and a.justification


def test_marks_above_maximum_are_rejected_and_explicit_choice_is_not_silently_replaced(two_models, retriever):
    FakeGrader.reply = staticmethod(lambda messages: {**GOOD, "marks_obtained": 4})  # max is 2
    evaluator = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=ModelManager())
    with pytest.raises(EvaluationOutputError):
        evaluator.evaluate("Papa lost them.", "What is Papa searching for?", "english", model="meta", max_marks=2)
    fallback = evaluator.evaluate("Papa is searching for his spectacles.", "What is Papa searching for?", "english", max_marks=2)  # auto
    assert fallback.answers[0].grader == "heuristic_fallback" and fallback.marks_obtained <= 2


def test_invalid_json_is_retried_once(two_models, retriever):
    replies = iter(["I think the answer deserves 2 marks", json.dumps(GOOD)])
    FakeGrader.reply = staticmethod(lambda messages: None)
    original = FakeGrader.generate
    FakeGrader.generate = lambda self, messages, max_new_tokens=500: (setattr(self, "loaded", True) or next(replies))
    try:
        report = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=ModelManager()).evaluate(
            "Papa lost them.", "What is Papa searching for?", "english", model="microsoft", max_marks=2)
    finally:
        FakeGrader.generate = original
    assert report.marks_obtained == 1.5


def test_full_marks_are_capped_when_the_model_lists_missing_points(two_models, retriever):
    FakeGrader.reply = staticmethod(lambda messages: {**GOOD, "marks_obtained": 2, "missing_points": ["still missing"]})
    report = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=ModelManager()).evaluate(
        "Papa lost them.", "What is Papa searching for?", "english", model="meta", max_marks=2)
    assert report.marks_obtained == 1.5 and "Capped" in report.answers[0].justification


def test_model_choice_errors(two_models, retriever):
    evaluator = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=ModelManager())
    with pytest.raises(ValueError, match="Unknown model"):
        evaluator.evaluate("x y z", "Q?", "english", model="gpt4")
    blocked = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever, manager=ModelManager())
    with pytest.raises(ModelUnavailableError, match="disabled"):
        blocked.evaluate("x y z", "What is Papa searching for?", "english", model="meta")
    rows = {m["id"]: m for m in evaluator.models()}
    assert set(rows) == {"auto", "microsoft", "meta", "rule_based"} and rows["meta"]["available"]


def test_custom_prompt_template_next_to_the_adapter_is_used(two_models, retriever):
    (two_models / "adapters" / "meta" / "prompt_template.json").write_text(json.dumps(
        {"system": "SYS", "user": "Q={question} A={student_answer} MAX={max_marks}"}))
    seen = {}
    FakeGrader.reply = staticmethod(lambda messages: seen.setdefault("m", messages) and GOOD)
    AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=ModelManager()).evaluate(
        "Papa lost them.", "What is Papa searching for?", "english", model="meta", max_marks=2)
    assert seen["m"][0]["content"] == "SYS" and seen["m"][1]["content"].startswith("Q=What is Papa searching for? A=Papa lost them. MAX=2")


def test_no_rag_ablation_runs_for_llms_only(two_models, retriever):
    FakeGrader.reply = staticmethod(lambda messages: GOOD)
    evaluator = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=ModelManager())
    report = evaluator.evaluate("Papa lost them.", "What is Papa searching for?", "english", model="meta", max_marks=2, use_rag=False)
    assert report.answers[0].syllabus_references == [] and report.answers[0].marking_scheme == []
    with pytest.raises(ValueError, match="cannot run without RAG"):
        evaluator.evaluate("Papa lost them.", "What is Papa searching for?", "english", model="rule_based", use_rag=False)


# ------------------------------------------------------------------ per-question marks (1/2/3/5) with the offline grader
@pytest.mark.parametrize("max_marks", [1, 2, 3, 5, 10])
def test_marks_scale_to_the_question_and_never_exceed_it(retriever, max_marks):
    evaluator = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    for answer in ["", "cricket and ice cream", "Papa is searching for his spectacles.", "Papa lost his spectacles. He looked everywhere for them."]:
        r = evaluator.evaluate(answer, "What is Papa searching for?", "english", max_marks=max_marks).answers[0]
        assert 0 <= r.marks_obtained <= max_marks and r.maximum_marks == max_marks and r.marks_obtained * 2 == int(r.marks_obtained * 2)


def test_bad_max_marks_rejected(retriever):
    evaluator = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    for bad in (0, -1, 25, 2.3):
        with pytest.raises(ValueError):
            evaluator.evaluate("x y z w", "What is Papa searching for?", "english", max_marks=bad)


def test_teacher_supplied_reference_and_scheme_drive_marking(retriever):
    evaluator = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    scheme = [{"point": "Papa has lost his spectacles", "marks": 1}, {"point": "He looked inside his pockets and under his chair", "marks": 1}]
    full = evaluator.evaluate("Papa lost his spectacles. He looked inside his pockets and under his chair.", "What happened to Papa?", "english",
                              max_marks=2, marking_scheme=scheme).answers[0]
    half = evaluator.evaluate("Papa lost his spectacles.", "What happened to Papa?", "english", max_marks=2, marking_scheme=scheme).answers[0]
    none = evaluator.evaluate("I like cricket.", "What happened to Papa?", "english", max_marks=2, marking_scheme=scheme).answers[0]
    assert (full.marks_obtained, half.marks_obtained, none.marks_obtained) == (2, 1, 0)
    assert "missing" in " ".join(half.missing_points).lower() and full.justification and half.marks_obtained < full.marks_obtained


# ------------------------------------------------------------------ verification script helpers (pure logic)
def test_adapter_tensor_names_and_shape_checks():
    from scripts.verify_models import adapter_key_to_module, check_adapter_shapes

    assert adapter_key_to_module("base_model.model.model.layers.0.self_attn.q_proj.lora_A.weight") == ("model.layers.0.self_attn.q_proj", "A")
    assert adapter_key_to_module("base_model.model.model.layers.3.mlp.down_proj.lora_B.default.weight") == ("model.layers.3.mlp.down_proj", "B")
    assert adapter_key_to_module("something.else") == (None, None)
    dims = {"model.layers.0.self_attn.q_proj": (4096, 4096)}
    good = {"base_model.model.model.layers.0.self_attn.q_proj.lora_A.weight": (16, 4096),
            "base_model.model.model.layers.0.self_attn.q_proj.lora_B.weight": (4096, 16)}
    assert check_adapter_shapes(good, dims, rank=16) == []
    wrong_width = {"base_model.model.model.layers.0.self_attn.q_proj.lora_A.weight": (16, 3072)}  # trained on a different-size model
    assert "does not fit in_features" in check_adapter_shapes(wrong_width, dims, 16)[0]
    missing = {"base_model.model.model.layers.0.self_attn.qkv_proj.lora_A.weight": (16, 4096)}  # Phi-style module on a Llama base
    assert "does not exist in the base model" in check_adapter_shapes(missing, dims, 16)[0]


def test_feedback_text_matches_the_mark_for_any_maximum(retriever):
    evaluator = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    full = evaluator.evaluate("Papa is searching for his spectacles.", "What is Papa searching for?", "english", max_marks=1).answers[0]
    assert full.marks_obtained == 1 and "Well done" in full.teacher_feedback and "very brief" not in full.teacher_feedback
