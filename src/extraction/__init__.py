"""Extract bounded HTML/PDF content into page-level text records."""

import subprocess
import time

import pymupdf
from bs4 import BeautifulSoup

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 100
MAX_PAGE_PIXELS = 20_000_000
OCR_TIMEOUT = 30
OCR_TOTAL_TIMEOUT = 120
# shortcut: small image-only tables on text pages may be skipped, use region OCR when available
MIN_IMAGE_AREA = 15_000


def _ocr(page, deadline, clip=None):
    # Bound the rendered image before allocating it.
    rect = page.rect if clip is None else page.rect & clip
    if (
        rect.width <= 0
        or rect.height <= 0
        or rect.width * rect.height * 4 > MAX_PAGE_PIXELS
    ):
        raise ValueError("PDF page exceeds extraction limits")
    image = page.get_pixmap(
        matrix=pymupdf.Matrix(2, 2), clip=rect, alpha=False
    ).tobytes("png")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError("OCR time limit exceeded")
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "por", "tsv"],
        input=image,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=min(OCR_TIMEOUT, remaining),
        check=True,
    )
    lines = {}
    confidence = []
    for line in result.stdout.decode().splitlines()[1:]:
        fields = line.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5":
            continue
        word = fields[11].strip()
        if not word:
            continue
        if any(c.isalnum() for c in word):
            score = float(fields[10])
            if (any(c.isdigit() for c in word) or len(word) <= 2) and score < 60:
                raise ValueError("Low OCR confidence in number")
            confidence.append(score)
        lines.setdefault(tuple(fields[1:5]), []).append(word)
    if not confidence or sum(confidence) / len(confidence) < 75:
        raise ValueError("OCR confidence too low")
    return "\n".join(" ".join(words) for words in lines.values())


def extract(content: bytes, content_type: str) -> list[dict]:
    """Return page, text and method; invalid or unreadable input raises ValueError."""
    if not isinstance(content, bytes) or not content or len(content) > MAX_BYTES:
        raise ValueError("Document is empty or exceeds extraction limits")
    kind = content_type.split(";", 1)[0].strip().lower()
    try:
        if kind == "text/markdown":
            text = content.decode().strip()
            if not text:
                raise ValueError("Firecrawl returned no text")
            return [{"page": 0, "text": text, "method": "firecrawl"}]
        if kind in ("text/html", "application/xhtml+xml"):
            soup = BeautifulSoup(content, "html.parser")
            for node in soup(["script", "style", "nav", "footer", "header"]):
                node.decompose()
            main = soup.find("main") or soup.find("article") or soup.body or soup
            text = main.get_text(" ", strip=True)
            if not text:
                raise ValueError("HTML contains no text")
            return [{"page": 0, "text": text, "method": "html"}]
        if kind in ("image/png", "image/jpeg"):
            with pymupdf.open(
                stream=content, filetype="png" if kind == "image/png" else "jpeg"
            ) as doc:
                return [
                    {
                        "page": 1,
                        "text": _ocr(doc[0], time.monotonic() + OCR_TOTAL_TIMEOUT),
                        "method": "ocr",
                    }
                ]
        if kind != "application/pdf":
            raise ValueError("Unsupported content type")
        with pymupdf.open(stream=content, filetype="pdf") as doc:
            if doc.needs_pass or not 0 < len(doc) <= MAX_PAGES:
                raise ValueError("PDF cannot be extracted")
            pages = []
            deadline = time.monotonic() + OCR_TOTAL_TIMEOUT
            for number, page in enumerate(doc, 1):
                text = page.get_text().strip()
                method = "text"
                images = [
                    pymupdf.Rect(image["bbox"]) * page.rotation_matrix
                    for image in page.get_image_info()
                ]
                if images and not text:
                    text = _ocr(page, deadline)
                    method = "ocr"
                elif regions := [
                    rect for rect in images if rect.get_area() >= MIN_IMAGE_AREA
                ]:
                    # Keep the digital text layer intact, including short codes in headers.
                    text += "\n" + "\n".join(
                        _ocr(page, deadline, rect) for rect in regions
                    )
                    method = "ocr"
                pages.append({"page": number, "text": text, "method": method})
            if not any(page["text"] for page in pages):
                raise ValueError("PDF contains no text")
            return pages
    except (
        ValueError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        UnicodeError,
    ):
        raise ValueError("Unable to extract document") from None
