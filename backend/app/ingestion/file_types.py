"""Allowed file types and content (magic-byte) validation.

Uploads are untrusted. A file is accepted only when **three** things agree:

1. the filename extension is in :data:`FILE_TYPES`,
2. the declared ``Content-Type`` is allowed for that extension,
3. the first bytes of the *actually uploaded object* match the format's
   signature (checked after upload, before any parser touches the file).

So ``malware.exe`` renamed to ``report.pdf`` fails at step 3, and an HTML
file declared as ``application/pdf`` fails at step 2.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FileType:
    key: str
    extensions: tuple[str, ...]
    mime_types: tuple[str, ...]
    signatures: tuple[bytes, ...]  # empty = text format, validated by sniff_text
    needs_ocr: bool = False


FILE_TYPES: dict[str, FileType] = {
    ft.key: ft
    for ft in (
        FileType("pdf", (".pdf",), ("application/pdf",), (b"%PDF-",)),
        FileType(
            "docx",
            (".docx",),
            ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",),
            (b"PK\x03\x04",),
        ),
        FileType("txt", (".txt", ".text"), ("text/plain",), ()),
        FileType("md", (".md", ".markdown"), ("text/markdown", "text/x-markdown", "text/plain"), ()),
        FileType("html", (".html", ".htm"), ("text/html",), ()),
        FileType("png", (".png",), ("image/png",), (b"\x89PNG\r\n\x1a\n",), needs_ocr=True),
        FileType("jpg", (".jpg", ".jpeg"), ("image/jpeg",), (b"\xff\xd8\xff",), needs_ocr=True),
        FileType("tiff", (".tif", ".tiff"), ("image/tiff",), (b"II*\x00", b"MM\x00*"), needs_ocr=True),
        FileType("webp", (".webp",), ("image/webp",), (b"RIFF",), needs_ocr=True),
    )
}

SNIFF_BYTES = 8192


def file_type_for(filename: str) -> FileType | None:
    """Look up the file type from the filename extension (case-insensitive)."""
    lower = filename.lower()
    for ft in FILE_TYPES.values():
        if lower.endswith(ft.extensions):
            return ft
    return None


def declared_type_ok(ft: FileType, content_type: str) -> bool:
    """Is the browser-declared MIME type allowed for this extension? (parameters ignored)"""
    return content_type.split(";")[0].strip().lower() in ft.mime_types


def _looks_like_text(head: bytes) -> bool:
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 BOM (contains NULs legitimately)
        return True
    if b"\x00" in head:
        return False
    # Reject known binary signatures masquerading as text.
    return not head.startswith((b"%PDF", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"MZ", b"\x7fELF"))


def content_matches(ft: FileType, head: bytes) -> bool:
    """Check the first bytes of the stored object against the format.

    Args:
        ft: expected type.
        head: first ``SNIFF_BYTES`` bytes of the uploaded object.
    """
    if ft.signatures:
        if ft.key == "webp":
            return head.startswith(b"RIFF") and head[8:12] == b"WEBP"
        return head.startswith(ft.signatures)
    if not _looks_like_text(head):
        return False
    if ft.key == "html":
        lowered = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        return lowered.startswith(
            (b"<!doctype", b"<html", b"<head", b"<body", b"<meta", b"<!--", b"<div", b"<p", b"<h")
        )
    return True
