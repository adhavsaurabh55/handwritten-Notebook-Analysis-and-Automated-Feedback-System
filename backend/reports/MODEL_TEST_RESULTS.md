# Model performance and RAG evaluation report

**Read this first.** The two trained models (Microsoft, Meta) and their adapters were **not available in the development environment**
(no model files were provided, the sandbox has no GPU, 3 GB RAM and no access to huggingface.co). Therefore:

| Item | Status |
|---|---|
| Microsoft model: load, inference, MAE/RMSE, time, GPU memory | **NOT RUN - no numbers exist yet** |
| Meta model: load, inference, MAE/RMSE, time, GPU memory | **NOT RUN - no numbers exist yet** |
| Adapter compatibility logic (registry), sequential loading/unloading, identical prompts for both models, JSON validation, retries, overscore rejection | Tested with fake adapters and a fake model layer (109 automated tests). This proves the *code paths*, not the behaviour of your real weights |
| Real adapter shape check against the real base model, real loading, real inference | **You must run `scripts/verify_models.py` / Colab notebook 1** (instructions in `COLAB_GUIDE.md`) |
| Rule-based grader (offline baseline), retrieval/RAG, dataset | **Measured here** (tables below) |

No Microsoft/Meta accuracy, speed or memory figure appears anywhere in this project because none was measured. Empty rows below are for you to fill from
`reports/model_evaluation.json` and `reports/model_verification.json` after running the Colab notebook.

## 1. What the numbers mean (and do not mean)

* **Gold marks are rubric-derived, not teacher marks.** The dataset (`data/teacher_dataset`, 2,263 records) is built from the syllabus PDFs: each reference point is a sentence
  that exists verbatim on a cited PDF page, marks are computed point-by-point from a stated rubric, and student answers are controlled transformations of the reference
  (correct, reworded, partial, half-stated, incomplete, spelling mistakes, irrelevant sentence, wrong key term, extra valid detail, unrelated, blank). The metrics therefore show how
  closely a grader follows that rubric on identical cases. They are **not** agreement with human teachers and will not transfer one-to-one to real children's handwriting.
* Answers read more like textbook text than a child's writing; wording variety is template-based. Only 428 distinct questions exist (about 5 answers each).
* The rule-based grader was developed while looking at the first dataset seed (7). Fresh seeds 99 and 123 were generated afterwards from the same generator and never used for tuning;
  they are the fairer numbers but share the generator's distribution.
* Two design choices were made *after* measurement and are switchable: `COUNT_LIST_ITEMS` and `CHAPTER_SUPPORT`. Their effect is reported openly below.

## 2. Dataset quality (`python -m training.validate_dataset`)

Shipped dataset: **2,263 records, 0 errors, 184 warnings.** Checks: schema; marks within 0-max in half steps; scheme marks sum to max; awarded marks equal to marks recomputed independently
from the per-point statuses; never full marks with a missing/partial/wrong point; blank = 0; every scheme clause found verbatim on the cited PDF page (grounding); minimum reference length per mark band
(1: 1 word, 2: 12, 3: 24, 5: 45 words; all 5-mark references have 5 scheme points); exact duplicates; control characters.
The 184 warnings are near-identical answers that legitimately differ by one rubric step (for example the same answer with and without an added irrelevant sentence, -0.5).
Counts: 1-mark 677, 2-mark 560, 3-mark 480, 5-mark 546; English 597, Maths 798, EVS 868; 11 answer variants. Two further seeds (99, 123) also validate with 0 errors.
**Automated validation cannot judge whether a question and its reference make sense together.** `dataset_review_sample.md` lists 40 random records with a tick box for a human spot-check; please read them
(if more than about 10% look wrong, adjust the filters in `training/teacher_dataset.py` and regenerate).
Not generated: 8-10 mark essays (5 is the top band; the app itself accepts up to 20 marks per question). Textbook exercise questions are off by default because matching their answers by similarity was unreliable.

## 3. Rule-based baseline (the only grader measured here)

Conditions: `rag` = the real pipeline (retrieved passages + marking scheme derived from them); `oracle` = the dataset's own scheme (upper bound). n = 1,140 per row (stratified by marks).
MAE/RMSE in marks; exact = same mark; ±0.5 / ±1 = within that many marks; partial ρ = Spearman rank correlation on partially-correct answers.

| run | condition | MAE | RMSE | exact | ±0.5 | ±1 | partial ρ |
|---|---|---|---|---|---|---|---|
| fresh seed 99 | rag | 0.433 | 0.822 | 59.1% | 71.7% | 93.5% | 0.59 |
| fresh seed 99 | oracle | 0.280 | 0.528 | 65.6% | 82.4% | 97.6% | 0.63 |
| fresh seed 123 (default) | rag | 0.360 | 0.688 | 62.4% | 76.4% | 95.6% | 0.67 |
| fresh seed 123 (default) | oracle | 0.250 | 0.470 | 67.6% | 83.6% | 98.9% | 0.65 |
| shipped test split (tuned against) | rag | 0.462 | 0.916 | 58.2% | 72.9% | 93.2% | 0.56 |

Inference time: about 0.02 s per answer on 1 CPU (no neural model). Error by length (seed 123, rag): 1 mark MAE 0.28, 2 marks 0.28, 3 marks 0.34, **5 marks 0.53 (87% within one mark)**.
Weakest answer types: *correct but reworded* (MAE 0.79) and *half-stated* (0.61); strongest: blank, unrelated, extra valid detail, full verbatim answers (MAE 0.17 or less).
Reading: the baseline follows the rubric well on textbook-like text and is clearly weaker when students rephrase; that is the gap the Microsoft/Meta models are meant to close.

### Switchable choices, measured on fresh seed 123 (`rag`)
| setting | MAE | exact | ±1 |
|---|---|---|---|
| default (list-item counting ON, chapter-level evidence ON) | 0.360 | 62.4% | 95.6% |
| `COUNT_LIST_ITEMS=0` | 0.302 | 66.0% | 97.9% |
| `CHAPTER_SUPPORT=0` (evidence = top passages only) | **1.150** | 38.9% | 70.2% |

* Counting each supported item in a list ("pockets, under his chair and near the window") as a separate point is **on** by default because it gives the sensible mark for such answers
  (3/3 instead of 1/3), but it *lowers* agreement with the synthetic rubric, which awards one point per textbook clause. Which is right depends on real teachers; decide with teacher-marked data.
* **Chapter-level evidence matters a lot for open-ended questions:** verifying a student's points against the whole identified chapter instead of only the top 3-5 passages cut MAE from 1.15 to 0.36. This is the clearest measured benefit of the RAG design.

## 4. Retrieval (RAG) quality (`python -m training.evaluate_retrieval`)
428 distinct dataset questions with known source PDF page. Encoder: offline hashing encoder; vector search: FAISS (identical results to the NumPy fallback, covered by a test).

| metric | with chapter hint | no hint |
|---|---|---|
| correct **chapter (PDF)** in top 1 / 3 / 4 / 5 | 91.4% / 95.7% / 95.9% / 96.2% | 86.1% / 93.3% / 94.2% / 95.0% |
| exact **page** in top 1 / 3 / 4 / 5 | 27.1% / 54.2% / 62.8% / 68.1% | 38.9% / 64.3% / 72.7% / 77.5% |

Subject identified from the question text alone: **95.9%**; chapter identified: **89.9%**. Page-level recall is modest because broad questions ("describe X") legitimately match several pages of a chapter;
the grader therefore also receives chapter-level evidence. The chapter hint improves chapter recall but slightly lowers exact-page recall (it favours the whole chapter). Semantic (MiniLM) embeddings could not be measured here and are likely to retrieve paraphrased questions better; re-run
`python -m training.evaluate_retrieval` after installing `requirements-llm.txt` to get those numbers.
Other tested RAG behaviour: no near-duplicate passages in the context; subject/chapter metadata preserved; adding a chapter re-embeds only that document; unrelated queries raise "no evidence" and weak matches are flagged for teacher review; the marking scheme never uses exercises, quotations or word lists (a verse chapter yields no scheme rather than a misleading one).

## 5. Grading with RAG vs without RAG, Microsoft vs Meta, existing vs optimised
* **Rule-based:** cannot grade without retrieval. The measurable RAG effect is the evidence-scope ablation above (MAE 1.15 -> 0.36).
* **Microsoft vs Meta, with vs without RAG, before vs after optimisation:** not measurable here. The harness exists and is tested on the rule-based grader: it runs identical test cases through each model under the conditions `rag`, `oracle`, `no_rag` and reports MAE, RMSE, exact, within-0.5/1, partial-credit rank correlation, valid-output rate, marks above maximum, seconds per answer and peak GPU memory.
  "Existing vs optimised" means: run notebook 1 with your adapters as they are, then with a `prompt_template.json` (if your adapters were trained with another prompt) or a new adapter from notebook 2, and compare the two JSON reports.

### Results table to complete from `reports/model_evaluation.json`
| model | condition | n | valid JSON | MAE | RMSE | exact | ±1 | partial ρ | s/answer | peak GPU GB |
|---|---|---|---|---|---|---|---|---|---|---|
| Microsoft | rag | | | | | | | | | |
| Microsoft | no_rag | | | | | | | | | |
| Meta | rag | | | | | | | | | |
| Meta | no_rag | | | | | | | | | |

Decide about extra training from that table. Rule of thumb: a low valid-JSON rate or frequent marks above the maximum means fix the prompt first; consistently large MAE on the `oracle` condition means the model itself needs more training; a large gap between `rag` and `oracle` means improve retrieval or the scheme, not the model.

## 6. How to regenerate every number here
`cd backend && bash scripts/run_all_reports.sh` (about 6-8 minutes, no GPU) rebuilds the datasets, validates them and re-runs all evaluations; `python -m scripts.summarize_reports` writes `RESULTS_TABLES.md`.
