"""Dialogflow CX webhook adapter for the RAG engine.

Dialogflow CX owns the conversation (intents, sessions, channels). Each
intent route calls the webhook with a *tag*; the tag decides how the RAG
engine is run:

- query_* tags: Dialogflow already classified the question, so Guardrail and
  Router are skipped. A-type intents search the law collection (with the
  confidence threshold); the B-type intent searches books + laws.
- ``fallback``: the no-match path. The full pipeline runs, so the Guardrail
  decides between "out of scope" and a general labor-law answer.

This module has no heavy imports so it can be tested without the embedding
model.
"""
import re
from collections.abc import Callable
from typing import Any, Literal

# tag -> forced query type (None = run Guardrail + Router)
TAG_QUERY_TYPE: dict[str, Literal["A", "B"] | None] = {
    "query_annual_leave": "A",
    "query_overtime_pay": "A",
    "query_termination": "A",
    "query_wage_adjustment": "A",
    "query_employment_relation": "B",
    "fallback": None,
}

OUT_OF_SCOPE_HINT = (
    "\n\n您可以試著這樣問：\n"
    "- 年資滿一年有幾天特休？\n"
    "- 假日加班要給多少？\n"
    "- 資遣費怎麼算？\n"
    "- 外送員算不算勞工？"
)
EMPTY_QUESTION_MSG = "請輸入您想查詢的勞動法規問題，例如：「特休假幾天？」"
ERROR_MSG = "系統暫時無法處理您的問題，請稍後再試。"
DISCLAIMER = "\n\n（本回答僅供資訊參考，不構成正式法律意見。）"


def to_plain_text(md: str) -> str:
    """Dialogflow's test console shows raw text, so drop Markdown markers."""
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", md, flags=re.MULTILINE)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return text.strip()


def format_sources(chunks: list) -> str:
    """One line per distinct source: laws, then judgments, then books."""
    icons = {"laws": "📜", "judgments": "⚖️", "books": "📚"}
    order = list(icons)
    seen: set[str] = set()
    lines: list[str] = []
    for c in sorted(
        chunks,
        key=lambda c: order.index(c.collection)
        if c.collection in order
        else len(order),
    ):
        if c.source in seen:
            continue
        seen.add(c.source)
        lines.append(f"{icons.get(c.collection, '📚')} {c.source}")
    return "\n".join(lines)


def extract_tag(payload: dict[str, Any]) -> str:
    """Webhook tag, or the matched intent's name when no tag was set."""
    tag = (payload.get("fulfillmentInfo") or {}).get("tag", "")
    if tag:
        return tag
    return (payload.get("intentInfo") or {}).get("displayName", "")


def extract_question(payload: dict[str, Any]) -> str:
    return (payload.get("text") or payload.get("transcript") or "").strip()


def build_response(text: str, **session_params: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "fulfillmentResponse": {"messages": [{"text": {"text": [text]}}]}
    }
    if session_params:
        body["sessionInfo"] = {"parameters": session_params}
    return body


def handle_webhook(
    payload: dict[str, Any], get_engine: Callable[[], Any]
) -> dict[str, Any]:
    """Turn a Dialogflow CX WebhookRequest into a WebhookResponse."""
    tag = extract_tag(payload)
    # An unknown tag is treated as the fallback so the user still gets help.
    forced_type = TAG_QUERY_TYPE.get(tag)

    question = extract_question(payload)
    if not question:
        return build_response(EMPTY_QUESTION_MSG)

    try:
        result = get_engine().query(question, forced_type=forced_type)
    except Exception:
        # Details go to the server log; the user only sees a generic message.
        import logging

        logging.getLogger(__name__).exception("RAG query failed")
        return build_response(ERROR_MSG, query_type="error")

    answer = to_plain_text(result.answer)
    if result.query_type == "out_of_scope":
        answer += OUT_OF_SCOPE_HINT
    elif result.query_type in ("A", "B"):
        sources = format_sources(result.chunks)
        if sources:
            answer += f"\n\n【引用來源】\n{sources}"
        answer += DISCLAIMER

    return build_response(
        answer,
        last_query_type=result.query_type,
        last_intent_tag=tag,
    )
