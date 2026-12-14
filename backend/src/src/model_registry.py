"""Registry of the two grading-model families (Microsoft and Meta) and their trained LoRA adapters.

Everything here is pure file/JSON inspection: nothing is loaded, nothing is modified, and no weights are ever
written. Compatibility is decided from the adapter's own ``adapter_config.json`` so the app uses the base model the
adapter was actually trained on instead of guessing.

Where adapters are looked up (first match wins), for each family:
    backend/models/adapters/<family>/            e.g. models/adapters/microsoft, models/adapters/meta
    <FAMILY>_ADAPTER_DIR                         environment override (absolute path)
    backend/models/grader_adapter/               legacy single adapter; assigned to a family from the base model
                                                 it names in adapter_config.json (or GRADER_ADAPTER_FAMILY)
"""
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from src.paths import GRADER_ADAPTER_DIR, MODELS_DIR, BACKEND_DIR

FAMILIES = {
    "microsoft": {
        "label": "Microsoft (Phi)",
        "default_base": os.getenv("MICROSOFT_BASE_MODEL", "microsoft/Phi-3.5-mini-instruct"),
        "keywords": ("phi", "microsoft"),
        # approximate GPU memory for the weights alone (GB): fp16 / 4-bit. These are ESTIMATES, not measurements.
        "memory_gb": {"fp16": 7.7, "4bit": 2.8},
    },
    "meta": {
        "label": "Meta (Llama)",
        "default_base": os.getenv("META_BASE_MODEL", "meta-llama/Llama-3.1-8B-Instruct"),
        "keywords": ("llama", "meta-llama"),
        "memory_gb": {"fp16": 16.1, "4bit": 5.7},
    },
}
SUPPORTED_PEFT_TYPES = {"LORA"}
LLAMA_STYLE_MODULES = {"q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"}
PHI3_FUSED_MODULES = {"qkv_proj", "gate_up_proj"}


@dataclass
class AdapterInfo:
    path: str
    exists: bool = False
    has_config: bool = False
    has_weights: bool = False
    has_tokenizer: bool = False
    peft_type: Optional[str] = None
    base_model: Optional[str] = None
    rank: Optional[int] = None
    target_modules: list = field(default_factory=list)
    detected_family: Optional[str] = None
    issues: list = field(default_factory=list)


@dataclass
class ModelSpec:
    family: str
    label: str
    base_model: str
    adapter_dir: Optional[str]
    adapter: Optional[AdapterInfo]
    status: str  # ready | base_only | incompatible | missing
    available: bool
    issues: list
    memory_gb: dict

    gguf_path: Optional[str] = None

    def as_dict(self) -> dict:
        data = asdict(self)
        return data


def family_of(model_name: Optional[str]) -> Optional[str]:
    """Which family a base-model id belongs to ('meta-llama/Llama-3.1-8B-Instruct' -> 'meta')."""
    text = (model_name or "").lower()
    for family, spec in FAMILIES.items():
        if any(keyword in text for keyword in spec["keywords"]):
            return family
    return None


def _normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.replace("\\", "/").rstrip("/").split("/")[-1].lower())


def inspect_adapter(adapter_dir: Path) -> AdapterInfo:
    """Read-only inspection of a PEFT adapter directory."""
    adapter_dir = Path(adapter_dir)
    info = AdapterInfo(path=str(adapter_dir), exists=adapter_dir.is_dir())
    if not info.exists:
        info.issues.append("directory does not exist")
        return info
    config_path = adapter_dir / "adapter_config.json"
    info.has_config = config_path.is_file()
    info.has_weights = (adapter_dir / "adapter_model.safetensors").is_file() or (adapter_dir / "adapter_model.bin").is_file()
    info.has_tokenizer = (adapter_dir / "tokenizer_config.json").is_file() or (adapter_dir / "tokenizer.json").is_file()
    if not info.has_config:
        info.issues.append("adapter_config.json is missing")
        return info
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        info.issues.append(f"adapter_config.json cannot be read: {error}")
        return info
    info.peft_type = str(config.get("peft_type", "")).upper() or None
    info.base_model = config.get("base_model_name_or_path") or None
    info.rank = config.get("r")
    modules = config.get("target_modules") or []
    info.target_modules = sorted(modules) if isinstance(modules, (list, set)) else [str(modules)]
    info.detected_family = family_of(info.base_model)
    if not info.has_weights:
        info.issues.append("adapter weights (adapter_model.safetensors / .bin) are missing")
    if info.peft_type and info.peft_type not in SUPPORTED_PEFT_TYPES:
        info.issues.append(f"peft_type {info.peft_type} is not supported (LoRA/QLoRA adapters only)")
    if not info.base_model:
        info.issues.append("adapter_config.json does not name its base model (base_model_name_or_path)")
    return info


def _compatibility_issues(family: str, info: AdapterInfo, base_model: str) -> list:
    """Reasons this adapter must NOT be attached to this family / base model."""
    issues = list(info.issues)
    if info.detected_family and info.detected_family != family:
        issues.append(
            f"adapter was trained on '{info.base_model}' ({info.detected_family}); it cannot be used with the {family} family"
        )
    if info.base_model and _normalize_name(info.base_model) != _normalize_name(base_model):
        issues.append(f"adapter base model '{info.base_model}' differs from the configured base model '{base_model}'")
    targets = set(info.target_modules)
    base_lower = (info.base_model or base_model).lower()
    if "phi-3" in base_lower or "phi3" in base_lower:
        if targets and not targets & PHI3_FUSED_MODULES and targets <= LLAMA_STYLE_MODULES:
            issues.append("adapter targets Llama-style modules (q_proj/k_proj/...) but Phi-3 uses fused qkv_proj/gate_up_proj")
    if "llama" in base_lower and targets & PHI3_FUSED_MODULES:
        issues.append("adapter targets Phi-3 fused modules (qkv_proj/gate_up_proj) that do not exist in Llama")
    return issues


def _adapter_candidates(family: str) -> list:
    candidates = []
    override = os.getenv(f"{family.upper()}_ADAPTER_DIR")
    if override:
        candidates.append(Path(override))
    candidates.append(MODELS_DIR / "adapters" / family)
    legacy = GRADER_ADAPTER_DIR
    if legacy.is_dir():
        legacy_info = inspect_adapter(legacy)
        legacy_family = os.getenv("GRADER_ADAPTER_FAMILY") or legacy_info.detected_family
        if legacy_family == family:
            candidates.append(legacy)
    return candidates


def resolve(family: str) -> ModelSpec:
    """Decide what can be loaded for a family, without loading it."""
    if family not in FAMILIES:
        raise KeyError(f"Unknown model family '{family}'. Choose one of: {', '.join(FAMILIES)}.")
    config = FAMILIES[family]
    if family == "meta" and os.getenv("META_INFERENCE_BACKEND", "gguf").lower() == "gguf":
        path = Path(os.getenv("META_GGUF_PATH", str(MODELS_DIR / "gguf" / "meta_autograde_Q4_K_M.gguf")))
        if not path.is_absolute():
            path = BACKEND_DIR / path
        issues = []
        try:
            with path.open("rb") as stream:
                if stream.read(4) != b"GGUF":
                    issues.append("Invalid GGUF header")
        except OSError:
            issues.append(f"GGUF model not found: {path}")
        directory = next((d for d in _adapter_candidates(family) if d.is_dir()), None)
        info = inspect_adapter(directory) if directory else None
        base = os.getenv("META_BASE_MODEL") or (info.base_model if info else None) or "meta-llama/Llama-3.2-3B-Instruct"
        return ModelSpec(family, config["label"], base, str(directory) if directory else None, info,
                         "ready" if not issues else "missing", not issues, issues,
                         {"fp16": 6.4, "4bit": 2.0}, str(path))
    allow_base_only = os.getenv("ALLOW_BASE_WITHOUT_ADAPTER", "0") == "1"
    for directory in _adapter_candidates(family):
        if not directory.is_dir():
            continue
        info = inspect_adapter(directory)
        # Use the base model the adapter was trained on unless the user pinned one explicitly.
        pinned = os.getenv(f"{family.upper()}_BASE_MODEL")
        base_model = pinned or info.base_model or config["default_base"]
        issues = _compatibility_issues(family, info, base_model)
        if issues:
            return ModelSpec(family, config["label"], base_model, str(directory), info, "incompatible", False, issues, config["memory_gb"])
        return ModelSpec(family, config["label"], base_model, str(directory), info, "ready", True, [], config["memory_gb"])
    base_model = os.getenv(f"{family.upper()}_BASE_MODEL") or config["default_base"]
    if allow_base_only:
        return ModelSpec(
            family, config["label"], base_model, None, None, "base_only", True,
            ["no trained adapter found: using the UNTUNED base model (ALLOW_BASE_WITHOUT_ADAPTER=1)"], config["memory_gb"],
        )
    return ModelSpec(
        family, config["label"], base_model, None, None, "missing", False,
        [f"no adapter found; place it in backend/models/adapters/{family}/ (or set {family.upper()}_ADAPTER_DIR)"], config["memory_gb"],
    )


def resolve_all() -> dict:
    return {family: resolve(family) for family in FAMILIES}
