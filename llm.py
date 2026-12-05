"""OpenAI-compatible client (Groq or Ollama) with per-case token accounting."""
import json
import re
import time
from collections import defaultdict

from openai import OpenAI, RateLimitError

import config

USAGE = defaultdict(lambda: {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0})
_client = None


def _get():
    global _client
    if _client is None:
        p = config.PROVIDERS[config.LLM_PROVIDER]
        if config.LLM_PROVIDER == "groq" and not p["api_key"]:
            raise RuntimeError("GROQ_API_KEY missing: add it to .env, set LLM_PROVIDER=ollama, or use --mode scripted.")
        _client = OpenAI(base_url=p["base_url"], api_key=p["api_key"])
    return _client


def chat(system: str, user: str, max_tokens: int = 300, case_id: str | None = None) -> str:
    p = config.PROVIDERS[config.LLM_PROVIDER]
    for attempt in range(5):
        try:
            r = _get().chat.completions.create(
                model=p["model"], temperature=0, max_tokens=max_tokens,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
            if case_id:
                u = USAGE[case_id]
                u["calls"] += 1
                if getattr(r, "usage", None):
                    u["prompt_tokens"] += r.usage.prompt_tokens or 0
                    u["completion_tokens"] += r.usage.completion_tokens or 0
            return (r.choices[0].message.content or "").strip()
        except RateLimitError:
            time.sleep(2 ** attempt)
    raise RuntimeError("LLM rate limit hit repeatedly: wait a minute or use LLM_PROVIDER=ollama / --mode scripted.")


def chat_json(system: str, user: str, max_tokens: int = 300, case_id: str | None = None):
    raw = chat(system, user, max_tokens, case_id)
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def cost_usd(case_id: str) -> float:
    u = USAGE.get(case_id)
    if not u:
        return 0.0
    return (u["prompt_tokens"] * config.PRICE_IN_PER_M + u["completion_tokens"] * config.PRICE_OUT_PER_M) / 1e6
