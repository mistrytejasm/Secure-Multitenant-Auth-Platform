"""Query preprocessing: normalization, decomposition, rewriting.

* **Normalization** - NFC, trim, collapse whitespace, cap length. Cheap and
  always on.
* **Decomposition** - "What is the sick leave policy? And how do I claim
  travel expenses?" is two questions; retrieving for the combined string
  dilutes both. Rule-based: split on question marks (incl. ``？`` and ``؟``)
  when there are 2-4 sub-questions of reasonable length. No LLM cost.
* **Rewriting** - in a conversation, "what about for contractors?" is
  meaningless to a search engine. When there is history, the LLM rewrites the
  follow-up into a standalone question *in the same language*. Without
  history we skip the LLM call entirely (saves latency and tokens).
"""

import re
import unicodedata

from app.core.config import settings
from app.llm.providers import LLMResponse
from app.llm.router import LLMRouter

MAX_QUERY_CHARS = 2000
_Q_SPLIT = re.compile(r"(?<=[?？؟])\s+")

REWRITE_PROMPT_VERSION = "rewrite-v1"
REWRITE_SYSTEM = (
    "You rewrite the user's latest message into ONE standalone search question.\n"
    "Rules:\n"
    "- Resolve pronouns and references using the conversation.\n"
    "- Keep the SAME language as the latest message. Do not translate.\n"
    "- Do not answer the question. Do not add facts.\n"
    "- Output only the rewritten question, nothing else."
)


def normalize_query(text: str) -> str:
    t = unicodedata.normalize("NFC", text)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:MAX_QUERY_CHARS]


def decompose(question: str) -> list[str]:
    """Split a multi-question message into sub-questions (or return it alone)."""
    parts = [p.strip() for p in _Q_SPLIT.split(question) if p.strip()]
    if 2 <= len(parts) <= 4 and all(len(p) >= 12 for p in parts):
        return parts
    return [question]


async def rewrite_with_history(
    router: LLMRouter, question: str, history: list[dict]
) -> tuple[str, LLMResponse | None]:
    """Standalone version of ``question`` given prior turns.

    Returns ``(query, response)``; ``response`` is ``None`` when no LLM call
    was made. On any LLM failure we fall back to the original question -
    retrieval still works, just less precisely.
    """
    if not settings.QUERY_REWRITE_ENABLED or not history:
        return question, None
    convo = "\n".join(f"{m['role'].upper()}: {m['content'][:600]}" for m in history[-6:])
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM},
        {
            "role": "user",
            "content": f"Conversation:\n{convo}\n\nLatest message: {question}\n\nStandalone question:",
        },
    ]
    try:
        resp = await router.generate(messages, max_tokens=120, temperature=0.0, operation="llm_rewrite")
    except Exception:
        return question, None
    rewritten = normalize_query(resp.text.strip().strip('"').split("\n")[0])
    return (rewritten or question), resp
