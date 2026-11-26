"""Clean-up of Nemotron 3.5 Parse output (offline, no API calls)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from secrag import nemoparse  # noqa: E402

TABLE = r"""<x_0.0283><y_0.1703>\begin{tabular}{cccc}
\thead{Years ended December 31,} & \thead{2022} & \thead{2021} & \thead{2020}\\
Sales of products & \$55,893 & \$51,386 & \$47,142\\
**Total revenues** & **66,608** & 62,286 & 58,158\\
\mbox{} & **3,502** & 3,017 & (5,685)\\
\end{tabular}<x_0.9707><y_0.6055><class_Table>"""


def test_table_becomes_one_row_per_line():
    out = nemoparse.clean(TABLE)
    lines = out.splitlines()
    assert lines[0] == "| Years ended December 31, | 2022 | 2021 | 2020 |"
    assert lines[1] == "| Sales of products | $55,893 | $51,386 | $47,142 |"
    assert lines[2] == "| **Total revenues** | **66,608** | 62,286 | 58,158 |"
    assert lines[3] == "|  | **3,502** | 3,017 | (5,685) |"


def test_layout_tags_are_removed():
    s = "<x_0.0293><y_0.0297>Table of Contents<x_0.1436><y_0.0406><class_Page-header>\n\nBody text."
    assert nemoparse.clean(s) == "Table of Contents\n\nBody text."


def test_charts_are_dropped():
    s = ("Sales by U.S. companies were $48.6 billion.<class_Text>\n\n"
         "<x_0.14><y_0.45><chart type=\"compound_panel\">\n| Europe | $48.6 |\n</chart><x_0.8><y_0.6><class_Chart>\n\n"
         "Note: values may have been rounded<class_Caption>")
    out = nemoparse.clean(s)
    assert "Europe" not in out and "$48.6 billion" in out and "values may have been rounded" in out


def test_spans_escapes_and_breaks():
    s = (r"\begin{tabular}{cc}"
         r"\thead{\mbox{}} & \multicolumn{3}{c}{\thead{Fiscal year ended}}\\"
         r"\thead{(In thousands)} & \thead{January 28,\linebreak{}2023}\\"
         r"R\&D & 5.1\%\\ \end{tabular}")
    lines = nemoparse.clean(s).splitlines()
    assert lines[0] == "|  | Fiscal year ended |"
    assert lines[1] == "| (In thousands) | January 28, 2023 |"
    assert lines[2] == "| R&D | 5.1% |"


OLD_SHEET = ("Cash 742.6 601.6\nTotal current assets 4,534.7 5,210.1\nTotal liabilities 11,755.0 11,490.3\n"
             "Retained earnings 246.5 323.7\nTotal liabilities and shareholders' equity 16,442.1 17,165.0\n")


def test_page_check_passes_a_full_copy():
    new = ("| Cash | 742.6 | 601.6 |\n| Total current assets | 4,534.7 | 5,210.1 |\n"
           "| Total liabilities | 11,755.0 | 11,490.3 |\n| Retained earnings | 246.5 | 323.7 |\n"
           "| Total liabilities and shareholders' equity | 16,442.1 | 17,165.0 |")
    ok, why = nemoparse.page_check(OLD_SHEET, new)
    assert ok, why


def test_page_check_fails_a_silent_drop():
    # Amcor 2020 balance sheet: the equity block vanished, the page still "finished"
    new = "| Cash | 742.6 | 601.6 |\n| Total current assets | 4,534.7 | 5,210.1 |\n| Total liabilities | 11,755.0 | 11,490.3 |"
    ok, why = nemoparse.page_check(OLD_SHEET, new)
    assert not ok and "numbers" in why


def test_page_check_fails_gibberish_text_page():
    old = "Dear Susan: On behalf of the Company we are pleased to offer you the position. " * 30
    new = "the number of users are not able to use the number of users. " * 5
    ok, why = nemoparse.page_check(old, new)
    assert not ok and "shorter" in why


def test_page_check_ignores_tiny_pages():
    assert nemoparse.page_check("53", "")[0] is False          # empty output always fails
    assert nemoparse.page_check("Signatures", "SIGNATURES")[0]


def test_quote_check_reads_cleaned_rows():
    from secrag import writer
    page = nemoparse.clean(TABLE)
    assert writer.quote_on_page("Total revenues | 66,608", page)
    assert writer.quote_on_page("Sales of products $55,893", page)
