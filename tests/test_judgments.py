"""Judgment loader tests (no embedding model needed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.judgments import (  # noqa: E402
    cited_law_sources,
    judgment_to_document,
    law_source,
    load_judgments,
)

DATA = Path(__file__).parent.parent / "data" / "judgments.json"


def sample(**over):
    j = {
        "id": "x-001",
        "topic": "contractor",
        "case_no": "最高法院110年度台上字第90號",
        "court": "最高法院",
        "level": "第三審",
        "date": "2021-04-22",
        "date_roc": "110年04月22日",
        "issue": "司機與公司是勞動契約還是承攬契約。",
        "holding_summary": "只要有部分從屬性，即足成立勞動契約。",
        "outcome": "廢棄原判決發回。",
        "is_final": False,
        "favors": "worker",
        "related_laws": ["勞動基準法第2條", "民法第490條"],
        "url": "https://example.test/j",
        "review_status": "selected",
    }
    j.update(over)
    return j


def test_document_content_and_metadata():
    doc = judgment_to_document(sample())
    assert "【爭點】司機與公司" in doc["content"]
    assert "【裁判要旨】只要有部分從屬性" in doc["content"]
    assert "非終局" in doc["content"]
    assert doc["source"] == "最高法院110年度台上字第90號判決"
    assert doc["related_laws"] == "勞動基準法第2條、民法第490條"
    assert doc["is_final"] is False


def test_final_judgment_is_marked():
    doc = judgment_to_document(sample(is_final=True))
    assert "，確定" in doc["content"]


def test_metadata_values_are_scalars():
    for doc in load_judgments(DATA):
        for key, value in doc.items():
            assert isinstance(value, (str, int, float, bool)), key


def test_loads_all_selected_judgments():
    docs = load_judgments(DATA)
    assert len(docs) == 99
    assert len({d["judgment_id"] for d in docs}) == 99
    assert len({d["case_no"] for d in docs}) == 99
    topics = {d["topic"] for d in docs}
    assert topics == {
        "contractor",
        "incompetence",
        "noncompete",
        "overtime",
        "disciplinary",
        "layoff",
        "wage",
        "injury",
        "transfer",
        "pension",
        "gender",
    }
    for topic in topics:
        assert sum(d["topic"] == topic for d in docs) == 9


def test_unselected_judgments_are_skipped(tmp_path):
    import json

    path = tmp_path / "j.json"
    path.write_text(
        json.dumps(
            [sample(), sample(id="x-002", review_status="rejected")],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert [d["judgment_id"] for d in load_judgments(path)] == ["x-001"]


def test_law_source_maps_citations_to_collection_labels():
    assert law_source("勞動基準法第2條") == "勞動基準法第2條"
    assert law_source("勞動基準法第2條第3款") == "勞動基準法第2條"
    assert law_source("勞動基準法第12條第1項第4款") == "勞動基準法第12條"
    assert law_source("勞動基準法第84條之1") == "勞動基準法第84-1條"
    assert law_source("勞工退休金條例第14條") == "勞工退休金條例第14條"
    assert law_source("勞動基準法施行細則第7條之3") == (
        "勞動基準法施行細則第7-3條"
    )
    assert law_source("最高法院判例") is None


def test_cited_law_sources_most_cited_first_then_input_order():
    related = [
        "勞動基準法第2條、民法第490條",
        "勞動基準法第59條、勞動基準法第2條第3款",
        "勞動基準法第11條、勞動基準法第59條",
    ]
    assert cited_law_sources(related) == [
        "勞動基準法第2條",
        "勞動基準法第59條",
        "民法第490條",
        "勞動基準法第11條",
    ]
    assert cited_law_sources([""]) == []


def test_every_citation_in_data_parses():
    import json

    for j in json.load(open(DATA, encoding="utf-8")):
        for ref in j["related_laws"]:
            assert law_source(ref), ref
