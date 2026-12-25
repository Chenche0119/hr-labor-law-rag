import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "eval"))

from metrics import (  # noqa: E402
    cited_articles,
    hit_at_k,
    scan_thresholds,
    unknown_articles,
)


def test_cited_articles_normalises_names_and_numbers():
    text = "依勞基法第9條之1、《勞動基準法》第 84-1 條與性平法第十六條。"
    assert cited_articles(text) == {
        "勞動基準法第9-1條",
        "勞動基準法第84-1條",
        "性別平等工作法第16條",
    }


def test_enforcement_rules_and_bare_numbers_are_not_counted():
    assert cited_articles("勞動基準法施行細則第7條；第30條") == set()


def test_unknown_articles_ignores_partly_indexed_civil_code():
    answer = "勞基法第999條、民法第184條"
    assert unknown_articles(answer, set()) == {"勞動基準法第999條"}


def test_hit_and_threshold_scan():
    assert hit_at_k(["x", "y"], ["y"], 2)
    assert not hit_at_k(["x", "y"], ["y"], 1)
    assert scan_thresholds([0.3, 0.6], [0.4], [0.5]) == [
        {"threshold": 0.5, "false_refusal": 1, "false_answer": 1}
    ]


def test_question_bank_matches_the_plan():
    path = ROOT / "eval" / "questions.csv"
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    types = [r["type"] for r in rows]
    assert [types.count(t) for t in ("A", "B", "no_law", "out")] == [
        10, 10, 5, 10
    ]
    assert len({r["id"] for r in rows}) == 35
    path = ROOT / "data" / "judgments.json"
    judgments = json.loads(path.read_text("utf-8"))
    cases = {j["case_no"] for j in judgments}
    assert all(r["judgment_case"] in cases for r in rows if r["type"] == "B")
