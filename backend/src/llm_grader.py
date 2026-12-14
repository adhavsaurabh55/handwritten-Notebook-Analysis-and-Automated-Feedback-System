"""LLM graders (Microsoft Phi / Meta Llama + their trained LoRA adapters). Lazy: nothing heavy is imported until used.

* ``LLMGrader``    - one base model (+ optional adapter) described by a ``ModelSpec``.
* ``ModelManager`` - keeps at most ``MAX_LOADED_MODELS`` (default 1) models in memory and unloads the previous one before
                     another family is used, so both models can be served from one small GPU, one at a time.

Hugging Face authentication uses the HF_TOKEN environment variable (or Colab Secrets). It is never stored or logged.
"""
import gc
import logging
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from src.model_registry import FAMILIES, ModelSpec, resolve

logger = logging.getLogger(__name__)


class ModelUnavailableError(RuntimeError):
    """The requested model family cannot be used (no adapter, incompatible adapter, missing dependency...)."""


def hf_token() -> Optional[str]:
    return os.getenv("HF_TOKEN") or os.getenv("HUGGING_FACE_HUB_TOKEN") or None


class LLMGrader:
    def __init__(self, spec: ModelSpec, device: Optional[str] = None):
        self.spec = spec
        self.family = spec.family
        self.model_name = spec.base_model
        self.adapter_dir = Path(spec.adapter_dir) if spec.adapter_dir else None
        self._requested_device = device
        self._lock = threading.RLock()
        self._model = None
        self._tokenizer = None
        self.adapter_loaded = False
        self.device = None
        self.quantized_4bit = False
        self.load_seconds = None
        self.last_generation_seconds = None
        self.load_count = 0
        self.unload_count = 0

    @property
    def loaded(self) -> bool:
        return self._model is not None

    # ------------------------------------------------------------------ loading
    def _use_4bit(self, torch, device: str) -> bool:
        setting = os.getenv("LLM_LOAD_4BIT", "auto").lower()
        if device != "cuda" or setting in {"0", "false", "no"}:
            return False
        if setting in {"1", "true", "yes"}:
            return True
        free, _ = torch.cuda.mem_get_info()  # auto: fall back to 4-bit when fp16 weights would not fit comfortably
        return free / 1e9 < self.spec.memory_gb["fp16"] * 1.25

    def load(self):
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            started = time.time()
            if self.spec.gguf_path:
                try:
                    from llama_cpp import Llama
                    cpu_total = os.cpu_count() or 4
                    default_threads = max(2, min(8, cpu_total))
                    n_threads = int(os.getenv("META_N_THREADS", str(default_threads)))
                    n_threads_batch = int(os.getenv("META_N_THREADS_BATCH", str(max(n_threads, cpu_total))))
                    self._model = Llama(
                        model_path=self.spec.gguf_path,
                        n_ctx=int(os.getenv("META_N_CTX", "2048")),
                        n_threads=n_threads,
                        n_threads_batch=n_threads_batch,
                        n_batch=int(os.getenv("META_N_BATCH", "512")), n_gpu_layers=0, verbose=False,
                    )
                except Exception as error:
                    raise ModelUnavailableError(f"Could not load local GGUF: {error}") from error
                self.device = "cpu"
                self.adapter_loaded = True  # merged into the exported GGUF
                self.quantized_4bit = True
                self.load_seconds = round(time.time() - started, 1)
                self.load_count += 1
                return
            try:
                import torch
                from transformers import AutoModelForCausalLM, AutoTokenizer
            except ImportError as error:
                raise ModelUnavailableError(
                    "The LLM grader needs 'torch' and 'transformers' (pip install -r backend/requirements-llm.txt)."
                ) from error

            token = hf_token()
            device = self._requested_device or ("cuda" if torch.cuda.is_available() else "cpu")
            tokenizer_source = (
                str(self.adapter_dir) if self.adapter_dir and (self.adapter_dir / "tokenizer_config.json").is_file() else self.model_name
            )
            logger.info("Loading %s (%s) on %s ...", self.spec.label, self.model_name, device)
            try:
                tokenizer = AutoTokenizer.from_pretrained(tokenizer_source, token=token)
                if tokenizer.pad_token_id is None:
                    tokenizer.pad_token = tokenizer.eos_token
                kwargs = {"token": token}
                use_4bit = self._use_4bit(torch, device)
                if use_4bit:
                    try:
                        from transformers import BitsAndBytesConfig
                        import bitsandbytes  # noqa: F401
                    except ImportError as error:
                        raise ModelUnavailableError(
                            "4-bit loading needs 'bitsandbytes' (GPU memory is too small for fp16). pip install bitsandbytes."
                        ) from error
                    kwargs.update(
                        device_map={"": 0},
                        quantization_config=BitsAndBytesConfig(
                            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16,
                            bnb_4bit_use_double_quant=True,
                        ),
                    )
                else:
                    kwargs["torch_dtype"] = torch.float16 if device == "cuda" else torch.bfloat16
                    kwargs["low_cpu_mem_usage"] = True
                model = AutoModelForCausalLM.from_pretrained(self.model_name, **kwargs)
                if self.adapter_dir is not None:
                    from peft import PeftModel

                    model = PeftModel.from_pretrained(model, str(self.adapter_dir))  # read-only: weights are never written
                    self.adapter_loaded = True
                if not use_4bit:
                    model.to(device)
                model.eval()
            except ModelUnavailableError:
                raise
            except Exception as error:
                raise ModelUnavailableError(
                    f"Could not load {self.spec.label} base '{self.model_name}'"
                    f"{' with adapter ' + str(self.adapter_dir) if self.adapter_dir else ''}: {type(error).__name__}: {str(error)[:400]}"
                ) from error
            self._tokenizer, self._model, self.device, self.quantized_4bit = tokenizer, model, device, use_4bit
            self.load_seconds = round(time.time() - started, 1)
            self.load_count += 1

    def unload(self):
        with self._lock:
            was_loaded = self._model is not None
            if self.spec.gguf_path and self._model is not None:
                self._model.close()
            self._model = None
            self._tokenizer = None
            self.adapter_loaded = False
            if was_loaded:
                self.unload_count += 1
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass

    # ------------------------------------------------------------------ inference
    def generate(self, messages: list[dict], max_new_tokens: int = 500) -> str:
        with self._lock:
            self.load()
            if self.spec.gguf_path:
                started = time.time()
                try:
                    response = self._model.create_chat_completion(
                        messages=messages, temperature=0.0,
                        max_tokens=max_new_tokens, response_format={"type": "json_object"},
                    )
                    result = response["choices"][0]["message"]["content"]
                    if not result:
                        raise ValueError("Empty GGUF response")
                    self.last_generation_seconds = round(time.time() - started, 2)
                    return result
                except Exception as error:
                    raise ModelUnavailableError(f"GGUF generation failed: {error}") from error
            import torch

            prompt = self._tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
            inputs = self._tokenizer(prompt, return_tensors="pt", add_special_tokens=False).to(self.device)
            started = time.time()
            with torch.inference_mode():
                outputs = self._model.generate(
                    **inputs,
                    max_new_tokens=max_new_tokens,
                    do_sample=False,
                    pad_token_id=self._tokenizer.pad_token_id,
                    eos_token_id=self._tokenizer.eos_token_id,
                )
            self.last_generation_seconds = round(time.time() - started, 2)
            return self._tokenizer.decode(outputs[0][inputs["input_ids"].shape[-1]:], skip_special_tokens=True)

    def memory_report(self) -> dict:
        report = {"family": self.family, "loaded": self.loaded, "device": self.device, "adapter_loaded": self.adapter_loaded,
                  "quantized_4bit": self.quantized_4bit, "load_seconds": self.load_seconds,
                  "last_generation_seconds": self.last_generation_seconds,
                  "load_count": self.load_count, "unload_count": self.unload_count}
        if self.loaded and self.device == "cuda":
            try:
                import torch

                report["cuda_allocated_gb"] = round(torch.cuda.memory_allocated() / 1e9, 2)
                report["cuda_peak_gb"] = round(torch.cuda.max_memory_allocated() / 1e9, 2)
            except ImportError:
                pass
        return report


class ModelManager:
    """One place that decides which model is resident. Usage is serialised: one generation at a time per process."""

    def __init__(self, max_resident: Optional[int] = None):
        self.max_resident = max(1, int(os.getenv("MAX_LOADED_MODELS", "1")) if max_resident is None else max_resident)
        self._graders: dict[str, LLMGrader] = {}
        self._order: list[str] = []
        self._use_lock = threading.RLock()
        self._batch_lock = threading.Lock()
        self._batch_depth = 0

    def grader_for(self, family: str) -> LLMGrader:
        if family not in FAMILIES:
            raise ModelUnavailableError(f"Unknown model '{family}'.")
        spec = resolve(family)
        if not spec.available:
            raise ModelUnavailableError(f"{spec.label} is not available: " + "; ".join(spec.issues))
        existing = self._graders.get(family)
        if existing is None or existing.spec.base_model != spec.base_model or existing.spec.adapter_dir != spec.adapter_dir or existing.spec.gguf_path != spec.gguf_path:
            if existing is not None:
                existing.unload()
            existing = self._graders[family] = LLMGrader(spec)
        return existing

    @contextmanager
    def session(self, family: str):
        """Hold the model for the duration of a generation; unload other families first to respect GPU memory."""
        with self._use_lock:
            grader = self.grader_for(family)
            if family in self._order:
                self._order.remove(family)
            self._order.append(family)
            if not grader.loaded:
                resident = [f for f in self._order if f != family and self._graders[f].loaded]
                while len(resident) >= self.max_resident:
                    victim = resident.pop(0)
                    logger.info("Unloading %s to free memory for %s", victim, family)
                    self._graders[victim].unload()
            yield grader

    @contextmanager
    def batch(self):
        """Hold loaded models across a multi-question batch, releasing once when the batch finishes."""
        with self._batch_lock:
            self._batch_depth += 1
        try:
            yield
        finally:
            release = False
            with self._batch_lock:
                self._batch_depth = max(0, self._batch_depth - 1)
                release = self._batch_depth == 0
            if release and os.getenv("RELEASE_MODELS_AFTER_USE", "1") == "1":
                self._release_if_idle()

    def _release_if_idle(self):
        with self._use_lock:
            with self._batch_lock:
                if self._batch_depth > 0:
                    return
            for grader in self._graders.values():
                grader.unload()

    def generate(self, family: str, messages: list[dict], max_new_tokens: int = 500) -> str:
        from src.ocr import MODEL_PHASE_LOCK
        with MODEL_PHASE_LOCK, self.session(family) as grader:
            try:
                return grader.generate(messages, max_new_tokens)
            finally:
                with self._batch_lock:
                    defer = self._batch_depth > 0
                if not defer and os.getenv("RELEASE_MODELS_AFTER_USE", "1") == "1":
                    grader.unload()

    def unload_all(self):
        with self._use_lock:
            for grader in self._graders.values():
                grader.unload()

    def status(self) -> list[dict]:
        rows = []
        for family in FAMILIES:
            spec = resolve(family)
            rows.append(
                {
                    "id": family, "label": spec.label, "status": spec.status, "available": spec.available,
                    "base_model": spec.base_model, "adapter_dir": spec.adapter_dir, "issues": spec.issues,
                    "gguf_path": spec.gguf_path,
                    "adapter": None if spec.adapter is None else {
                        "peft_type": spec.adapter.peft_type, "rank": spec.adapter.rank, "base_model": spec.adapter.base_model,
                        "target_modules": spec.adapter.target_modules, "has_weights": spec.adapter.has_weights,
                        "has_tokenizer": spec.adapter.has_tokenizer,
                    },
                    "estimated_gpu_gb": spec.memory_gb,
                    "runtime": self._graders[family].memory_report() if family in self._graders else {"loaded": False},
                }
            )
        return rows
