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


def _tsv(words, confidence):
    rows = [
        f"5\t1\t1\t1\t1\t{number}\t5\t5\t5\t5\t{confidence}\t{word}"
        for number, word in enumerate(words.split(), 1)
    ]
    return subprocess.CompletedProcess(
        [], 0, stdout="\n".join(["header", *rows]).encode()
    )


def _picture(shade=200):
    import pymupdf

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), False)
    pix.clear_with(shade)
    return pix.tobytes("png")


def _pdf(*pages, rotation=0):
    """Build a PDF from (text, image, text position) tuples."""
    import pymupdf

    with pymupdf.open() as doc:
        for text, image, position in pages:
            page = doc.new_page()
            if image:
                page.insert_image(
                    pymupdf.Rect(50, 100, 350, 300), stream=image, keep_proportion=False
                )
            if text:
                page.insert_text(position, text)
            page.set_rotation(rotation)
        return doc.tobytes()


HEADER = (50, 50)
OVER_IMAGE = (100, 200)


@pytest.mark.parametrize("words", ["A1", "ES", "Dentista Porto Alegre"])
def test_unreadable_region_keeps_text_layer_as_partial(monkeypatch, words):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: _tsv(words, 42.4))
    pages = extract(sample_pdf(), "application/pdf")
    assert pages[3] == {
        "page": 4,
        "text": "Tabela de cargos - A1",
        "method": "ocr_partial",
    }
    assert pages[0]["method"] == pages[8]["method"] == "text"
    assert "15/01/2027" in pages[8]["text"]


@pytest.mark.parametrize(
    "words,confidence,width,method",
    [
        ("", 0, 300, "text"),
        ("— |", 20, 300, "text"),
        ("ES e", 20, 130, "text"),
        ("ES e", 20, 300, "ocr_partial"),
        ("20h", 20, 130, "ocr_partial"),
        ("Dentista", 20, 130, "ocr_partial"),
        ("ab cd ef gh", 20, 130, "ocr_partial"),
    ],
)
def test_logo_is_not_partial_but_possible_content_is(
    monkeypatch, words, confidence, width, method
):
    import pymupdf

    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        return _tsv(words, confidence)

    monkeypatch.setattr(subprocess, "run", run)
    with pymupdf.open() as doc:
        for _ in range(2):
            page = doc.new_page()
            page.insert_text(HEADER, "Edital de dentista")
            page.insert_image(
                pymupdf.Rect(50, 100, 50 + width, 230),
                stream=_picture(),
                keep_proportion=False,
            )
        content = doc.tobytes()
    pages = extract(content, "application/pdf")
    assert len(calls) == 1
    assert [(p["text"], p["method"]) for p in pages] == [
        ("Edital de dentista", method)
    ] * 2


def test_oversized_image_is_partial(monkeypatch):
    monkeypatch.setattr("extraction.MAX_PAGE_PIXELS", 10_000)
    pages = extract(sample_pdf(), "application/pdf")
    assert pages[3]["method"] == "ocr_partial"


@pytest.mark.parametrize("words", ["Borrado", ""])
def test_unreadable_image_page_does_not_discard_document(monkeypatch, words):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: _tsv(words, 20))
    pdf = _pdf(("Edital de dentista", None, HEADER), (None, _picture(), None))
    assert extract(pdf, "application/pdf") == [
        {"page": 1, "text": "Edital de dentista", "method": "text"},
        {"page": 2, "text": "", "method": "ocr_unreadable"},
    ]
    with pytest.raises(ValueError, match="Unable to extract document"):
        extract(_pdf((None, _picture(), None)), "application/pdf")
    with pytest.raises(ValueError, match="Unable to extract document"):
        extract(_picture(), "image/png")


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("tesseract"),
        subprocess.CalledProcessError(1, "tesseract"),
        subprocess.TimeoutExpired("tesseract", 30),
    ],
)
def test_ocr_process_failure_rejects_document(monkeypatch, error):
    def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="^Unable to extract document$"):
        extract(sample_pdf(), "application/pdf")


def test_repeated_image_is_read_once(monkeypatch):
    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        return _tsv("Prefeitura", 95)

    monkeypatch.setattr(subprocess, "run", run)
    pages = extract(
        _pdf(
            ("Um", _picture(), HEADER),
            ("Dois", _picture(), HEADER),
            ("Outra", _picture(90), HEADER),
        ),
        "application/pdf",
    )
    assert len(calls) == 2
    assert [p["text"] for p in pages] == [
        "Um\nPrefeitura",
        "Dois\nPrefeitura",
        "Outra\nPrefeitura",
    ]
    assert {p["method"] for p in pages} == {"ocr"}


@pytest.mark.parametrize("rotation", [0, 90])
def test_repeated_background_does_not_copy_text_between_pages(monkeypatch, rotation):
    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        return _tsv("Segredo", 95)

    monkeypatch.setattr(subprocess, "run", run)
    pages = extract(
        _pdf(
            ("Segredo", _picture(), OVER_IMAGE),
            ("Dois", _picture(), OVER_IMAGE),
            rotation=rotation,
        ),
        "application/pdf",
    )
    assert len(calls) == 1
    assert pages[1] == {"page": 2, "text": "Dois", "method": "text"}


def test_unreadable_pages_are_never_selected_for_analysis():
    from domain.decision import select_pages

    pages = [
        {"page": 1, "text": "Edital de dentista"},
        {"page": 2, "text": ""},
    ]
    selected = select_pages(pages, [{"keywords": ["dentista"]}])
    assert [p["page"] for p in selected] == [1]
