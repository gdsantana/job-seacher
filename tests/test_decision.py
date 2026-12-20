from datetime import datetime

import pytest

from domain.decision import TZ, decide, decision_for_score, is_open, select_pages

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
