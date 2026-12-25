"""Pure scoring helpers for the experiments (no model or API imports)."""
import re

_ALIASES = {
    "勞動基準法": "勞動基準法",
    "勞基法": "勞動基準法",
    "勞工退休金條例": "勞工退休金條例",
    "勞退條例": "勞工退休金條例",
    "性別平等工作法": "性別平等工作法",
    "性別工作平等法": "性別平等工作法",
    "性平法": "性別平等工作法",
    "勞工保險條例": "勞工保險條例",
    "勞保條例": "勞工保險條例",
    "民法": "民法",
}
_NUM = r"[0-9零一二三四五六七八九十百]+"
_CITE = re.compile(
    rf"({'|'.join(sorted(_ALIASES, key=len, reverse=True))})[》」]?\s*"
    rf"第\s*({_NUM})(?:\s*-\s*(\d+))?\s*條(?:\s*之\s*({_NUM}))?"
)
_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")}

# Only 民法 is partly indexed, so a missing article there proves nothing.
_PARTIAL_LAWS = ("民法",)


def _to_int(text: str) -> int:
    if text.isdigit():
        return int(text)
    total = digit = 0
    for c in text:
        if c in _DIGITS:
            digit = _DIGITS[c]
        else:
            total += (digit or 1) * (10 if c == "十" else 100)
            digit = 0
    return total + digit


def cited_articles(answer: str) -> set[str]:
    """Law articles named in an answer, as the laws collection labels them.

    Only citations that name the law are counted; a bare "第30條" is not.
    """
    found = set()
    for law, number, dash, zhi in _CITE.findall(answer):
        sub = dash or zhi
        article = str(_to_int(number)) + (f"-{_to_int(sub)}" if sub else "")
        found.add(f"{_ALIASES[law]}第{article}條")
    return found


def unknown_articles(answer: str, known: set[str]) -> set[str]:
    """Cited articles that do not exist in the indexed laws."""
    return {
        c
        for c in cited_articles(answer) - known
        if not c.startswith(_PARTIAL_LAWS)
    }


_REFUSALS = ("無明確的法條規定", "無明確規定", "沒有明確規定", "未明確規定",
             "並無明文", "沒有明文", "未有明文")


def looks_like_refusal(answer: str) -> bool:
    """Rough flag only; raters decide the real refusal column."""
    return any(p in answer[:200] for p in _REFUSALS)


def hit_at_k(sources: list[str], required: list[str], k: int) -> bool:
    return any(s in required for s in sources[:k])


def scan_thresholds(
    answerable: list[float], no_law: list[float], thresholds: list[float]
) -> list[dict]:
    """False refusals and false answers for each top-1 distance cap."""
    return [
        {
            "threshold": t,
            "false_refusal": sum(d > t for d in answerable),
            "false_answer": sum(d <= t for d in no_law),
        }
        for t in thresholds
    ]
