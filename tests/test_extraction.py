import shutil
import subprocess

import pytest

from extraction import extract
from tests.fixtures.sample import sample_pdf


def test_html_and_invalid():
    assert extract(b"<main>Hello<script>hidden</script></main>", "text/html")[0] == {
        "page": 0,
        "text": "Hello",
        "method": "html",
    }
    with pytest.raises(ValueError, match="Unable to extract"):
        extract(b"broken", "application/pdf")


def test_mixed_pdf_calls_ocr_only_for_image(monkeypatch):
    calls = []

    def fake_ocr(page, deadline, clip):
        calls.append(page.number + 1)
        return "A1 Cirurgião-dentista Odontopediatria Porto Alegre/RS presencial 20h"

    monkeypatch.setattr("extraction._ocr", fake_ocr)
    pages = extract(sample_pdf(), "application/pdf")
    assert calls == [4]
    assert pages[0]["method"] == pages[8]["method"] == "text"
    assert "42/2026" in pages[0]["text"] and "15/01/2027" in pages[8]["text"]
    assert (
        pages[3]["method"] == "ocr"
        and "20h" in pages[3]["text"]
        and "Odontopediatria" in pages[3]["text"]
    )
    assert pages[1]["text"] == ""


def test_ocr_failure_is_sanitized(monkeypatch):
    def fail(page, deadline, clip):
        raise OSError("secret path")

    monkeypatch.setattr("extraction._ocr", fail)
    with pytest.raises(ValueError, match="^Unable to extract document$"):
        extract(sample_pdf(), "application/pdf")


def test_real_ocr_when_available():
    if not shutil.which("tesseract"):
        pytest.skip("tesseract unavailable")
    languages = subprocess.run(
        ["tesseract", "--list-langs"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    if "por" not in languages:
        pytest.skip("Portuguese language data unavailable")
    pages = extract(sample_pdf(), "application/pdf")
    assert pages[3]["method"] == "ocr"
    assert (
        "A1" in pages[3]["text"]
        and "20h" in pages[3]["text"]
        and "Odontopediatria" in pages[3]["text"]
    )


def test_image_formats_and_empty_pdf(monkeypatch):
    import pymupdf

    with pymupdf.open() as doc:
        page = doc.new_page(width=100, height=80)
        page.insert_text((10, 30), "Teste")
        pix = page.get_pixmap()
        png = pix.tobytes("png")
        jpeg = pix.tobytes("jpeg")
        blank = pymupdf.open()
        blank.new_page()
        blank_bytes = blank.tobytes()
        blank.close()
    monkeypatch.setattr("extraction._ocr", lambda page, deadline: "Teste")
    for content, kind in ((png, "image/png"), (jpeg, "image/jpeg")):
        assert extract(content, kind) == [{"page": 1, "text": "Teste", "method": "ocr"}]
    with pytest.raises(ValueError, match="Unable to extract"):
        extract(blank_bytes, "application/pdf")


def test_text_pdf_and_small_logo_skip_ocr(monkeypatch):
    import pymupdf

    with pymupdf.open() as image_doc:
        image_doc.new_page(width=20, height=20)
        image = image_doc[0].get_pixmap().tobytes("png")
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 50), "Conteúdo textual")
        page.insert_image(pymupdf.Rect(50, 80, 70, 100), stream=image)
        content = doc.tobytes()

    def unexpected(page, deadline):
        pytest.fail("small logo must not invoke OCR")

    monkeypatch.setattr("extraction._ocr", unexpected)
    assert extract(content, "application/pdf")[0]["method"] == "text"


def test_ocr_total_budget(monkeypatch):
    import pymupdf

    import extraction

    with pymupdf.open() as doc:
        page = doc.new_page(width=20, height=20)
        with pytest.raises(ValueError, match="time limit"):
            extraction._ocr(page, 0)


def test_image_only_pdf_runs_ocr(monkeypatch):
    import pymupdf

    with pymupdf.open() as doc:
        doc.new_page(width=40, height=40)
        img = doc[0].get_pixmap().tobytes("png")
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_image(pymupdf.Rect(10, 10, 50, 50), stream=img)
        pdf = doc.tobytes()
    monkeypatch.setattr("extraction._ocr", lambda page, deadline: "Imagem lida")
    assert extract(pdf, "application/pdf")[0]["text"] == "Imagem lida"


def test_low_confidence_ocr_requires_review(monkeypatch):
    response = subprocess.CompletedProcess(
        [], 0, stdout=b"header\n5\t1\t1\t1\t1\t1\t5\t5\t5\t5\t42.4\tA1"
    )
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: response)
    with pytest.raises(ValueError, match="Unable to extract document"):
        extract(sample_pdf(), "application/pdf")
