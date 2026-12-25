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
# About 6% of an A4 page; larger images may be tables.
MAX_LOGO_AREA = 30_000


class UnreadableError(ValueError):
    """The image was processed but yields no reliable text."""


class NothingToReadError(UnreadableError):
    """No words were detected, or only the noise expected from a logo."""


def _is_logo_noise(words, rect):
    # Up to three fragments this short cannot hold a role, city, date or salary.
    return (
        rect.get_area() <= MAX_LOGO_AREA
        and len(words) <= 3
        and all(len(w) <= 3 and not any(c.isdigit() for c in w) for w in words)
    )


def _ocr(page, deadline, clip=None):
    # Bound the rendered image before allocating it.
    rect = page.rect if clip is None else page.rect & clip
    if (
        rect.width <= 0
        or rect.height <= 0
        or rect.width * rect.height * 4 > MAX_PAGE_PIXELS
    ):
        raise UnreadableError("PDF page exceeds extraction limits")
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
    words = []
    confidence = []
    low_number = False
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
                low_number = True
            words.append(word)
            confidence.append(score)
        lines.setdefault(tuple(fields[1:5]), []).append(word)
    if not words:
        raise NothingToReadError("No text in image")
    if low_number or sum(confidence) / len(confidence) < 75:
        if _is_logo_noise(words, rect):
            raise NothingToReadError("No text in image")
        raise UnreadableError("OCR confidence too low")
    return "\n".join(" ".join(line) for line in lines.values())


def _image_regions(page):
    """Return (visible rectangle, digest or None) for each relevant image."""
    images = page.get_image_info()
    # Hashing decodes the whole image, so keep it within the rendering limit.
    if all(i["width"] * i["height"] <= MAX_PAGE_PIXELS for i in images):
        images = page.get_image_info(hashes=True)
    regions = []
    for image in images:
        rect = pymupdf.Rect(image["bbox"]) * page.rotation_matrix & page.rect
        if rect.get_area() >= MIN_IMAGE_AREA:
            regions.append((rect, image.get("digest")))
    return regions


def _read_page(page, deadline, seen):
    """Return text and method; `seen` keeps the OCR of images repeated across pages."""
    text = page.get_text().strip()
    if not text:
        if not page.get_image_info():
            return "", "text"
        try:
            return _ocr(page, deadline), "ocr"
        except UnreadableError:
            # Without a text layer, a blank scan looks the same as a missed page.
            return "", "ocr_unreadable"
    # Keep the digital text layer intact, including short codes in headers.
    parts = [text]
    partial = False
    for rect, digest in _image_regions(page):
        key = (digest, page.rotation, tuple(round(value) for value in rect))
        if digest and key in seen:
            found = seen[key]
        else:
            try:
                found = _ocr(page, deadline, rect)
            except NothingToReadError:
                found = ""
            except UnreadableError:
                found = None
            # Digital text over the image belongs to this page only, never reuse it.
            clip = rect * page.derotation_matrix
            overlaid = found and page.get_text(clip=clip).strip()
            seen[key] = "" if overlaid else found
        if found:
            parts.append(found)
        partial = partial or found is None
    if partial:
        return "\n".join(parts), "ocr_partial"
    return "\n".join(parts), "ocr" if len(parts) > 1 else "text"


def extract(content: bytes, content_type: str) -> list[dict]:
    """Return page, text and method; invalid or unreadable input raises ValueError.

    In PDFs, `ocr_partial` marks a page with an image whose words were not reliably
    read and `ocr_unreadable` an image-only page without reliable text. Images without
    words, such as a coat of arms, do not change the method of a text page. OCR failures and time
    limits still reject the document, because its reading was not completed.
    """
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
            seen = {}
            for number, page in enumerate(doc, 1):
                text, method = _read_page(page, deadline, seen)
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
