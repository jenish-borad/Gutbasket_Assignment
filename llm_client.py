"""Unified multi-provider LLM client for Brew Buddy (Gemini, Groq, OpenAI, Anthropic, OpenAI-compatible)."""

from __future__ import annotations

import os
import time
from typing import Tuple

import requests
from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODELS = {
    "gemini": {
        "baseline": "gemini-2.5-flash",
        "fast": "gemini-flash-lite-latest",
    },
    "groq": {
        "baseline": "llama-3.3-70b-versatile",
        "fast": "llama-3.1-8b-instant",
    },
    "openai": {
        "baseline": "gpt-4o",
        "fast": "gpt-4o-mini",
    },
    "anthropic": {
        "baseline": "claude-sonnet-4-5",
        "fast": "claude-haiku-4-5",
    },
    "openai_compatible": {
        "baseline": "llama3.1:8b",
        "fast": "llama3.1:8b",
    },
}

# Approximate public API pricing in USD per 1M tokens (input, output)
# Used for transparent cost estimation in eval/run_eval.py.
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-flash-lite-latest": (0.10, 0.40),
    "gemini-3.1-flash-lite": (0.10, 0.40),
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-haiku-4-5": (0.80, 4.00),
}


def get_provider() -> str:
    return os.getenv("LLM_PROVIDER", "gemini").strip().lower()


def get_model_name(tier: str = "baseline", provider: str | None = None) -> str:
    prov = (provider or get_provider()).lower()
    if tier == "fast":
        override = os.getenv("FAST_MODEL", "").strip()
    else:
        override = os.getenv("BASELINE_MODEL", "").strip()
    if override:
        return override
    return DEFAULT_MODELS.get(prov, DEFAULT_MODELS["gemini"]).get(tier, "gemini-2.5-flash")


def get_pricing_usd_per_1m(model: str) -> tuple[float, float]:
    if model in MODEL_PRICING_USD_PER_1M:
        return MODEL_PRICING_USD_PER_1M[model]
    # Partial prefix match fallback
    for known, prices in MODEL_PRICING_USD_PER_1M.items():
        if model.startswith(known):
            return prices
    return (0.30, 2.50)


def estimate_cost_inr(
    model: str,
    input_tokens: int,
    output_tokens: int,
    usd_to_inr: float | None = None,
) -> float:
    if model in ("rule-based", "cache"):
        return 0.0
    rate = usd_to_inr if usd_to_inr is not None else float(os.getenv("USD_TO_INR", "85.0"))
    in_price, out_price = get_pricing_usd_per_1m(model)
    usd = (input_tokens / 1_000_000.0) * in_price + (output_tokens / 1_000_000.0) * out_price
    return usd * rate


def _require_key(env_var: str, provider: str) -> str:
    key = os.getenv(env_var, "").strip()
    if not key:
        raise RuntimeError(
            f"Missing {env_var} for LLM_PROVIDER='{provider}'. "
            f"Copy .env.example to .env and add your {env_var}."
        )
    return key


def _post_with_retry(url: str, *, headers: dict, json_body: dict, timeout: int = 45, max_retries: int = 4) -> requests.Response:
    for attempt in range(max_retries + 1):
        resp = requests.post(url, headers=headers, json=json_body, timeout=timeout)
        if resp.status_code != 429 or attempt == max_retries:
            resp.raise_for_status()
            return resp
        retry_after = resp.headers.get("Retry-After")
        wait_s = float(retry_after) if retry_after and retry_after.isdigit() else min(2.0 ** (attempt + 1), 16.0)
        time.sleep(wait_s)
    resp.raise_for_status()
    return resp


def _call_gemini(system: str, user: str, model: str, timeout: int = 45) -> Tuple[str, int, int]:
    api_key = _require_key("GEMINI_API_KEY", "gemini")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }
    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"temperature": 0.2},
    }
    resp = _post_with_retry(url, headers=headers, json_body=payload, timeout=timeout)
    data = resp.json()
    candidates = data.get("candidates") or []
    text = ""
    if candidates:
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts).strip()
    usage = data.get("usageMetadata", {})
    tok_in = int(usage.get("promptTokenCount", 0))
    tok_out = int(usage.get("candidatesTokenCount", 0))
    return text, tok_in, tok_out


def _call_openai_chat(
    base_url: str,
    api_key: str,
    system: str,
    user: str,
    model: str,
    timeout: int = 45,
) -> Tuple[str, int, int]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    text = data["choices"][0]["message"]["content"].strip()
    usage = data.get("usage", {})
    tok_in = int(usage.get("prompt_tokens", 0))
    tok_out = int(usage.get("completion_tokens", 0))
    return text, tok_in, tok_out


def _call_anthropic(system: str, user: str, model: str, timeout: int = 45) -> Tuple[str, int, int]:
    api_key = _require_key("ANTHROPIC_API_KEY", "anthropic")
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": model,
        "max_tokens": 512,
        "temperature": 0.2,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    blocks = data.get("content") or []
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
    usage = data.get("usage", {})
    tok_in = int(usage.get("input_tokens", 0))
    tok_out = int(usage.get("output_tokens", 0))
    return text, tok_in, tok_out


def call_llm(
    system: str,
    user: str,
    tier: str = "baseline",
    provider: str | None = None,
    model: str | None = None,
) -> Tuple[str, int, int]:
    """Call configured LLM provider and return (answer_text, input_tokens, output_tokens)."""
    prov = (provider or get_provider()).lower()
    chosen_model = model or get_model_name(tier=tier, provider=prov)

    if prov == "gemini":
        return _call_gemini(system, user, chosen_model)
    if prov == "groq":
        key = _require_key("GROQ_API_KEY", "groq")
        return _call_openai_chat("https://api.groq.com/openai/v1", key, system, user, chosen_model)
    if prov == "openai":
        key = _require_key("OPENAI_API_KEY", "openai")
        return _call_openai_chat("https://api.openai.com/v1", key, system, user, chosen_model)
    if prov == "anthropic":
        return _call_anthropic(system, user, chosen_model)
    if prov == "openai_compatible":
        base_url = os.getenv("OPENAI_COMPAT_BASE_URL", "http://127.0.0.1:11434/v1")
        key = os.getenv("OPENAI_COMPAT_API_KEY", "")
        return _call_openai_chat(base_url, key, system, user, chosen_model)

    raise ValueError(
        f"Unsupported LLM_PROVIDER '{prov}'. Choose gemini, groq, openai, anthropic, or openai_compatible."
    )
