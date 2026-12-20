"""OCR providers for scanned PDFs and images.

Two real providers, selected with ``OCR_PROVIDER``:

* ``tesseract`` - Tesseract 5 with multilingual language packs (installed in
  the worker image: English, Hindi, Gujarati, Marathi, Arabic, Chinese,
  Japanese, Korean, German, French, Spanish, Russian). Fast, CPU-only.
* ``ollama_vision`` - a local vision LLM (``qwen3.5:4b`` has vision) asked to
  transcribe the image verbatim. Better on complex layouts and handwriting,
  much slower; its token usage is recorded like any other model call.

Both are synchronous and CPU/GPU heavy - they run only inside OCR-capable
worker processes, never in the API.
"""

import base64
import logging
import re
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.core.config import settings
from app.ingestion.extraction.base import Block

logger = logging.getLogger(__name__)

VISION_PROMPT = (
    "Transcribe ALL text visible in this image exactly as written. Keep the original "
    "language and script - do not translate, summarize or explain. Preserve line breaks "
    "and reading order. Render tables as Markdown tables and headings as Markdown "
    "headings. Output only the transcription."
)


class OcrEngine(Protocol):
    """Anything that turns PNG bytes into text."""

    name: str

    def image_to_text(self, png_bytes: bytes) -> str: ...


@dataclass
class TesseractOcr:
    """Tesseract via ``pytesseract``; uses every configured language that is installed."""

    name: str = "tesseract"
    languages: str = field(default_factory=lambda: settings.OCR_LANGUAGES)

    def __post_init__(self) -> None:
        import pytesseract

        installed = set(pytesseract.get_languages(config=""))
        wanted = [lang for lang in self.languages.split("+") if lang in installed]
        missing = sorted(set(self.languages.split("+")) - installed)
        if missing:
            logger.warning("Tesseract language packs missing", extra={"missing": ",".join(missing)})
        self.languages = "+".join(wanted or ["eng"])

    def image_to_text(self, png_bytes: bytes) -> str:
        import io

        import pytesseract
        from PIL import Image

        with Image.open(io.BytesIO(png_bytes)) as img:
            # psm 3 = fully automatic page segmentation (handles columns/blocks).
            return pytesseract.image_to_string(img, lang=self.languages, config="--psm 3", timeout=120)


@dataclass
class OllamaVisionOcr:
    """Transcription with a local vision-language model through Ollama."""

    name: str = "ollama_vision"
    model: str = field(default_factory=lambda: settings.OCR_VISION_MODEL)
    usage: list[dict] = field(default_factory=list)  # one entry per page, read by the pipeline

    def image_to_text(self, png_bytes: bytes) -> str:
        r = httpx.post(
            f"{settings.OLLAMA_BASE_URL}/api/generate",
            json={
                "model": self.model,
                "prompt": VISION_PROMPT,
                "images": [base64.b64encode(png_bytes).decode()],
                "stream": False,
                "think": False,
                "keep_alive": settings.OLLAMA_KEEP_ALIVE,
                "options": {"temperature": 0},
            },
            timeout=httpx.Timeout(300.0, connect=5.0),
        )
        r.raise_for_status()
        data = r.json()
        self.usage.append(
            {"input_tokens": data.get("prompt_eval_count", 0), "output_tokens": data.get("eval_count", 0)}
        )
        return data.get("response", "")


def build_ocr_engine() -> OcrEngine | None:
    """Return the configured OCR engine, or ``None`` when OCR is disabled/unavailable.

    An unavailable engine is logged (not raised): text-layer documents must
    still process; scanned pages then produce an explicit warning on the document.
    """
    try:
        if settings.OCR_PROVIDER == "tesseract":
            return TesseractOcr()
        if settings.OCR_PROVIDER == "ollama_vision":
            return OllamaVisionOcr()
    except Exception as exc:
        logger.warning(
            "OCR engine unavailable", extra={"provider": settings.OCR_PROVIDER, "error": type(exc).__name__}
        )
    return None


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def ocr_text_to_blocks(text: str, page: int | None) -> list[Block]:
    """Split OCR output into blocks: blank-line separated paragraphs, Markdown
    headings/tables (vision OCR emits them) recognised, source marked ``ocr``."""
    blocks: list[Block] = []
    for para in re.split(r"\n\s*\n", text.strip()):
        para = para.strip()
        if not para:
            continue
        lines = para.split("\n")
        heading = _MD_HEADING.match(lines[0])
        if heading and len(lines) == 1:
            blocks.append(Block("heading", heading.group(2), page, level=len(heading.group(1)), source="ocr"))
        elif all(line.strip().startswith("|") for line in lines):
            rows = [
                [c.strip() for c in line.strip().strip("|").split("|")]
                for line in lines
                if not re.fullmatch(r"\|?\s*:?-{3,}.*", line.strip())
            ]
            blocks.append(Block("table", para, page, rows=rows, source="ocr"))
        else:
            blocks.append(Block("paragraph", para, page, source="ocr"))
    return blocks
