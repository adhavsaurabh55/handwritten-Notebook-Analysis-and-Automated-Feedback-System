# Google Colab guide (verification, evaluation, optional training)

Everything GPU-related is prepared as three notebooks in `backend/notebooks/`. **Both of your models are already trained: start with
notebook 1. Notebook 2 (training) is optional and should only be used if notebook 1's numbers show a real problem.** Nothing in this
project claims that any training or model evaluation has already been run on your models.

## Before you start (once, ~10 minutes)
1. Revoke any Hugging Face token that was ever pasted into a chat/file and create a fresh one (huggingface.co/settings/tokens, *read* access).
2. On huggingface.co open the Llama model page with the same account and accept the licence.
3. In Google Drive create `MyDrive/final-year-project/` and upload into it:
   * `final-year-project-cl.zip`
   * your adapter folders: `adapter_microsoft/` and `adapter_meta/` (each with `adapter_config.json` + `adapter_model.safetensors`, tokenizer files if you have them). Keep your own backup copy.
4. Go to colab.research.google.com -> *File -> Upload notebook* -> choose `Colab_1_Verify_And_Evaluate_Models.ipynb` (from the project's `backend/notebooks/`).
5. *Runtime -> Change runtime type -> T4 GPU*.
6. Click the **key icon** (Secrets) -> *Add new secret*: name `HF_TOKEN`, value your token, switch *Notebook access* on.

## Notebook 1: verify + evaluate (`Colab_1_Verify_And_Evaluate_Models.ipynb`)
Run the cells top to bottom (Shift+Enter). Edit only the path variables in the "Project + adapters" cell.

| Step | What it does | Typical time on a T4 |
|---|---|---|
| Setup cells | GPU check, load secret, mount Drive, unzip, copy adapters (copies; originals untouched), install packages | 3-6 min |
| 1. Inspect | adapter files, base model named by each adapter, compatibility | seconds |
| 2. Verify | structure check, tokenizer, load (4-bit automatically for Llama-8B), run 8 real cases, GPU memory, seconds/answer | 10-25 min per model (first download) |
| 3. Compare | both models + rule-based on identical cases, conditions `rag`, `oracle`, `no_rag` (set `LIMIT`, e.g. 100) | 15-40 min per model |
| Save | reports copied to Drive and downloaded | seconds |

If a step reports `FAIL` it prints the reason (see `MODEL_SETUP.md`, troubleshooting). A model that cannot be verified is listed as **NOT RUN**, never silently skipped or faked.
**Please send back `reports/model_verification.json` and `reports/model_evaluation.json`** (or paste the printed table) so the results chapter can contain your real numbers.
If Colab disconnects, re-run the setup cells and the step that was running; downloaded weights persist only until the session ends.

## Notebook 3: inference demo (`Colab_3_Inference_Demo.ipynb`)
Same setup cells, then loads one model at a time and prints marks, justification, feedback and the syllabus pages used for sample questions, plus a
with/without-RAG comparison for one answer.

## Notebook 2: optional fine-tuning (`Colab_2_Optional_FineTune.ipynb`)
Only if needed. It builds/validates the dataset, then trains with QLoRA into a **new** folder on Drive:
* checkpoints every 50 steps to `MyDrive/final-year-project/checkpoints/<family>`; if Colab disconnects, run the setup cells and the training cell again - it resumes from the last checkpoint automatically (`--resume auto`);
* `INIT_ADAPTER` continues from your existing adapter (read-only copy) instead of starting fresh;
* the result is evaluated with the same command as notebook 1 before you decide to adopt it; then download `new_adapter.zip` and extract it to `backend/models/adapters/<family>/` (keep the old one as a backup).

Time reality on the free tier: Phi-3.5-mini ≈ 1.5-3 h per epoch (1.7k examples); Llama-3.1-8B ≈ 4-8 h per epoch and will need several sessions (resume handles it).
Free sessions can end earlier than 12 h; lower `MAX_EXAMPLES` if needed. Training data labels are rubric-derived (see `reports/MODEL_TEST_RESULTS.md`), so teacher-marked answers should be added for real calibration (CSV merging is supported in `training/build_dataset.py --teacher-csv`).

## Running the same things on your own GPU PC
```
cd backend && pip install -r requirements-llm.txt
set HF_TOKEN=...            (Windows)   export HF_TOKEN=...   (Linux/macOS)
python -m scripts.verify_models                      # verification
python -m training.evaluate_grader --models microsoft meta --conditions rag oracle no_rag --limit 150
```
