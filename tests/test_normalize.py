import pytest

from domain.normalize import normalize

SOURCES = [
    {"id": "gupy", "allowed_domains": ["oralsin.gupy.io"]},
    {"id": "sesc_rs", "allowed_domains": ["www.trabalhenosistema.com.br"]},
    {"id": "prefeitura_poa", "allowed_domains": ["prefeitura.poa.br"]},
]
BASE = {
    "role": "Dentista",
    "employer": "SESC Centro",
    "city": "Porto Alegre",
    "state": "RS",
}


def test_sesc_salary_and_public_projection():
    job = dict(
        BASE,
        external_id="123",
        source_url="https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1/2",
        remuneration="R$\u00a01.751,05",
        requirements="private",
    )
    report = {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "listing_url": "https://www.trabalhenosistema.com.br/vagas/vagas-disponiveis",
        "jobs": [job],
    }
    result = normalize(report, SOURCES)[0]
    assert result["salary_brl"] == 1751.05
    assert result["source_id"] == "sesc_rs"
    assert "requirements" not in result


def test_gupy_conflict_and_invalid_url():
    job = dict(
        BASE,
        external_id="123",
        source_url="https://oralsin.gupy.io/jobs/123",
        deadline="2027-01-01",
        deadline_conflict=True,
    )
    report = {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "map": {"board": "https://oralsin.gupy.io/"},
        "jobs": [job],
    }
    assert normalize(report, SOURCES)[0]["deadline"] is None
    job["source_url"] = "https://oralsin.gupy.io/jobs/456"
    with pytest.raises(ValueError, match="Relatório offline inválido"):
        normalize(report, SOURCES)


def test_public_gupy_ids_and_sanitized_query_urls():
    report = {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "map": {"board": "https://oralsin.gupy.io/?token=secret"},
        "jobs": [
            dict(
                BASE,
                external_id=job_id,
                source_url=f"https://oralsin.gupy.io/jobs/{job_id}?token=secret&id=42&vaga=51999999999&vaga_id=550e8400-e29b-41d4-a716-446655440000#private",
            )
            for job_id in ("12345678901", "1234567890123456")
        ],
    }
    results = normalize(report, SOURCES)
    assert [job["source_url"] for job in results] == [
        "https://oralsin.gupy.io/jobs/12345678901?id=42&vaga_id=550e8400-e29b-41d4-a716-446655440000",
        "https://oralsin.gupy.io/jobs/1234567890123456?id=42&vaga_id=550e8400-e29b-41d4-a716-446655440000",
    ]
    report["jobs"].append(
        dict(
            BASE,
            external_id="12345678901",
            source_url="https://example.org/jobs/12345678901",
        )
    )
    with pytest.raises(ValueError, match="Relatório offline inválido"):
        normalize(report, SOURCES, strict=True)
    assert "errors" not in report


def test_invalid_item_is_skipped_and_reported_without_its_content():
    def job(job_id, **fields):
        url = f"https://oralsin.gupy.io/jobs/{job_id}"
        return dict(BASE, external_id=job_id, source_url=url, **fields)

    report = {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "map": {"board": "https://oralsin.gupy.io/"},
        "jobs": [
            dict(job("1"), role="Dentista \u00a0 Avaliador\n"),
            job("2", deadline="segredo"),
            "segredo",
        ],
    }
    (valid,) = normalize(report, SOURCES)
    assert valid["role"] == "Dentista Avaliador"
    assert [e["source_url"] for e in report["errors"]] == [
        "https://oralsin.gupy.io/jobs/2",
        None,
    ]
    assert "segredo" not in str(report["errors"])
    report["jobs"] = report["jobs"][1:]
    with pytest.raises(ValueError, match="Relatório offline inválido"):
        normalize(report, SOURCES)


def test_public_notice_civil_date():
    job = dict(
        BASE,
        notice_id="044/2026",
        role_code="CP 871",
        deadline="2026-06-23T17:00-03:00",
    )
    report = {
        "as_of": "2026-12-18",
        "source_id": "prefeitura_poa",
        "source_url": "https://prefeitura.poa.br/sites/notice.pdf",
        "opportunities": [job],
    }
    assert normalize(report, SOURCES)[0]["collected_at"] == "2026-12-18T00:00:00-03:00"


@pytest.mark.parametrize(
    ("target", "field", "value"),
    [
        ("report", "opportunities", []),
        ("report", "map", {"board": "https://oralsin.gupy.io/"}),
        ("report", "source_id", "gupy"),
        ("job", "state", "SC"),
        ("job", "state", None),
        ("job", "role", None),
        ("job", "external_id", None),
        (
            "job",
            "source_url",
            "https://user:password@www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1",
        ),
        ("job", "source_url", "https://example.com/vaga/vagas-disponiveis/1"),
    ],
)
def test_reject_invalid_sesc(target, field, value):
    job = dict(
        BASE,
        external_id="123",
        source_url="https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1",
    )
    report = {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "listing_url": "https://www.trabalhenosistema.com.br/vagas/vagas-disponiveis",
        "jobs": [job],
    }
    (job if target == "job" else report)[field] = value
    with pytest.raises(ValueError, match="Relatório offline inválido"):
        normalize(report, SOURCES)


@pytest.mark.parametrize(
    "field", ["notice_id", "role_code", "role", "employer", "city", "state"]
)
def test_reject_missing_notice_fields(field):
    job = dict(BASE, notice_id="044/2026", role_code="CP 871")
    job[field] = None
    report = {
        "as_of": "2026-12-18",
        "source_id": "prefeitura_poa",
        "source_url": "https://prefeitura.poa.br/sites/notice.pdf",
        "opportunities": [job],
    }
    with pytest.raises(ValueError, match="Relatório offline inválido"):
        normalize(report, SOURCES)


def sesc_report(**fields):
    job = dict(
        BASE,
        external_id="123",
        source_url="https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1",
        **fields,
    )
    return {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "listing_url": "https://www.trabalhenosistema.com.br/vagas/vagas-disponiveis",
        "jobs": [job],
    }


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize(
    ("remuneration", "salary"),
    [
        ("R$ 1.234,56", 1234.56),
        ("A combinar", None),
        ("De R$ 1.234,56 a R$ 2.000,00", None),
        ("R$ 1.234,56 + benefícios", None),
        ("R$ 50,00 por hora", None),
        ("R$ 1.2.3,00", None),
        ("Fale com rh@example.org ou 51 99999-9999", None),
        ("", None),
    ],
)
def test_free_text_remuneration_keeps_the_job(remuneration, salary, strict):
    report = sesc_report(remuneration=remuneration)
    (job,) = normalize(report, SOURCES, strict=strict)
    assert job["salary_brl"] == salary
    assert "errors" not in report
    assert "remuneration" not in job and "example.org" not in str(job)


@pytest.mark.parametrize(
    ("field", "value", "label"),
    [
        ("modality", "Fale com rh@example.org", "modalidade"),
        ("contract", ["CLT"], "contrato"),
        ("specialty", "https://example.org", "especialidade"),
        ("weekly_hours", 400, "carga horária"),
        ("weekly_hours", "example.org", "carga horária"),
        ("published_on", "example.org", "data de publicação"),
        ("salary_brl", float("nan"), "salário"),
        ("remuneration", {"example.org": 1}, "salário"),
    ],
)
def test_unusable_optional_field_is_dropped_and_noted(field, value, label):
    report = sesc_report(**{field: value})
    (job,) = normalize(report, SOURCES)
    assert job["salary_brl" if field == "remuneration" else field] is None
    assert job["role"] == "Dentista"
    assert report["errors"] == [
        {
            "source_url": job["source_url"],
            "error": f"Campo opcional ignorado por valor inválido: {label}",
        }
    ]
    assert "example.org" not in str(job)
    with pytest.raises(ValueError, match="Relatório offline inválido"):
        normalize(sesc_report(**{field: value}), SOURCES, strict=True)


def test_specialty_identifies_a_notice_and_is_not_dropped():
    job = dict(BASE, notice_id="044/2026", role_code="CP 871")
    report = {
        "as_of": "2026-12-18",
        "source_id": "prefeitura_poa",
        "source_url": "https://prefeitura.poa.br/sites/notice.pdf",
        "opportunities": [dict(job, specialty="rh@example.org")],
    }
    with pytest.raises(ValueError, match="Relatório offline inválido"):
        normalize(report, SOURCES)
