# Model setup: Microsoft + Meta grading models and your trained adapters

The app grades with an LLM *reasoning engine* on top of RAG. Two model families are supported side by side and selectable in
the UI: **Microsoft (Phi)** and **Meta (Llama)**. Both receive exactly the same inputs (question, student answer, retrieved
syllabus passages, expected answer, marking scheme, rubric, output schema) and return the same JSON, so they can be compared fairly.
OCR is separate: handwriting is read by **TrOCR** (also a Microsoft model) before grading.

> **Assumption to confirm:** I was never given your trained files or the exact model names, so the defaults are
> `microsoft/Phi-3.5-mini-instruct` and `meta-llama/Llama-3.1-8B-Instruct`. You do not have to match them: the app reads
> `base_model_name_or_path` from *your adapter's own* `adapter_config.json` and uses that base model. If your Microsoft
> model is a different Phi (or another Microsoft model) and your Meta model a different Llama, it still works as long as the
> adapter and its base belong together. If the name is wrong, `/models` and `scripts/verify_models.py` tell you exactly why.

## 1. Where to put your trained adapters

```
backend/models/adapters/microsoft/   adapter_config.json  adapter_model.safetensors  [tokenizer files]  [prompt_template.json]
backend/models/adapters/meta/        adapter_config.json  adapter_model.safetensors  [tokenizer files]  [prompt_template.json]
backend/models/grader_adapter/       (legacy single adapter: assigned to a family from the base model named in its config)
```
Overrides: `MICROSOFT_ADAPTER_DIR`, `META_ADAPTER_DIR`, `GRADER_ADAPTER_FAMILY` (microsoft|meta) for a legacy folder whose base
cannot be recognised. **Back up your adapters first** (`cp -r` / copy the folder). The application only *reads* adapter files; it never
writes, merges or overwrites them. Further training (optional) always writes to a *new* folder.

Only LoRA / QLoRA adapters (`peft_type: LORA`) are supported. Fully merged models are not.

## 2. What is checked before an adapter may load (and what happens if it does not fit)

| Check | Where | If it fails |
|---|---|---|
| adapter_config.json readable, weights file present, PEFT type LoRA | registry (offline) | status `incompatible`, reason shown, **not loaded** |
| adapter's base model belongs to the family it sits in (Llama adapter in the Microsoft slot is refused) | registry | `incompatible` |
| target modules fit the architecture (Phi-3 fused `qkv_proj/gate_up_proj` vs Llama `q_proj/...`) | registry | `incompatible` |
| a pinned `<FAMILY>_BASE_MODEL` equals the adapter's base | registry | `incompatible` |
| adapter weight **shapes** match the base model's layers (built with empty weights, no memory) | `scripts/verify_models.py` | adapter not loaded |
| tokenizer loads and has a chat template | `scripts/verify_models.py` | verification fails |

An incompatible adapter is **never forced**. Options: point `<FAMILY>_BASE_MODEL` at the base the adapter was trained on, move
the adapter to the right family folder, or train a compatible adapter for that family (`Colab_2_Optional_FineTune.ipynb`).
Without any adapter a family is `missing` and unavailable; `ALLOW_BASE_WITHOUT_ADAPTER=1` explicitly allows the *untuned* base model (for
experiments only; it is labelled "UNTUNED" in `/models`).

Look at it live: `http://localhost:8000/models`, `http://localhost:8000/system/status`, or `python -m scripts.verify_models --inspect-only`.

## 3. Prompt format (important for already-trained adapters)

An adapter works best with the prompt it was trained with. The default prompt (`src/grader_prompt.py`) asks for JSON with
`marks_obtained, conceptual_understanding, justification, correct_points, missing_points, incorrect_points, teacher_feedback, suggestions, reference_ids`.
If your adapters were trained with a different prompt or output format, either (a) put a `prompt_template.json` next to the adapter:

```json
{"system": "You are a teacher ...",
 "user": "Subject: {subject}\nQuestion ({max_marks} marks): {question}\nReference: {reference_answer}\nScheme:\n{marking_scheme}\nEvidence:\n{evidence}\nStudent answer: {student_answer}\n{output_spec}"}
```
(placeholders: `{subject} {chapter} {question} {question_type} {max_marks} {student_answer} {ocr_warning} {evidence} {reference_answer} {marking_scheme} {rubric} {output_spec}`),
or (b) adapt the parser in `src/grader_prompt.py::normalize_payload`. The output must still contain `marks_obtained` and `teacher_feedback`; everything else is optional and defaulted.
Run `Colab_1_Verify_And_Evaluate_Models.ipynb` with and without the template and keep whichever scores better.

## 4. Hugging Face access, memory and loading

* Token: environment variable `HF_TOKEN` (Colab: Secrets). **Never put it in code, notebooks or docs.** If a token was ever pasted into a chat or file, revoke it at huggingface.co/settings/tokens and create a new one.
* Llama is gated: accept the licence on the model page with the same account as the token.
* Download is automatic on first use into the Hugging Face cache (Phi-3.5-mini ≈ 8 GB, Llama-3.1-8B ≈ 16 GB). To pre-download: `huggingface-cli download <repo>`.

| Model | fp16 weights (estimate) | 4-bit weights (estimate) | Runs on |
|---|---|---|---|
| Phi-3.5-mini (3.8B) | ≈ 7.7 GB | ≈ 2.8 GB | free Colab T4 (fp16 or 4-bit) |
| Llama-3.1-8B | ≈ 16 GB | ≈ 5.7 GB | free Colab T4 **only in 4-bit** (automatic) |

These are estimates of weight memory, not measurements; activations and the KV cache add to them. Real peak memory is reported by
`verify_models.py` and shown in `/system/status` after a model runs.

* **4-bit is chosen automatically** when free GPU memory is below about 1.25 × the fp16 size (`LLM_LOAD_4BIT=auto`; `1` forces it, `0` forbids it). It needs `bitsandbytes` (Linux + NVIDIA GPU).
* **Only one large model is kept in memory** (`MAX_LOADED_MODELS=1`): selecting the other family unloads the first. Set `2` only on a GPU that fits both. Generation is serialised per process.
* CPU-only works for the Phi model with patience (tens of seconds per answer); the 8B model is not practical without a GPU.
* The first answer after a model switch includes load time (minutes the first time, seconds from the cache).

## 5. Settings

| Variable | Default | Meaning |
|---|---|---|
| `GRADER_BACKEND` | `auto` | `auto` (use a ready LLM, else rule-based; falls back on failure), `llm` (never fall back), `heuristic` (never use an LLM) |
| `DEFAULT_MODEL_FAMILY` | first ready | which family *Automatic* prefers (`microsoft` or `meta`) |
| `MICROSOFT_BASE_MODEL`, `META_BASE_MODEL` | adapter's own base, else the defaults above | pin a base model / a local path |
| `MAX_LOADED_MODELS` | `1` | models resident in memory |
| `LLM_LOAD_4BIT` | `auto` | `1` / `0` / `auto` |
| `ALLOW_BASE_WITHOUT_ADAPTER` | `0` | allow untuned base models |
| `LOW_EVIDENCE_STRENGTH` | `0.25` | below this retrieval strength a mark is flagged for teacher review |

An **explicit** model choice in the UI/API is never silently replaced: if it cannot run you get a clear error (HTTP 409 / a FAILED
submission with the reason). Only *Automatic* falls back to the rule-based grader (and says so).

## 6. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Cannot access gated repo` / 401 | accept the Llama licence; set `HF_TOKEN` for that account |
| `CUDA out of memory` | set `LLM_LOAD_4BIT=1`, close other sessions, keep `MAX_LOADED_MODELS=1`, shorten answers/evidence |
| `needs 'torch' and 'transformers'` | `pip install -r backend/requirements-llm.txt` |
| `4-bit loading needs 'bitsandbytes'` | Linux/Colab: `pip install bitsandbytes`; Windows: use fp16 on a big enough GPU or a Colab/Linux machine |
| adapter `incompatible` | read the reasons on `/models`; see section 2 |
| `chat_template=NO` in verification | the tokenizer lacks a chat template: copy tokenizer files from the base model into the adapter folder |
| many `not valid JSON` failures | the adapter expects another prompt: add `prompt_template.json` (section 3) |
