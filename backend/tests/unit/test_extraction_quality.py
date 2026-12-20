"""Regression tests for extraction issues found by evaluation v1."""

import pymupdf

from app.ingestion.extraction.normalize import normalize_text
from app.ingestion.extraction.pdf import _unwrap_cell, extract_pdf


def test_latin_ligatures_are_expanded_but_other_compatibility_forms_kept():
    assert normalize_text("every oﬃce has a ﬁre exit") == "every office has a fire exit"
    # NFKC would turn these into "2" and ASCII; normalization must not.
    assert normalize_text("x² ＡＢ") == "x² ＡＢ"
    # applies to tables/code too (preserve_whitespace path)
    assert normalize_text("| oﬃce |", preserve_whitespace=True) == "| office |"


def test_pdf_cell_soft_wraps_are_joined():
    assert _unwrap_cell("Medical certificate required after 3\nconsecutive days") == (
        "Medical certificate required after 3 consecutive days"
    )
    assert _unwrap_cell("infor-\nmation") == "information"
    assert _unwrap_cell("Self-\nService") == "Self- Service"  # capitalised: hyphen kept, never guessed away
    assert _unwrap_cell(None) == ""


def test_pdf_table_with_wrapped_cells_has_no_br(tmp_path):
    html = """<table><tr><th>Leave type</th><th>Notes</th></tr>
    <tr><td>Bereavement leave</td><td>For the loss of a close family member, including grandparents and
    great-grandparents of the employee or of their partner</td></tr></table>"""
    path = tmp_path / "t.pdf"
    story = pymupdf.Story(html=html, user_css="td,th{border:1px solid #000;padding:2pt} table{width:200pt}")
    w = pymupdf.DocumentWriter(str(path))
    more = True
    while more:
        dev = w.begin_page(pymupdf.paper_rect("a5"))
        more, _ = story.place(pymupdf.paper_rect("a5") + (36, 36, -36, -36))
        story.draw(dev)
        w.end_page()
    w.close()
    doc = extract_pdf(str(path), None)
    tables = [b for b in doc.blocks if b.type == "table"]
    assert tables, "table not detected"
    assert "<br>" not in tables[0].text
    assert "including grandparents" in tables[0].text
