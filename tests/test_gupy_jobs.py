import pytest

from domain.gupy_jobs import job_url, parse_job

URL = "https://oralsin.gupy.io/jobs/13029363"


def page(
    title="Dentista Avaliador (a) | Unidade de Porto Alegre",
    city="Porto Alegre",
    state="Rio Grande do Sul",
):
    return {
        "metadata": {
            "canonicalUrl": URL,
            "jsonLd": [
                {
                    "@type": "JobPosting",
                    "title": title,
                    "hiringOrganization": {"name": "Oral Sin"},
                    "jobLocation": {
                        "address": {"addressLocality": city, "addressRegion": state}
                    },
                    "datePosted": "2026-12-15",
                    "validThrough": "2027-01-18",
                }
            ],
        },
        "markdown": f"{title}\n=====\n\nInscrições abertas até 12 de fevereiro de 2027\n\nTipo de vaga: Pessoa jurídica\n\nModelo de trabalho: Presencial\n\nDescrição menciona dentista.",
    }


def parse(data):
    return parse_job(
        URL, data, ["Porto Alegre", "Gravataí"], ["dentista", "odontólogo"]
    )


def test_visible_deadline_wins_over_metadata():
    job = parse(page())
    assert job["role"] == "Dentista Avaliador (a)"
    assert job["city"] == "Porto Alegre" and job["state"] == "RS"
    assert job["employer"] == "Oral Sin"
    assert job["modality"] == "Presencial" and job["contract"] == "Pessoa jurídica"
    assert job["external_id"] == "13029363" and job["published_on"] == "2026-12-15"
    assert job["deadline"] == "2027-02-12" and job["deadline_conflict"] is False
    assert job["evidence"]["page_deadline"] == "2027-02-12"
    assert job["evidence"]["json_ld_valid_through"] == "2027-01-18"
    assert job["registration_open"] is None


def test_visible_deadline_survives_invalid_metadata_and_title_is_collapsed():
    data = page("Dentista  Avaliador | Unidade")
    data["metadata"]["jsonLd"][0]["validThrough"] = "em breve"
    job = parse(data)
    assert job["role"] == "Dentista Avaliador"
    assert job["deadline"] == "2027-02-12"
    data["markdown"] = "Sem prazo"
    assert parse(data)["deadline"] is None


def test_closed_and_missing_fields():
    data = page("Cirurgião-dentista - Gravataí", "Gravatai", "RS")
    data["markdown"] = "Inscrições encerradas"
    job = parse(data)
    assert job["role"] == "Cirurgião-dentista" and job["city"] == "Gravataí"
    assert job["registration_open"] is False
    assert job["contract"] is job["modality"] is None
    assert job["deadline"] == "2027-01-18"


@pytest.mark.parametrize(
    "title", ["Auxiliar de dentista", "TSB", "Vendedor | Dentista", "Recepção"]
)
def test_rejects_unrelated_roles(title):
    assert parse(page(title)) is None


def test_location_and_redirect():
    assert parse(page(city="Porto Alegre do Norte")) is None
    assert parse(page(state="SP")) is None
    data = page()
    data["metadata"]["canonicalUrl"] = URL + "0"
    with pytest.raises(ValueError):
        parse(data)


def test_only_public_job_urls():
    assert job_url(URL + "/?campaign=x#apply") == URL
    for url in [
        "https://test.gupy.io/jobs/1/extra",
        "https://fakegupy.io/jobs/123",
        "https://test.gupy.io@host/jobs/1",
        "http://test.gupy.io/jobs/1",
    ]:
        assert job_url(url) is None


def test_invalid_publication_date_does_not_discard_the_job():
    from domain.normalize import normalize

    data = page()
    data["metadata"]["jsonLd"][0]["datePosted"] = "ontem"
    report = {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "map": {"board": "https://oralsin.gupy.io/"},
        "jobs": [parse(data)],
    }
    source = {"id": "gupy", "allowed_domains": ["oralsin.gupy.io"]}
    (job,) = normalize(report, [source])
    assert job["published_on"] is None and len(report["errors"]) == 1
