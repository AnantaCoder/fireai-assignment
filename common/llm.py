"""The ONLY place in the repo that talks to an LLM (Gemini, free tier).

Every call is recorded to llm_cache/<tag>/<hash>.json together with its latency
and token counts. That gives us:
  * reproducibility - `python run_all.py` replays recorded answers, so every
    number in RESULTS_*.md is regenerated without an API key or quota;
  * honest measurements - latency and tokens are the ones observed live;
  * determinism tests - `repeat=k` makes the k-th repeat a separate live call.

Modes (env LLM_MODE):
  replay (default) - cache only; a missing entry raises CacheMiss
  record           - use cache when present, otherwise call Gemini and save
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "llm_cache"

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:  # optional
    pass

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
FAST_MODEL = os.getenv("GEMINI_FAST_MODEL", "gemini-2.5-flash-lite")
MIN_INTERVAL_S = float(os.getenv("GEMINI_MIN_INTERVAL_S", "6.5"))  # stay under free-tier RPM

# Paid-tier list prices, USD per 1M tokens (input, output incl. thinking).
# We run on the free tier, but report what the same traffic would cost at list
# price so that "cost per 1,000 requests" means something. Check ai.google.dev/pricing.
PRICE_USD_PER_M = {
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
}


class CacheMiss(RuntimeError):
    pass


@dataclass
class LLMResult:
    text: str
    model: str
    latency_s: float
    input_tokens: int
    output_tokens: int        # includes thinking tokens (billed as output)
    from_cache: bool

    @property
    def cost_usd(self) -> float:
        pin, pout = PRICE_USD_PER_M.get(self.model, (0.30, 2.50))
        return (self.input_tokens * pin + self.output_tokens * pout) / 1e6

    def json(self):
        return parse_json(self.text)


def parse_json(text: str):
    """Models sometimes wrap JSON in ``` fences; strip them before parsing."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1)
    return json.loads(t)


_last_call = 0.0


def _live_call(prompt: str, model: str, temperature: float, json_mode: bool, thinking_budget: int | None):
    global _last_call
    from google import genai
    from google.genai import types

    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in .env to record new LLM responses")
    client = genai.Client(api_key=key)
    cfg = dict(temperature=temperature)
    if json_mode:
        cfg["response_mime_type"] = "application/json"
    if thinking_budget is not None:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)

    for attempt in range(6):
        wait = MIN_INTERVAL_S - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        t0 = time.perf_counter()
        try:
            resp = client.models.generate_content(model=model, contents=prompt,
                                                  config=types.GenerateContentConfig(**cfg))
            latency = time.perf_counter() - t0
            _last_call = time.time()
            u = resp.usage_metadata
            out_tokens = (u.candidates_token_count or 0) + (getattr(u, "thoughts_token_count", 0) or 0)
            return resp.text or "", latency, u.prompt_token_count or 0, out_tokens
        except Exception as e:  # rate limits / transient errors: back off and retry
            _last_call = time.time()
            msg = str(e)
            if "PerDay" in msg or "per day" in msg.lower():
                # Daily free-tier quota is gone: treat as "not recorded" so runs finish and report gaps.
                raise CacheMiss(f"daily quota exhausted for {model}: {msg[:120]}")
            if attempt == 5 or not any(s in msg for s in ("429", "RESOURCE_EXHAUSTED", "503", "500", "UNAVAILABLE")):
                raise
            delay = 20 * (attempt + 1)
            m = re.search(r"retry in ([\d.]+)s", msg) or re.search(r"retryDelay': '(\d+)s", msg)
            if m:
                delay = float(m.group(1)) + 2
            print(f"  [gemini] {msg[:80]}... retrying in {delay:.0f}s")
            time.sleep(delay)


def call(prompt: str, *, tag: str, model: str | None = None, temperature: float = 0.0,
         json_mode: bool = True, repeat: int = 0, thinking_budget: int | None = None) -> LLMResult:
    model = model or DEFAULT_MODEL
    key_src = json.dumps([model, prompt, temperature, json_mode, repeat, thinking_budget])
    h = hashlib.sha256(key_src.encode()).hexdigest()[:24]
    path = CACHE_DIR / tag / f"{h}.json"
    if path.exists():
        d = json.loads(path.read_text(encoding="utf-8"))
        return LLMResult(d["text"], d["model"], d["latency_s"], d["input_tokens"], d["output_tokens"], True)
    if os.getenv("LLM_MODE", "replay") != "record":
        raise CacheMiss(f"No recorded response for tag={tag} hash={h}; run with LLM_MODE=record")
    text, latency, tin, tout = _live_call(prompt, model, temperature, json_mode, thinking_budget)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model": model, "temperature": temperature, "repeat": repeat,
                                "latency_s": round(latency, 3), "input_tokens": tin, "output_tokens": tout,
                                "prompt_sha": h, "text": text}, indent=1), encoding="utf-8")
    return LLMResult(text, model, latency, tin, tout, False)
