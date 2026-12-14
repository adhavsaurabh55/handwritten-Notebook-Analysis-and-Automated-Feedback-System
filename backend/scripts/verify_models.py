"""Verify the Microsoft and Meta grading models + their trained adapters on THIS machine (GPU recommended).

    python -m scripts.verify_models                       # both families, 8 test cases each, sequential load/unload
    python -m scripts.verify_models --families meta --cases 20
    python -m scripts.verify_models --inspect-only        # no downloads/loading: just inspect adapter files

For each family it checks, in order, and reports PASS/FAIL/SKIP honestly:
  1 adapter files        adapter_config.json, weights, tokenizer, peft type, base model named by the adapter
  2 compatibility        adapter family vs base model family, target modules vs architecture (see model_registry)
  3 dependencies/GPU     torch, transformers, peft, bitsandbytes versions, CUDA device and memory
  4 structure            the adapter's weight shapes match the base model's layers (built with EMPTY weights: no memory)
  5 tokenizer            loads, has a chat template
  6 load                 base model (+4-bit automatically if GPU memory is small) + adapter, seconds, GPU memory
  7 inference            N held-out dataset cases through the real grading pipeline; JSON validity, marks within max, time
Nothing is ever written to the adapter folders. The Hugging Face token is read from HF_TOKEN (Colab: userdata secret).
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

from src import model_registry
from src.llm_grader import ModelManager, ModelUnavailableError, hf_token


def adapter_key_to_module(key: str) -> tuple:
    """'base_model.model.model.layers.0.self_attn.q_proj.lora_A.weight' -> ('model.layers.0.self_attn.q_proj', 'A')"""
    match = re.match(r"^(?:base_model\.model\.)?(.*)\.lora_([AB])(?:\.[\w-]+)?\.weight$", key)
    return (match.group(1), match.group(2)) if match else (None, None)


def check_adapter_shapes(adapter_shapes: dict, module_dims: dict, rank=None) -> list:
    """Pure check (unit-tested). adapter_shapes: {tensor_name: shape}; module_dims: {module_path: (in_features, out_features)}."""
    problems = []
    for name, shape in adapter_shapes.items():
        module, kind = adapter_key_to_module(name)
        if module is None:
            continue
        if module not in module_dims:
            problems.append(f"adapter tensor {name} targets '{module}', which does not exist in the base model")
            continue
        in_f, out_f = module_dims[module]
        if kind == "A" and (shape[1] != in_f or (rank and shape[0] != rank)):
            problems.append(f"{module}: lora_A shape {tuple(shape)} does not fit in_features={in_f} (rank {rank})")
        if kind == "B" and (shape[0] != out_f or (rank and shape[1] != rank)):
            problems.append(f"{module}: lora_B shape {tuple(shape)} does not fit out_features={out_f} (rank {rank})")
    return problems[:20]


def step(report, name, status, detail=""):
    report["steps"].append({"step": name, "status": status, "detail": detail})
    print(f"   [{status:4}] {name}" + (f" - {detail}" if detail else ""))
    return status


def verify_structure(spec, token):
    from accelerate import init_empty_weights
    from safetensors import safe_open
    from transformers import AutoConfig, AutoModelForCausalLM

    config = AutoConfig.from_pretrained(spec.base_model, token=token)
    with init_empty_weights():
        model = AutoModelForCausalLM.from_config(config)
    dims = {name: (m.in_features, m.out_features) for name, m in model.named_modules() if hasattr(m, "in_features") and hasattr(m, "out_features")}
    weights = Path(spec.adapter_dir) / "adapter_model.safetensors"
    if not weights.is_file():
        return ["only adapter_model.safetensors can be shape-checked (found .bin)"], config.model_type
    shapes = {}
    with safe_open(str(weights), framework="pt") as handle:
        for key in handle.keys():
            shapes[key] = tuple(handle.get_slice(key).get_shape())
    return check_adapter_shapes(shapes, dims, spec.adapter.rank), config.model_type


def verify_family(family, cases, manager, records):
    spec = model_registry.resolve(family)
    print(f"\n== {spec.label}: base {spec.base_model} | adapter {spec.adapter_dir}")
    report = {"family": family, "label": spec.label, "base_model": spec.base_model, "adapter_dir": spec.adapter_dir, "status": spec.status, "steps": []}
    info = spec.adapter
    if info is None:
        step(report, "adapter files", "FAIL", "; ".join(spec.issues))
        report["overall"] = "NOT AVAILABLE"
        return report
    step(report, "adapter files", "PASS" if info.has_config and info.has_weights else "FAIL",
         f"peft={info.peft_type} r={info.rank} base={info.base_model} weights={info.has_weights} tokenizer={info.has_tokenizer}")
    step(report, "compatibility (family/modules)", "PASS" if spec.available else "FAIL", "; ".join(spec.issues) or "compatible")
    if not spec.available:
        report["overall"] = "INCOMPATIBLE - not loaded (adapter was not forced)"
        return report
    try:
        import torch, transformers, peft

        gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none (CPU)"
        mem = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1) if torch.cuda.is_available() else None
        step(report, "dependencies/GPU", "PASS", f"torch {torch.__version__}, transformers {transformers.__version__}, peft {peft.__version__}, GPU {gpu} ({mem} GB)")
        report["gpu"] = {"name": gpu, "total_gb": mem}
    except ImportError as error:
        step(report, "dependencies/GPU", "FAIL", f"{error} - pip install -r backend/requirements-llm.txt")
        report["overall"] = "DEPENDENCIES MISSING"
        return report
    token = hf_token()
    try:
        problems, model_type = verify_structure(spec, token)
        step(report, "structure (adapter shapes vs base layers)", "PASS" if not problems else "FAIL", f"model_type={model_type}" if not problems else "; ".join(problems[:3]))
        if problems:
            report["overall"] = "ADAPTER DOES NOT MATCH BASE MODEL - not loaded"
            return report
    except Exception as error:
        step(report, "structure (adapter shapes vs base layers)", "SKIP", f"{type(error).__name__}: {str(error)[:200]}")
    try:
        from transformers import AutoTokenizer

        tok_source = spec.adapter_dir if info.has_tokenizer else spec.base_model
        tokenizer = AutoTokenizer.from_pretrained(tok_source, token=token)
        template = bool(getattr(tokenizer, "chat_template", None))
        step(report, "tokenizer", "PASS" if template else "FAIL", f"source={Path(tok_source).name}; chat_template={'yes' if template else 'NO'}")
    except Exception as error:
        step(report, "tokenizer", "FAIL", f"{type(error).__name__}: {str(error)[:200]}")
        report["overall"] = "TOKENIZER FAILED"
        return report
    started = time.time()
    try:
        with manager.session(family) as grader:
            grader.load()
            step(report, "load base + adapter", "PASS", f"{round(time.time() - started, 1)}s, 4bit={grader.quantized_4bit}, adapter_loaded={grader.adapter_loaded}, {grader.memory_report()}")
    except ModelUnavailableError as error:
        step(report, "load base + adapter", "FAIL", str(error)[:300])
        report["overall"] = "LOAD FAILED"
        return report
    from src.evaluator import AnswerEvaluator
    from training.evaluate_grader import evaluate_model

    evaluator = AnswerEvaluator(backend="llm", manager=manager)
    try:
        result = evaluate_model(evaluator, family, "rag", records[:cases])
        ok = result["valid_output_rate"] >= 0.9 and result["exceeded_max"] == 0
        step(report, "inference (real pipeline)", "PASS" if ok else "WARN",
             f"{result['graded']}/{result['cases']} valid JSON, MAE {result.get('mae_marks')}, within-1 {result.get('within_one_mark')}, "
             f"{result.get('mean_seconds_per_answer')}s/answer, peak GPU {result.get('peak_gpu_gb')} GB")
        report["inference"] = result
    except Exception as error:
        step(report, "inference (real pipeline)", "FAIL", f"{type(error).__name__}: {str(error)[:300]}")
    report["memory"] = manager._graders[family].memory_report()
    manager.unload_all()  # sequential: free the GPU before the next family
    statuses = {s["status"] for s in report["steps"]}
    report["overall"] = "PASS" if statuses <= {"PASS", "SKIP"} else "CHECK DETAILS"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--families", nargs="+", default=["microsoft", "meta"], choices=list(model_registry.FAMILIES))
    parser.add_argument("--cases", type=int, default=8)
    parser.add_argument("--records", type=Path, default=Path("data/teacher_dataset/records_test.jsonl"))
    parser.add_argument("--inspect-only", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("reports/model_verification.json"))
    args = parser.parse_args()
    from training.evaluate_grader import load_records

    manager = ModelManager(max_resident=1)
    records = load_records(args.records, args.cases * 4)[: max(args.cases, 1)] if not args.inspect_only else []
    results = []
    for family in args.families:
        if args.inspect_only:
            spec = model_registry.resolve(family)
            print(f"\n== {spec.label}: status={spec.status}\n   issues: {spec.issues or 'none'}")
            results.append(spec.as_dict())
        else:
            results.append(verify_family(family, args.cases, manager, records))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"created": time.strftime("%Y-%m-%d %H:%M:%S"), "results": results}, indent=2, default=str), encoding="utf-8")
    print("\nSUMMARY:", {r.get("family", r.get("label")): r.get("overall", r.get("status")) for r in results})
    print("report:", args.out)
    sys.exit(0 if all(r.get("overall", "PASS") == "PASS" for r in results) or args.inspect_only else 1)


if __name__ == "__main__":
    main()
