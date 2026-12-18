"""Synthetic mixed PDF used by extraction and integration tests."""

import pymupdf


def sample_pdf() -> bytes:
    with pymupdf.open() as doc:
        for number in range(1, 10):
            page = doc.new_page()
            if number == 1:
                page.insert_text(
                    (50, 80),
                    "Prefeitura Exemplo - Edital 42/2026 - abertura de processo seletivo",
                    fontsize=12,
                )
            elif number == 4:
                page.insert_text((50, 60), "Tabela de cargos - A1", fontsize=12)
                with pymupdf.open() as image_doc:
                    image_page = image_doc.new_page(width=500, height=120)
                    image_page.insert_text(
                        (10, 35),
                        "Cirurgião-dentista | Odontopediatria",
                        fontsize=16,
                    )
                    image_page.insert_text(
                        (10, 70), "Porto Alegre/RS - presencial - 20h", fontsize=16
                    )
                    image = image_page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes(
                        "png"
                    )
                page.insert_image(pymupdf.Rect(50, 90, 550, 210), stream=image)
            elif number == 9:
                page.insert_text(
                    (50, 80), "Inscrições de 10/12/2026 até 15/01/2027", fontsize=12
                )
        return doc.tobytes()
