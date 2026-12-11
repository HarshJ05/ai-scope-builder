"""Creates the LLM (Gemini) and the embedding model through LangChain."""

import re
import time
from functools import lru_cache

from langchain_core.runnables import RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI

from src import config


def check_key():
    if not config.GOOGLE_API_KEY:
        raise RuntimeError(
            "GOOGLE_API_KEY is missing. Copy .env.example to .env and paste your Gemini key "
            "(free from https://aistudio.google.com/apikey). The key in ../review-rag/.env is also picked up automatically."
        )


@lru_cache(maxsize=1)
def available_models() -> tuple:
    """Names of the chat models this API key can use (empty if the list can't be fetched)."""
    try:
        from google import genai

        client = genai.Client(api_key=config.GOOGLE_API_KEY)
        names = []
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" in actions:
                names.append(m.name.removeprefix("models/"))
        return tuple(names)
    except Exception:
        return ()


def _version(name: str) -> float:
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    return float(nums[0]) if nums else 0.0


@lru_cache(maxsize=1)
def chat_model_candidates() -> tuple:
    """
    Models to try, in order. Google retires names (gemini-2.5-flash stopped working for new keys)
    and its servers are sometimes overloaded (503), so we keep backups:
      1. the configured model (if this key can use it)
      2. the newest general "flash" models
      3. the newest "flash-lite" model (smaller, usually less busy)
    """
    names = available_models()
    wanted = config.CHAT_MODEL
    if not names:
        return (wanted,)
    skip = ("image", "tts", "live", "audio", "exp", "thinking", "embedding", "robotics", "computer", "native")
    usable = [n for n in names if "flash" in n and not any(x in n for x in skip)]
    flash = sorted([n for n in usable if "lite" not in n and "preview" not in n], key=_version, reverse=True)
    lite = sorted([n for n in usable if "lite" in n and "preview" not in n], key=_version, reverse=True)
    ordered = ([wanted] if wanted in names else []) + flash[:2] + lite[:1]
    unique = list(dict.fromkeys(ordered))
    return tuple(unique) or (wanted,)


def resolve_chat_model() -> str:
    return chat_model_candidates()[0]


def _make_chat(model: str, temperature: float):
    extra = {}
    if "lite" not in model:
        # Newer Gemini models "think" before answering, which made answers take minutes.
        # Writing SQL or summarising reviews doesn't need deep reasoning, so keep it low.
        extra["reasoning_effort"] = "low"
    return ChatGoogleGenerativeAI(
        model=model,
        temperature=temperature,
        google_api_key=config.GOOGLE_API_KEY,
        timeout=60,      # scope steps write a lot of JSON, so allow up to 60s before moving to the backup
        max_retries=0,   # no same-model retry: the backup model IS the retry
        **extra,
    )


# Models that failed recently are tried LAST for a few minutes ("circuit breaker"),
# so the app doesn't keep waiting on an overloaded model for every single call.
_FAILED_AT = {}
COOLDOWN_SECONDS = 300


def _healthy_first(models: list) -> list:
    now = time.time()
    healthy = [m for m in models if now - _FAILED_AT.get(m, 0) > COOLDOWN_SECONDS]
    return healthy + [m for m in models if m not in healthy]


def get_llm(temperature: float = 0.0, fast: bool = False):
    """
    fast=True puts the lighter "flash-lite" model first: answers come back much quicker,
    with slightly weaker reasoning. A classic speed-vs-quality product trade-off.
    temperature=0 -> the model gives the same, most likely answer each time (good for SQL).
    Fallbacks: if a model is overloaded or too slow, the same request goes to the next model.
    A model that just failed is moved to the back of the line for 5 minutes.
    Every call is logged (model, seconds, error) in app_log.txt.
    """
    check_key()
    models = list(chat_model_candidates())
    if fast:
        models.sort(key=lambda m: 0 if "lite" in m else 1)
    chats = {m: _make_chat(m, temperature) for m in models}

    def call(prompt_value):
        last_error = None
        for m in _healthy_first(models):
            start = time.time()
            try:
                out = chats[m].invoke(prompt_value)
                log(f"  llm {m}: ok in {time.time() - start:.1f}s")
                _FAILED_AT.pop(m, None)
                return out
            except Exception as e:
                msg = str(e)
                log(f"  llm {m}: failed after {time.time() - start:.1f}s ({type(e).__name__}: {msg[:120]})")
                if "API key" in msg or "PERMISSION_DENIED" in msg:
                    raise  # a key problem won't be fixed by another model
                _FAILED_AT[m] = time.time()
                last_error = e
        raise last_error

    return RunnableLambda(call)


def log(text: str):
    """Appends a line to app_log.txt so problems can be diagnosed later (never logs the API key)."""
    import datetime

    try:
        with open(config.ROOT / "app_log.txt", "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%H:%M:%S} {text}\n")
    except OSError:
        pass


def _message_to_text(message) -> str:
    """Newer Gemini models can return a list of content blocks instead of a plain string."""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "".join(parts)


# Use this at the end of every chain:  prompt | llm | to_text
to_text = RunnableLambda(_message_to_text)
