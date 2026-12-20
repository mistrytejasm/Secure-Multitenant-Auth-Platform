"""A chunk that merges several small sections must name every one of them.

Regression for evaluation finding F3: the structure chunker merges tiny
neighbouring sections, but labelled the chunk with the first section only, so
the "VPN Error Codes" text was cited as "Incident Reporting".
"""

from app.ingestion.chunking import ChunkingConfig, chunk_document, merged_section_path
from app.ingestion.extraction.text import extract_markdown

DOC = """# IT Security Standard

## Incident Reporting

Report incidents within 1 hour by calling extension 4410.

## VPN Error Codes

VPN error SEC-4017 means the device certificate has expired.
"""


def test_single_section_is_unchanged():
    assert merged_section_path([["A", "B"], ["A", "B"]]) == ["A", "B"]
    assert merged_section_path([]) == []


def test_ancestor_path_is_dropped():
    # document title heading above its first section adds nothing
    assert merged_section_path([["Guide"], ["Guide", "Laptop setup"]]) == ["Guide", "Laptop setup"]


def test_siblings_are_listed_under_common_parent():
    paths = [["Guide"], ["Guide", "Your first day"], ["Guide", "Laptop setup"]]
    assert merged_section_path(paths) == ["Guide", "Your first day; Laptop setup"]


def test_different_depths_keep_relative_path():
    assert merged_section_path([["A", "B", "C"], ["A", "D"]]) == ["A", "B > C; D"]


def test_many_sections_are_capped():
    paths = [["Doc", f"S{i}"] for i in range(6)]
    assert merged_section_path(paths) == ["Doc", "S0; S1; S2; S3; +2 more"]


def test_merged_chunk_names_every_section():
    doc = extract_markdown(DOC.encode())
    chunks = chunk_document(doc, ChunkingConfig(strategy="structure", max_tokens=400, overlap_tokens=60))
    vpn = next(c for c in chunks if "SEC-4017" in c.content)
    label = " > ".join(vpn.section_path)
    assert "VPN Error Codes" in label
    if "4410" in vpn.content:  # merged with the previous small section: both must be named
        assert "Incident Reporting" in label
