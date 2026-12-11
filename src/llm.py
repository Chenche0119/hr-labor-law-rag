"""Claude call helper: turn extended thinking off in a model-independent way.

Thinking blocks use up ``max_tokens``. The Guardrail and Router allow only a
few tokens, so a model that thinks first returns no text and the answer is
read as empty ("NO" for the Guardrail). Leaving the ``thinking`` argument out
does not switch thinking off on every model, so classifiers send it
explicitly.

Models differ in how to turn it off: most accept ``{"type": "disabled"}``,
while Sonnet 5.5 rejects that and asks for ``{"type": "between_tools"}``.
Try the first and fall back on that specific error; remember the result per
model. No heavy imports, so this can be tested without the SDK.
"""
from collections.abc import Callable

_DISABLED = {"type": "disabled"}
_BETWEEN_TOOLS = {"type": "between_tools"}

# model -> the thinking value that worked to turn thinking off
_off_value: dict[str, dict] = {}


def _needs_between_tools(error: Exception) -> bool:
    return (
        getattr(error, "status_code", None) == 400
        and "between_tools" in str(error)
    )


def create_message(create: Callable, *, thinking: bool, **kwargs):
    """Call ``create(**kwargs)`` with thinking explicitly on or off."""
    if thinking:
        return create(thinking={"type": "adaptive"}, **kwargs)

    model = kwargs["model"]
    value = _off_value.get(model, _DISABLED)
    try:
        response = create(thinking=value, **kwargs)
    except Exception as error:
        if value is not _DISABLED or not _needs_between_tools(error):
            raise
        value = _BETWEEN_TOOLS
        response = create(thinking=value, **kwargs)
    _off_value[model] = value
    return response
