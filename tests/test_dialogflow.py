"""Dialogflow CX webhook tests (fake engine, no model or API key needed)."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest  # noqa: E402

from src.dialogflow import (  # noqa: E402
    TAG_QUERY_TYPE,
    handle_webhook,
    to_plain_text,
)


def chunk(source, collection="laws"):
    return SimpleNamespace(
        source=source, collection=collection, content="x", distance=0.3
    )


class FakeEngine:
    def __init__(self, answer="**結論**：7 天", query_type="A", chunks=()):
        self.result = SimpleNamespace(
            answer=answer, query_type=query_type, chunks=list(chunks)
        )
        self.calls = []

    def query(self, question, *, forced_type=None):
        self.calls.append((question, forced_type))
        return self.result


def request(tag, text):
    return {"fulfillmentInfo": {"tag": tag}, "text": text}


def reply(resp):
    return resp["fulfillmentResponse"]["messages"][0]["text"]["text"][0]


@pytest.mark.parametrize(
    "tag,expected",
    [
        ("query_annual_leave", "A"),
        ("query_overtime_pay", "A"),
        ("query_termination", "A"),
        ("query_wage_adjustment", "A"),
        ("query_employment_relation", "B"),
        ("fallback", None),
    ],
)
def test_tag_selects_pipeline(tag, expected):
    engine = FakeEngine()
    handle_webhook(request(tag, "問題"), lambda: engine)
    assert engine.calls == [("問題", expected)]
    assert TAG_QUERY_TYPE[tag] == expected


def test_unknown_tag_runs_full_pipeline():
    engine = FakeEngine()
    handle_webhook(request("???", "問題"), lambda: engine)
    assert engine.calls == [("問題", None)]


def test_intent_name_used_when_no_tag():
    engine = FakeEngine()
    payload = {
        "intentInfo": {"displayName": "query_overtime_pay"},
        "text": "假日加班要給多少？",
    }
    handle_webhook(payload, lambda: engine)
    assert engine.calls == [("假日加班要給多少？", "A")]


def test_answer_has_plain_text_sources_and_disclaimer():
    engine = FakeEngine(
        chunks=[
            chunk("勞動基準法第38條"),
            chunk("勞動基準法第38條"),
            chunk("《勞動法》第3章", "books"),
        ]
    )
    resp = handle_webhook(request("query_annual_leave", "特休"), lambda: engine)
    text = reply(resp)
    assert "**" not in text
    assert text.count("勞動基準法第38條") == 1
    assert "📜 勞動基準法第38條" in text
    assert "📚 《勞動法》第3章" in text
    assert "不構成正式法律意見" in text
    params = resp["sessionInfo"]["parameters"]
    assert params["last_query_type"] == "A"
    assert params["last_intent_tag"] == "query_annual_leave"


def test_sources_order_laws_judgments_books():
    engine = FakeEngine(
        query_type="B",
        chunks=[
            chunk("《勞動法》第3章", "books"),
            chunk("最高法院113年度台上字第2152號判決", "judgments"),
            chunk("勞動基準法第2條"),
        ],
    )
    resp = handle_webhook(
        request("query_employment_relation", "外送員"), lambda: engine
    )
    lines = [
        ln for ln in reply(resp).splitlines() if ln[:1] in {"📜", "⚖", "📚"}
    ]
    assert [ln[:1] for ln in lines] == ["📜", "⚖", "📚"]
    assert "最高法院113年度台上字第2152號判決" in lines[1]


def test_out_of_scope_gets_guidance_but_no_sources():
    engine = FakeEngine(answer="超出服務範疇。", query_type="out_of_scope")
    text = reply(handle_webhook(request("fallback", "天氣"), lambda: engine))
    assert "您可以試著這樣問" in text
    assert "【引用來源】" not in text


def test_no_law_has_no_sources():
    engine = FakeEngine(
        answer="無明確規定", query_type="no_law", chunks=[chunk("勞基法第1條")]
    )
    resp = handle_webhook(request("query_termination", "x"), lambda: engine)
    text = reply(resp)
    assert "【引用來源】" not in text


def test_empty_question_skips_engine():
    engine = FakeEngine()
    resp = handle_webhook(request("fallback", "  "), lambda: engine)
    assert engine.calls == []
    assert "請輸入" in reply(resp)


def test_engine_error_is_hidden_from_user():
    def boom():
        raise RuntimeError("secret-api-key-leak")

    text = reply(handle_webhook(request("fallback", "x"), boom))
    assert "secret" not in text
    assert "暫時無法" in text


def test_to_plain_text():
    assert to_plain_text("## 結論\n**重點** `x`") == "結論\n重點 x"


def test_flask_route_checks_secret(monkeypatch):
    pytest.importorskip("flask")
    pytest.importorskip("dotenv")
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret")
    import server

    engine = FakeEngine()
    monkeypatch.setattr(server, "get_engine", lambda: engine)
    client = server.app.test_client()
    body = request("query_annual_leave", "特休")

    assert client.post("/dialogflow/webhook", json=body).status_code == 401
    bad = client.post(
        "/dialogflow/webhook", json=body, headers={"X-Webhook-Secret": "no"}
    )
    assert bad.status_code == 401
    ok = client.post(
        "/dialogflow/webhook", json=body, headers={"X-Webhook-Secret": "s3cret"}
    )
    assert ok.status_code == 200
    assert engine.calls == [("特休", "A")]
