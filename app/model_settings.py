from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from openai import AsyncOpenAI


TARGETS = {"fufu", "lulu"}
EFFORTS = ("low", "high", "max")
_MODEL_NAME = re.compile(r"^kimi-[A-Za-z0-9._-]+$")
_PROFILE_NAME = re.compile(r"^(?:default|kimi-[A-Za-z0-9._-]+)$")


@dataclass(frozen=True)
class ModelCapability:
    title: str
    efforts: tuple[str, ...]
    default_effort: str
    description: str


MODEL_CAPABILITIES = {
    "kimi-k3.1-pro": ModelCapability(
        "K3.1 Pro 旗舰", EFFORTS, "max", "深度推理；支持 low / high / max"
    ),
    "kimi-k3.1-pro-highspeed": ModelCapability(
        "K3.1 Pro 高速版", EFFORTS, "max", "旗舰高速版；支持 low / high / max"
    ),
    "kimi-k3": ModelCapability(
        "K3 上一代旗舰", EFFORTS, "max", "长上下文与推理；支持 low / high / max"
    ),
}
_UNKNOWN_CAPABILITY = ModelCapability(
    "Kimi 模型", (), "", "模型能力尚未登记；仅允许使用模型默认思考配置"
)


@dataclass(frozen=True)
class CatalogResult:
    models: tuple[str, ...]
    live: bool
    error: str = ""


def capability(model: str) -> ModelCapability:
    return MODEL_CAPABILITIES.get(model, _UNKNOWN_CAPABILITY)


def default_model(target: str) -> str:
    if target == "fufu":
        return os.getenv("KIMI_MODEL", "kimi-k3").strip() or "kimi-k3"
    if target == "lulu":
        return os.getenv("FASTGPT_DEFAULT_PROFILE", "default").strip() or "default"
    raise ValueError(f"未知 LLM 目标：{target}")


def default_effort(target: str) -> str:
    if target == "fufu":
        value = os.getenv("KIMI_REASONING_EFFORT", "").strip().lower()
        return "" if value in {"", "default"} else value
    return ""


def validate_model_name(target: str, model: str) -> str:
    model = model.strip()
    pattern = _MODEL_NAME if target == "fufu" else _PROFILE_NAME
    if target not in TARGETS or not pattern.fullmatch(model):
        raise ValueError("仅允许 Kimi 模型或已登记的 FastGPT Kimi 配置档案")
    return model


def validate_effort(model: str, effort: str) -> str:
    effort = effort.strip().lower()
    if effort in {"", "default", "默认"}:
        return ""
    if effort not in capability(model).efforts:
        supported = " / ".join(capability(model).efforts) or "仅模型默认值"
        raise ValueError(f"{model} 不支持思考强度 {effort}；可选：{supported}")
    return effort


class ModelSettingsStore:
    """Atomic per-group settings for fufu and FastGPT-backed lulu."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else (
            Path(__file__).resolve().parent / "data" / "ModelSettings" / "settings.json"
        )
        self._lock = threading.RLock()

    def _read(self) -> dict:
        if not self.path.exists():
            return {"version": 1, "groups": {}}
        with self.path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or not isinstance(data.get("groups"), dict):
            raise ValueError("模型配置文件的格式无效")
        return data

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self.path)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def get(self, group_id: str, target: str) -> dict:
        if target not in TARGETS:
            raise ValueError(f"未知 LLM 目标：{target}")
        with self._lock:
            stored = self._read()["groups"].get(str(group_id), {}).get(target, {})
        return {
            "model": stored.get("model") or default_model(target),
            "reasoning_effort": stored.get("reasoning_effort", default_effort(target)),
            "customized": bool(stored),
            "updated_by": stored.get("updated_by", ""),
            "updated_at": stored.get("updated_at", ""),
        }

    def set(
        self,
        group_id: str,
        target: str,
        *,
        model: str,
        reasoning_effort: str = "",
        user_id: str = "",
    ) -> dict:
        model = validate_model_name(target, model)
        with self._lock:
            data = self._read()
            group = data["groups"].setdefault(str(group_id), {})
            group[target] = {
                "model": model,
                "reasoning_effort": reasoning_effort,
                "updated_by": str(user_id),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            self._write(data)
        return self.get(group_id, target)

    def reset(self, group_id: str, target: str) -> None:
        with self._lock:
            data = self._read()
            group = data["groups"].get(str(group_id), {})
            group.pop(target, None)
            if group:
                data["groups"][str(group_id)] = group
            else:
                data["groups"].pop(str(group_id), None)
            self._write(data)


class KimiModelCatalog:
    def __init__(self, cache_seconds: int = 300):
        self.cache_seconds = cache_seconds
        self._cached: CatalogResult | None = None
        self._cached_at = 0.0

    async def list_models(self, force: bool = False) -> CatalogResult:
        if not force and self._cached and time.monotonic() - self._cached_at < self.cache_seconds:
            return self._cached
        api_key = os.getenv("KIMI_KEY", "").strip()
        base_url = os.getenv("KIMI_BASE_URL", "https://api.moonshot.cn/v1").strip()
        if not api_key:
            return self._fallback("未配置 KIMI_KEY，显示内置模型目录")
        client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=20)
        try:
            response = await client.models.list()
            models = tuple(sorted({item.id for item in response.data if item.id.startswith("kimi-")}))
            if not models:
                raise RuntimeError("模型接口没有返回 Kimi 模型")
            result = CatalogResult(models, True)
        except Exception as exc:
            result = self._fallback(f"实时模型目录暂不可用：{type(exc).__name__}，显示内置目录")
        finally:
            await client.close()
        self._cached = result
        self._cached_at = time.monotonic()
        return result

    def _fallback(self, error: str) -> CatalogResult:
        models = tuple(dict.fromkeys((*MODEL_CAPABILITIES.keys(), default_model("fufu"))))
        return CatalogResult(models, False, error)


settings_store = ModelSettingsStore()
model_catalog = KimiModelCatalog()
