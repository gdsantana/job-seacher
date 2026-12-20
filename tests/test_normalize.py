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
        ("job", "remuneration", "R$ 1.2.3,00"),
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
