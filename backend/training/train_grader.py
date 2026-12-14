"""OPTIONAL fine-tuning of a grading adapter (LoRA / QLoRA). Only run this if evaluation shows it is needed.

    # fresh adapter for one family (free Colab T4: QLoRA 4-bit, checkpoints every 50 steps, resumable)
    python -m training.train_grader --family meta --out /content/drive/MyDrive/grader_ckpt/meta --qlora
    python -m training.train_grader --family microsoft --out /content/drive/MyDrive/grader_ckpt/microsoft --qlora

    # continue improving an adapter you already trained - it is COPIED, never overwritten
    python -m training.train_grader --family meta --init-adapter backend/models/adapters/meta --out new_meta_adapter --qlora

    # resume after Colab disconnects: re-run the same command with --resume auto

Training data: data/teacher_dataset/sft_train.jsonl (+ sft_val.jsonl). Prompts come from src.grader_prompt - the same
builder the app uses - and only the assistant's JSON answer is learned (prompt tokens are masked).
The dataset labels are rubric-derived (see training/teacher_dataset.py); teacher-marked answers should be added for calibration.
Nothing here claims that training has happened: run it, then run scripts/verify_models.py and training/evaluate_grader.py.
"""
import argparse
import json
import os
import random
import shutil
import time
from pathlib import Path

from src.grader_prompt import extract_json_object, normalize_payload
from src.model_registry import FAMILIES
from training.metrics import grading_metrics


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def target_text(example: dict) -> str:
    return json.dumps(example["target"], ensure_ascii=False)


def encode_example(tokenizer, example: dict, max_length: int) -> dict:
    """Prompt + JSON answer tokens; labels are -100 on the prompt so only the answer is learned. The prompt is rendered
    with the chat template and tokenised WITHOUT extra special tokens, exactly as src.llm_grader does at inference."""
    prompt = tokenizer.apply_chat_template(example["messages"], tokenize=False, add_generation_prompt=True)
    prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    answer_ids = tokenizer(target_text(example) + tokenizer.eos_token, add_special_tokens=False)["input_ids"]
    if len(prompt_ids) + len(answer_ids) > max_length:
        return {}  # too long: skip rather than truncate the answer away
    return {
        "input_ids": prompt_ids + answer_ids,
        "attention_mask": [1] * (len(prompt_ids) + len(answer_ids)),
        "labels": [-100] * len(prompt_ids) + answer_ids,
    }


def collate(batch: list[dict], pad_id: int) -> dict:
    import torch

    longest = max(len(item["input_ids"]) for item in batch)
    pad = lambda values, fill: values + [fill] * (longest - len(values))
    return {
        "input_ids": torch.tensor([pad(i["input_ids"], pad_id) for i in batch]),
        "attention_mask": torch.tensor([pad(i["attention_mask"], 0) for i in batch]),
        "labels": torch.tensor([pad(i["labels"], -100) for i in batch]),
    }


def generate_marks(model, tokenizer, examples: list[dict], max_new_tokens: int = 500) -> list:
    import torch

    model.eval()
    predictions = []
    for example in examples:
        prompt = tokenizer.apply_chat_template(example["messages"], tokenize=False, add_generation_prompt=True)
        inputs = tokenizer(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
        with torch.no_grad():
            output = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False,
                                    pad_token_id=tokenizer.pad_token_id, eos_token_id=tokenizer.eos_token_id)
        text = tokenizer.decode(output[0][inputs["input_ids"].shape[-1]:], skip_special_tokens=True)
        try:
            predictions.append(normalize_payload(extract_json_object(text), example.get("max_marks", 5))["marks_obtained"])
        except ValueError:
            predictions.append(None)
    return predictions


def latest_checkpoint(directory: Path):
    candidates = sorted(Path(directory).glob("checkpoint-*"), key=lambda p: int(p.name.split("-")[-1])) if Path(directory).is_dir() else []
    return str(candidates[-1]) if candidates else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--family", choices=list(FAMILIES), required=True)
    parser.add_argument("--base-model", default=None, help="default: the family's base model (or the --init-adapter's base)")
    parser.add_argument("--data", type=Path, default=Path("data/teacher_dataset"))
    parser.add_argument("--out", type=Path, required=True, help="where checkpoints and the final adapter are written (use a Drive folder on Colab)")
    parser.add_argument("--init-adapter", type=Path, default=None, help="continue from an existing adapter (copied; never modified)")
    parser.add_argument("--resume", default="auto", help="'auto' = latest checkpoint in --out, a path, or 'no'")
    parser.add_argument("--qlora", action="store_true", help="4-bit base model (needed for Llama-8B on a 16 GB GPU)")
    parser.add_argument("--epochs", type=float, default=1.0)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=16)
    parser.add_argument("--max-length", type=int, default=2200)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--save-steps", type=int, default=50)
    parser.add_argument("--max-train-examples", type=int, default=0)
    parser.add_argument("--eval-examples", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if args.init_adapter and args.init_adapter.resolve() == args.out.resolve():
        raise SystemExit("--out must be a different folder from --init-adapter: trained weights are never overwritten.")
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, Trainer, TrainingArguments

    token = os.getenv("HF_TOKEN") or None  # never hard-code it; Colab: from google.colab import userdata
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    if not torch.cuda.is_available():
        print("WARNING: no GPU found - training is impractically slow on CPU. Use Colab (Runtime > T4 GPU).")

    from src.model_registry import inspect_adapter

    base = args.base_model
    if args.init_adapter:
        info = inspect_adapter(args.init_adapter)
        if info.issues:
            raise SystemExit(f"--init-adapter is not usable: {'; '.join(info.issues)}")
        base = base or info.base_model
    base = base or FAMILIES[args.family]["default_base"]
    print(f"Family {args.family}: base model {base}")

    tokenizer = AutoTokenizer.from_pretrained(args.init_adapter if args.init_adapter and (args.init_adapter / "tokenizer_config.json").is_file() else base, token=token)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    train_rows, val_rows = read_jsonl(args.data / "sft_train.jsonl"), read_jsonl(args.data / "sft_val.jsonl")
    random.Random(args.seed).shuffle(train_rows)
    if args.max_train_examples:
        train_rows = train_rows[: args.max_train_examples]
    train_dataset = [e for e in (encode_example(tokenizer, r, args.max_length) for r in train_rows) if e]
    print(f"Training on {len(train_dataset)} of {len(train_rows)} examples; validation pool {len(val_rows)}.")

    kwargs = {"token": token}
    if args.qlora:
        kwargs.update(device_map={"": 0}, quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16, bnb_4bit_use_double_quant=True))
    else:
        kwargs["torch_dtype"] = torch.float16 if torch.cuda.is_available() else torch.float32
    model = AutoModelForCausalLM.from_pretrained(base, **kwargs)
    if not args.qlora and torch.cuda.is_available():
        model.to("cuda")
    model.config.use_cache = False
    if args.qlora:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    else:
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
    if args.init_adapter:
        model = PeftModel.from_pretrained(model, str(args.init_adapter), is_trainable=True)  # reads the adapter; never writes to it
    else:
        model = get_peft_model(model, LoraConfig(r=args.lora_r, lora_alpha=2 * args.lora_r, lora_dropout=0.05,
                                                 task_type="CAUSAL_LM", target_modules="all-linear"))
    model.enable_input_require_grads()  # needed so gradient checkpointing has a grad path to the LoRA weights
    model.print_trainable_parameters()

    report = {"family": args.family, "base_model": base, "qlora": args.qlora, "init_adapter": str(args.init_adapter) if args.init_adapter else None,
              "train_examples": len(train_dataset), "epochs": args.epochs,
              "note": "Labels are rubric-derived from syllabus text, not from human teachers. Evaluate with training/evaluate_grader.py."}
    eval_subset = random.Random(1).sample(val_rows, min(args.eval_examples, len(val_rows))) if args.eval_examples else []
    if eval_subset:
        model.config.use_cache = True
        report["metrics_before"] = grading_metrics([e["marks"] for e in eval_subset], generate_marks(model, tokenizer, eval_subset))
        print("Before training:", report["metrics_before"])
        model.config.use_cache = False

    args.out.mkdir(parents=True, exist_ok=True)
    resume = None if args.resume == "no" else latest_checkpoint(args.out) if args.resume == "auto" else args.resume
    if resume:
        print("Resuming from", resume)
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(args.out), num_train_epochs=args.epochs, learning_rate=args.learning_rate,
            per_device_train_batch_size=args.batch_size, gradient_accumulation_steps=args.grad_accum,
            warmup_ratio=0.05, lr_scheduler_type="cosine", logging_steps=10, save_strategy="steps", save_steps=args.save_steps,
            save_total_limit=2, fp16=torch.cuda.is_available(), report_to="none", remove_unused_columns=False,
            gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False}, seed=args.seed, optim="paged_adamw_8bit" if args.qlora else "adamw_torch",
        ),
        train_dataset=train_dataset,
        data_collator=lambda batch: collate(batch, tokenizer.pad_token_id),
    )
    started = time.time()
    trainer.train(resume_from_checkpoint=resume)
    report["train_minutes_this_run"] = round((time.time() - started) / 60, 1)

    final = args.out / "final_adapter"
    model.save_pretrained(final)
    tokenizer.save_pretrained(final)
    if args.init_adapter:
        shutil.copy(args.init_adapter / "prompt_template.json", final / "prompt_template.json") if (args.init_adapter / "prompt_template.json").is_file() else None
    if eval_subset:
        model.config.use_cache = True
        report["metrics_after"] = grading_metrics([e["marks"] for e in eval_subset], generate_marks(model, tokenizer, eval_subset))
        print("After training:", report["metrics_after"])
    (final / "training_report.json").write_text(json.dumps(report, indent=2))
    print(f"Saved adapter to {final}  (copy it to backend/models/adapters/{args.family}/ ; the original adapter, if any, is untouched)")


if __name__ == "__main__":
    main()
