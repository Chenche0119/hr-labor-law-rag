"""Turn data/judgments.json entries into documents for the vector index.

One document per judgment. The embedded text is the issue, the holding
summary and the outcome (short, so several fit in a prompt); the verbatim
excerpt stays in data/judgments.json and is not indexed. Metadata values are
scalars only, as ChromaDB requires.

No heavy imports, so this module can be tested without the embedding model.
"""
import json
import re
from collections import Counter
from pathlib import Path

COLLECTION = "judgments"


def _status(j: dict) -> str:
    if j.get("is_final"):
        return "確定"
    return "非終局（發回更審或後續程序未確認）"


def judgment_to_document(j: dict) -> dict:
    """Document dict: ``content`` is embedded, everything else is metadata."""
    content = (
        f"【爭點】{j['issue']}\n"
        f"【裁判要旨】{j['holding_summary']}\n"
        f"【裁判結果】{j['outcome']}\n"
        f"【審級與狀態】{j['court']}{j['level']}，{j['date_roc']}，"
        f"{_status(j)}"
    )
    return {
        "content": content,
        "source": f"{j['case_no']}判決",
        "judgment_id": j["id"],
        "topic": j["topic"],
        "case_no": j["case_no"],
        "court": j["court"],
        "level": j["level"],
        "date": j["date"],
        "favors": j["favors"],
        "is_final": bool(j["is_final"]),
        "related_laws": "、".join(j.get("related_laws", [])),
        "url": j["url"],
    }


def load_judgments(path: Path) -> list[dict]:
    """Documents for every judgment whose review_status is 'selected'."""
    with open(path, encoding="utf-8") as f:
        items = json.load(f)
    return [
        judgment_to_document(j)
        for j in items
        if j.get("review_status") == "selected"
    ]


_ARTICLE = re.compile(r"^(?P<law>.+?)第(?P<n>\d+)條(?:之(?P<sub>\d+))?")


def law_source(ref: str) -> str | None:
    """Map a citation to the laws collection's ``source`` label.

    Judgments cite "勞動基準法第84條之1" or "勞動基準法第12條第1項第4款";
    the laws collection labels articles "勞動基準法第84-1條". Paragraph and
    subparagraph are dropped: the whole article is retrieved. None when the
    citation is not an article reference.
    """
    m = _ARTICLE.match(ref.strip())
    if not m:
        return None
    article = f"{m['n']}-{m['sub']}" if m["sub"] else m["n"]
    return f"{m['law']}第{article}條"


def cited_law_sources(related_laws: list[str]) -> list[str]:
    """Law labels cited by judgments, most-cited first, then in input order.

    ``related_laws`` holds each judgment's "、"-joined ``related_laws``
    metadata, best judgment first.
    """
    seen: dict[str, None] = {}
    count: Counter[str] = Counter()
    for joined in related_laws:
        for ref in joined.split("、"):
            source = law_source(ref)
            if source:
                seen.setdefault(source)
                count[source] += 1
    return sorted(seen, key=lambda src: -count[src])
