"""Law crawler parsing tests (no network)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from download_laws import in_ranges, parse_articles  # noqa: E402


def row(no, *lines):
    body = "".join(f'<div class="line-0000">{line}</div>' for line in lines)
    return (
        f'<div class="row"><div class="col-no"> '
        f'<a href="LawSingle.aspx?pcode=X&flno={no}" name="{no}">第 {no} 條</a>'
        f'</div><div class="col-data"><div class="law-article">\n{body}</div>'
        "\n</div></div>\n"
    )


HTML = (
    '<div class="h3 char-3">第 七 節 僱傭</div>\n'
    + row("482", "稱僱傭者，謂當事人約定，一方為他方服勞務。")
    + row("483-1", "受僱人服勞務，其生命有受危害之虞者，僱用人應預防。")
    + row("498", "第四百九十三條所規定之權利，自交付後一年始發見者，不得主張。")
    + row("539", "受任人使第三人代為處理委任事務者，委任人有直接請求權。")
    + row("540", "（刪除）")
    + row("541", "第一項。", "第二項，仍屬同一條文。")
)


def test_article_text_is_not_cut_at_the_character_di():
    by_no = {a["article_no"]: a for a in parse_articles(HTML, "民法")}
    assert by_no["539"]["content"].endswith("委任人有直接請求權。")
    assert "第四百九十三條" in by_no["498"]["content"]


def test_sub_articles_keep_their_number_and_source_label():
    by_no = {a["article_no"]: a for a in parse_articles(HTML, "民法")}
    assert by_no["483-1"]["source"] == "民法第483-1條"
    assert by_no["482"]["content"].startswith("第482條 稱僱傭者")


def test_repealed_articles_are_skipped():
    nos = [a["article_no"] for a in parse_articles(HTML, "民法")]
    assert "540" not in nos
    assert nos == ["482", "483-1", "498", "539", "541"]


def test_multi_line_articles_are_joined():
    by_no = {a["article_no"]: a for a in parse_articles(HTML, "民法")}
    assert by_no["541"]["content"] == "第541條 第一項。 第二項，仍屬同一條文。"


def test_in_ranges_handles_sub_articles():
    ranges = [(482, 489), (528, 552)]
    assert in_ranges("482", ranges)
    assert in_ranges("483-1", ranges)
    assert not in_ranges("490", ranges)
    assert in_ranges("552", ranges)
