from datetime import datetime

import pytest

from domain.decision import (
    OMITTED,
    PROMPT_LIMIT,
    TZ,
    decide,
    decision_for_score,
    is_open,
    job_identity,
    select_pages,
)

PROFILE = {
    "enabled": True,
    "keywords": ["dentista", "odontopediatria"],
    "priority_keywords": ["odontopediatria"],
    "preferred_cities": ["Porto Alegre"],
    "accepted_modalities": ["presencial"],
    "excluded_terms": [],
    "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
    "review_threshold": 40,
    "keep_threshold": 60,
    "notify_threshold": 85,
}
PAGES = [
    {
        "page": 1,
        "text": "Prefeitura Exemplo — Edital 42/2026 — abertura de processo seletivo",
    },
    {
        "page": 4,
        "text": "A1, Cirurgião-dentista, Odontopediatria, Porto Alegre/RS, presencial, 20h",
    },
    {"page": 9, "text": "Inscrições de 10/12/2026 até 15/01/2027"},
    {"page": 10, "text": "Lista de candidatos: Ana Silva, Bruno Souza"},
]
JOB = {
    "notice_id": "42/2026",
    "publication_type": "abertura",
    "employer": "Prefeitura Exemplo",
    "role_code": "A1",
    "role": "Cirurgião-dentista",
    "specialty": "Odontopediatria",
    "city": "Porto Alegre",
    "state": "RS",
    "modality": "presencial",
    "deadline": "2027-01-15",
    "salary_brl": None,
    "weekly_hours": 20,
    "evidence": [
        {"page": 1, "text": PAGES[0]["text"]},
        {"page": 4, "text": PAGES[1]["text"]},
        {"page": 9, "text": PAGES[2]["text"]},
    ],
}
NOW = datetime.fromisoformat("2026-12-18T10:00:00-03:00").timestamp()


def test_select_pages_keeps_candidate_and_notice_context_but_no_candidates():
    selected = select_pages(PAGES, [PROFILE])
    assert [p["page"] for p in selected] == [1, 4, 9]
    assert all("Ana Silva" not in p["text"] for p in selected)


def test_zero_is_a_valid_html_page_number():
    assert (
        select_pages([{"page": 0, "text": "vaga para dentista"}], [PROFILE])[0]["page"]
        == 0
    )


def test_decide_scores_and_identity_includes_specialty():
    result = decide(JOB, PROFILE, PAGES[:3], NOW)
    assert (result["decision"], result["score"]) == ("notify", 100)
    assert len(result["identity_key"]) == 64
    revised_pages = [
        *PAGES[:1],
        {"page": 4, "text": PAGES[1]["text"] + ", Odontologia"},
        PAGES[2],
    ]
    revised_evidence = [
        JOB["evidence"][0],
        {"page": 4, "text": revised_pages[1]["text"]},
        JOB["evidence"][2],
    ]
    assert (
        decide(
            {**JOB, "specialty": "Odontologia", "evidence": revised_evidence},
            PROFILE,
            revised_pages,
            NOW,
        )["identity_key"]
        != result["identity_key"]
    )


@pytest.mark.parametrize(
    "score,expected",
    [
        (39, "archive"),
        (40, "review"),
        (59, "review"),
        (60, "keep"),
        (84, "keep"),
        (85, "notify"),
    ],
)
def test_decision_score_boundaries(score, expected):
    assert decision_for_score(score, PROFILE) == expected


def test_dates_close_inclusively_and_missing_deadline_is_not_open():
    assert is_open(JOB, NOW)
    assert is_open({**JOB, "deadline": "15/01/2027"}, NOW)
    assert not is_open({**JOB, "deadline": None}, NOW)
    opening = datetime(2099, 6, 1, 0, tzinfo=TZ).timestamp()
    period = {"registration_start": "2099-06-01", "deadline": "2099-06-23"}
    assert not is_open(period, opening - 1)
    assert is_open(period, opening)
    assert not is_open(period, datetime(2099, 6, 24, tzinfo=TZ).timestamp())
    expired_pages = [*PAGES[:2], {"page": 9, "text": "Inscrições até 17/12/2026"}]
    expired = {
        **JOB,
        "deadline": "17/12/2026",
        "evidence": [
            *JOB["evidence"][:2],
            {"page": 9, "text": expired_pages[2]["text"]},
        ],
    }
    assert decide(expired, PROFILE, expired_pages, NOW)["decision"] == "archive"


def test_requires_evidence_for_claimed_facts():
    with pytest.raises(ValueError, match="city sem evidência"):
        decide({**JOB, "city": "Canoas"}, PROFILE, PAGES[:3], NOW)
    with pytest.raises(ValueError, match="deadline sem contexto"):
        decide({**JOB, "deadline": "2027-02-01"}, PROFILE, PAGES[:3], NOW)


def test_retification_requires_review_and_code_is_optional():
    ret = {**JOB, "publication_type": "Retificação"}
    ret_pages = [*PAGES[:3], {"page": 11, "text": "Retificação do Edital 42/2026"}]
    ret["evidence"] = [*JOB["evidence"], {"page": 11, "text": ret_pages[3]["text"]}]
    assert decide(ret, PROFILE, ret_pages, NOW)["decision"] == "review"
    assert decide({**JOB, "role_code": None}, PROFILE, PAGES[:3], NOW)["identity_key"]


def test_rejects_invented_evidence_and_invalid_types():
    with pytest.raises(ValueError, match="não confere"):
        decide(
            {**JOB, "evidence": [{"page": 4, "text": "Cargo inventado"}]},
            PROFILE,
            PAGES,
            NOW,
        )
    with pytest.raises(ValueError, match="weekly_hours inválido"):
        decide({**JOB, "weekly_hours": True}, PROFILE, PAGES[:3], NOW)


def test_general_role_and_no_candidate_list():
    general = {**JOB, "specialty": None}
    assert decide(general, PROFILE, PAGES, NOW)["score"] == 85
    assert (
        select_pages(
            [{"page": 1, "text": "Inscrições - lista de candidatos para dentista"}],
            [PROFILE],
        )
        == []
    )


def test_future_dates_and_unsupported_deadline_hour():
    future = datetime.fromisoformat("2026-12-01T00:00:00-03:00").timestamp()
    assert decide(JOB, PROFILE, PAGES, future)["decision"] == "review"
    with pytest.raises(ValueError, match="horário"):
        decide({**JOB, "deadline": "2027-01-15T17:00:00-03:00"}, PROFILE, PAGES, NOW)


@pytest.mark.parametrize("publication", ["resultado", "convocação", "homologação"])
def test_non_opening_archived_even_with_future_deadline(publication):
    page = {"page": 11, "text": publication}
    job = {**JOB, "publication_type": publication, "evidence": [*JOB["evidence"], page]}
    assert decide(job, PROFILE, [*PAGES, page], NOW)["decision"] == "archive"


def test_two_roles_in_two_cities_and_role_specific_exclusion():
    second = {"page": 5, "text": "B2, Dentista, Canoas/RS, presencial, 20h"}
    pages = [*PAGES, second]
    other = {
        **JOB,
        "role": "Dentista",
        "specialty": None,
        "role_code": "B2",
        "city": "Canoas",
        "evidence": [PAGES[0], second, PAGES[2]],
    }
    profile = {**PROFILE, "excluded_terms": ["odontopediatria"]}
    first_result = decide(JOB, profile, pages, NOW)
    second_result = decide(other, profile, pages, NOW)
    assert first_result["identity_key"] != second_result["identity_key"]
    assert (
        first_result["decision"] == "archive" and second_result["decision"] == "review"
    )
    with pytest.raises(ValueError, match="city sem evidência"):
        decide({**other, "city": "Porto Alegre"}, profile, pages, NOW)


def with_page(text, **changes):
    """Replace the registration page of the sample notice."""
    pages = [*PAGES[:2], {"page": 9, "text": text}]
    evidence = [*JOB["evidence"][:2], {"page": 9, "text": text}]
    return {**JOB, "evidence": evidence, **changes}, pages


def test_unstated_facts_keep_the_job_and_missing_identity_is_named():
    silent = {**JOB, "modality": None}
    result = decide(silent, PROFILE, PAGES[:3], NOW)
    assert (result["decision"], result["score"]) == ("notify", 100)
    open_profile = {**PROFILE, "accepted_modalities": []}
    assert decide(silent, open_profile, PAGES[:3], NOW)["decision"] == "notify"
    no_city = {**PROFILE, "preferred_cities": []}
    assert decide(silent, no_city, PAGES[:3], NOW)["reason"] == "perfil incompleto"
    for field, reason in (
        ("state", "UF ausente"),
        ("deadline", "prazo ausente"),
        ("publication_type", "tipo de publicação ausente"),
    ):
        result = decide({**JOB, field: None}, PROFILE, PAGES[:3], NOW)
        assert (result["decision"], result["reason"]) == ("review", reason)
        assert result["score"] > 0 and result["identity_key"]
    for field, label in (
        ("employer", "instituição"),
        ("notice_id", "número do edital"),
        ("role", "cargo"),
        ("city", "município"),
    ):
        with pytest.raises(ValueError, match=f"{label} ausente"):
            decide({**JOB, field: None}, PROFILE, PAGES[:3], NOW)
    with pytest.raises(ValueError, match="modality sem evidência"):
        decide({**JOB, "modality": "remoto"}, PROFILE, PAGES[:3], NOW)


@pytest.mark.parametrize(
    ("text", "deadline", "start"),
    [
        ("Inscrições até 15 de janeiro de 2027", "2027-01-15", None),
        ("Inscrições até o dia 1º de fevereiro\nde 2027", "2027-02-01", None),
        ("Inscrições até 1o de MARÇO de 2027", "2027-03-01", None),
        ("Prazo: 5/1/2027", "2027-01-05", None),
        (
            "Inscrições abertas de 10 de dezembro de 2026 a 15 de janeiro de 2027",
            "2027-01-15",
            "2026-12-10",
        ),
        ("Inscrições: 10/12 a 15/01/2027", "2027-01-15", "2026-12-10"),
        ("Inscrições de 4 a 15 de janeiro de 2027", "2027-01-15", "2027-01-04"),
    ],
)
def test_dates_written_out_in_portuguese(text, deadline, start):
    job, pages = with_page(text, deadline=deadline)
    result = decide(job, PROFILE, pages, NOW)
    assert result["registration_start"] == start
    assert result["decision"] == ("review" if start == "2027-01-04" else "notify")


def test_written_date_must_match_and_have_a_year():
    for text in (
        "Inscrições até 25 de janeiro de 2027",
        "Inscrições até 15 de janeiro",
        "Inscrições até 15 de março de 2027",
    ):
        job, pages = with_page(text)
        with pytest.raises(ValueError, match="deadline sem contexto"):
            decide(job, PROFILE, pages, NOW)


def test_salary_and_hours_as_notices_write_them():
    text = "Inscrições até 15/01/2027. R$ 3.500,00 por 20 (vinte) horas semanais."
    job, pages = with_page(text, salary_brl=3500)
    assert decide(job, PROFILE, pages, NOW)["decision"] == "notify"
    for wrong in (500, 3500.5, 35):
        with pytest.raises(ValueError, match="salary_brl"):
            decide({**job, "salary_brl": wrong}, PROFILE, pages, NOW)


def test_exclusion_ignores_other_roles_of_the_same_line():
    row = "A1, Cirurgião-dentista, Odontopediatria, Porto Alegre/RS, presencial, 20h, Auxiliar de dentista, Técnico"
    pages = [PAGES[0], {"page": 4, "text": row}, PAGES[2]]
    job = {**JOB, "evidence": pages}
    profile = {**PROFILE, "excluded_terms": ["auxiliar", "técnico"]}
    assert decide(job, profile, pages, NOW)["decision"] == "notify"
    helper = {**job, "role": "Auxiliar de dentista", "specialty": None}
    assert decide(helper, profile, pages, NOW)["decision"] == "archive"


def test_cpf_is_masked_and_only_real_lists_are_dropped():
    role = {"page": 4, "text": "Cargo: dentista"}
    registration = {
        "page": 9,
        "text": "Inscrições até 15/01/2027. Informe o CPF. Contato: 123.456.789-09. "
        "A relação de candidatos inscritos será divulgada no site. "
        "Divulgação da lista de inscritos: 20/01/2027",
    }
    selected = select_pages([role, registration], [PROFILE])
    assert [p["page"] for p in selected] == [4, 9]
    assert "15/01/2027" in selected[1]["text"]
    assert "123.456" not in selected[1]["text"]
    for text in (
        "Relação de inscritos\nAna Silva\nBruno Souza\nInscrição 1",
        "TORNA PÚBLICA a relação de candidatos: Ana Pereira, Bruno Vieira. Edital",
        "Edital\nAna 111.222.333-44\nBruno ***.555.666-**\nCaio ***.777.888-**",
    ):
        pages = [role, {"page": 5, "text": text}]
        assert [p["page"] for p in select_pages(pages, [PROFILE])] == [4], text


def test_long_web_page_keeps_distant_excerpts_literal():
    filler = "Texto sem relação com o assunto. " * 300
    text = (
        "Prefeitura Exemplo — Edital 42/2026\n"
        + filler
        + "Cargo: Cirurgião-dentista, salário R$ 13.500,00\n"
        + filler
        + "Inscrições até 15/01/2027\n"
        + filler
    )
    (page,) = select_pages([{"page": 0, "text": text}], [PROFILE])
    assert "Cirurgião-dentista" in page["text"] and "15/01/2027" in page["text"]
    excerpts = page["text"].split(OMITTED)
    assert len(excerpts) > 1 and all(part in text for part in excerpts)
    assert len(page["text"]) < len(text) / 2
    # A quote joining both sides of a gap is not evidence, with or without the mark.
    for joined in (
        excerpts[0][-20:] + OMITTED + excerpts[1][:20],
        excerpts[0][-20:] + excerpts[1][:20],
    ):
        job = {**JOB, "evidence": [{"page": 0, "text": joined}]}
        with pytest.raises(ValueError, match="não confere"):
            decide(job, PROFILE, [page], NOW)


def test_prompt_is_capped_with_role_period_and_first_page():
    filler = "Disposições gerais do edital de concurso para dentista. " * 70
    pages = [
        {"page": n, "text": f"Página {n}. {filler}"} for n in range(1, 41) if n != 38
    ]
    pages.append({"page": 38, "text": "Cronograma: inscrições até 15/01/2027"})
    selected = select_pages(pages, [PROFILE])
    assert sum(len(p["text"]) for p in selected) <= PROMPT_LIMIT + 1000
    texts = {p["page"]: p["text"] for p in selected}
    assert "Página 1." in texts[1] and "15/01/2027" in texts[38]
    assert selected == select_pages(pages[::-1], [PROFILE])


def test_identity_tolerates_equivalent_names_only():
    key = job_identity(JOB)
    for changes in (
        {"employer": "Prefeitura Municipal de Exemplo"},
        {"employer": "PREFEITURA DO MUNICÍPIO DE EXEMPLO/RS"},
        {"notice_id": "Edital 42/2026"},
        {"notice_id": "Edital nº 042/2026"},
        {"notice_id": "EDITAL DE ABERTURA N.º 42 / 2026"},
    ):
        assert job_identity({**JOB, **changes}) == key, changes
    for changes in (
        {"employer": "Câmara Municipal de Exemplo"},
        {"notice_id": "Edital 43/2026"},
        {"notice_id": "42/2027"},
        {"notice_id": "Concurso público 42/2026"},
        {"role_code": "A2"},
    ):
        assert job_identity({**JOB, **changes}) != key, changes
    health = {**JOB, "employer": "Secretaria Municipal de Saúde"}
    assert job_identity(health) != job_identity(
        {**JOB, "employer": "Secretaria de Saúde"}
    )
