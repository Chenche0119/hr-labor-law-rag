"""Thinking on/off helper tests (no SDK or network needed)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src import llm  # noqa: E402


class FakeBadRequest(Exception):
    status_code = 400


BETWEEN_TOOLS_MSG = (
    'To turn thinking off on this model, send "thinking": '
    '{"type": "between_tools"} instead of {"type": "disabled"}.'
)


class FakeCreate:
    """Records calls; rejects the thinking values listed in ``reject``."""

    def __init__(self, reject=(), message=BETWEEN_TOOLS_MSG):
        self.reject = reject
        self.message = message
        self.thinking_sent = []

    def __call__(self, **kwargs):
        self.thinking_sent.append(kwargs["thinking"]["type"])
        if kwargs["thinking"]["type"] in self.reject:
            raise FakeBadRequest(self.message)
        return "ok"


@pytest.fixture(autouse=True)
def fresh_cache():
    llm._off_value.clear()


def test_thinking_on_uses_adaptive():
    create = FakeCreate()
    assert llm.create_message(create, thinking=True, model="m") == "ok"
    assert create.thinking_sent == ["adaptive"]


def test_thinking_off_is_sent_explicitly():
    create = FakeCreate()
    llm.create_message(create, thinking=False, model="m")
    assert create.thinking_sent == ["disabled"]


def test_falls_back_to_between_tools_and_remembers_per_model():
    create = FakeCreate(reject=("disabled",))
    llm.create_message(create, thinking=False, model="sonnet")
    assert create.thinking_sent == ["disabled", "between_tools"]

    llm.create_message(create, thinking=False, model="sonnet")
    assert create.thinking_sent[2:] == ["between_tools"]

    llm.create_message(create, thinking=False, model="other")
    assert create.thinking_sent[3:] == ["disabled", "between_tools"]


def test_other_bad_requests_are_not_swallowed():
    create = FakeCreate(reject=("disabled",), message="max_tokens too large")
    with pytest.raises(FakeBadRequest):
        llm.create_message(create, thinking=False, model="m")
    assert create.thinking_sent == ["disabled"]


def test_error_from_between_tools_itself_is_raised():
    create = FakeCreate(reject=("disabled", "between_tools"))
    with pytest.raises(FakeBadRequest):
        llm.create_message(create, thinking=False, model="m")
