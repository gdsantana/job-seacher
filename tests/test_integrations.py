import json

import pytest
import urllib3

from integrations import (
    RetryableError,
    UncertainError,
    classify,
    notify,
    recommend,
)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name, value in {
        "HERMES_URL": "http://hermes",
        "HERMES_KEY": "secret",
        "HERMES_MODEL": "model",
        "DISCORD_WEBHOOK_URL": "https://discord.example/hook/secret",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("HERMES_TIMEOUT", raising=False)


def stub(monkeypatch, status, data, captured, headers=None):
    class Pool:
        def __init__(self, **kwargs):
            assert kwargs["retries"] is False
            self.timeout = kwargs["timeout"]

        def request(self, method, url, **kwargs):
            kwargs["timeout"] = self.timeout
            captured.append((url, json.loads(kwargs["body"]), kwargs))
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            return type(
                "Response",
                (),
                {"status": status, "data": body, "headers": headers or {}},
            )()

    monkeypatch.setattr(urllib3, "PoolManager", Pool)


def reply(content, finish_reason="stop"):
    return {
        "choices": [{"finish_reason": finish_reason, "message": {"content": content}}]
    }


def test_classify_envelope(monkeypatch):
    captured = []
    stub(
        monkeypatch,
        200,
        {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": '{"opportunities":[{"role":"Dentista"}]}'},
                }
            ]
        },
        captured,
    )
    assert classify([{"page": 1, "text": "Dentista"}], ["dentista"]) == [
        {"role": "Dentista"}
    ]
    assert captured[0][1]["stream"] is False
    stub(
        monkeypatch,
        200,
        {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]},
        captured,
    )
    with pytest.raises(RetryableError):
        classify([], [])


@pytest.mark.parametrize(
    "wrap",
    [
        "```json\n{}\n```",
        "```\n{}\n```",
        "Segue o resultado:\n\n```json\n{}\n```\nFim.",
        "Resultado: {}",
    ],
)
def test_hermes_json_in_fence_or_short_prose(monkeypatch, wrap):
    answer = wrap.replace("{}", '{"opportunities": [{"role": "Dentista {A1}"}]}')
    stub(monkeypatch, 200, reply(answer), [])
    assert classify([], []) == [{"role": "Dentista {A1}"}]
    stub(monkeypatch, 200, reply(wrap.replace("{}", '{"ids": ["1"]}')), [])
    assert recommend([], {}) == ["1"]


@pytest.mark.parametrize(
    "data",
    [
        b"<html>",
        {"error": "x"},
        reply('{"opportunities": []}', "length"),
        reply(None),
        reply(""),
        reply('```json\n{"opportunities": [{"role": "Dent'),
        reply('{"opportunities": []} {"opportunities": []}'),
        reply('[{"opportunities": []}]'),
        reply("texto " * 200 + '{"opportunities": []}'),
        reply('{"opportunities": {}}'),
        reply('{"opportunities": ["Dentista"]}'),
        reply('{"ids": [1]}'),
        reply("{}"),
        reply('{"a":' * 200_000),
    ],
)
def test_unusable_hermes_output(monkeypatch, data):
    stub(monkeypatch, 200, data, [])
    with pytest.raises(RetryableError):
        classify([], [])
    with pytest.raises(ValueError, match="inválida"):
        recommend([], {})


@pytest.mark.parametrize("status", [400, 401, 403])
def test_hermes_refusal_is_permanent(monkeypatch, status):
    stub(monkeypatch, status, {}, [])
    with pytest.raises(ValueError, match=str(status)):
        classify([], [])


def test_read_timeouts(monkeypatch):
    captured = []
    stub(monkeypatch, 200, reply('{"opportunities": []}'), captured)
    classify([], [])
    monkeypatch.setenv("HERMES_TIMEOUT", "240")
    classify([], [])
    stub(monkeypatch, 200, {"id": "123"}, captured)
    notify({"role": "Dentista", "source_url": "https://example.org"})
    assert [c[2]["timeout"].read_timeout for c in captured] == [180, 240, 30]
    for value in ("0", "29", "241", "300", "-60", "60.5", "abc"):
        monkeypatch.setenv("HERMES_TIMEOUT", value)
        with pytest.raises(ValueError, match="HERMES_TIMEOUT"):
            classify([], [])
    assert len(captured) == 3


def test_prompt_states_contract(monkeypatch):
    captured = []
    stub(monkeypatch, 200, reply('{"opportunities": []}'), captured)
    classify([], [])
    assert "response_format" not in captured[0][1]
    prompt = captured[0][1]["messages"][0]["content"]
    for text in (
        "Não use blocos de código",
        "modality pode ser null",
        "data final das inscrições",
        "citação literal",
    ):
        assert text in prompt


@pytest.mark.parametrize(
    "header,expected",
    [
        ("1.5", 1.5),
        ("999999", 3600),
        ("inf", 3600),
        ("-1", None),
        ("nan", None),
        ("Wed, 21 Oct 2026 07:28:00 GMT", None),
        (None, None),
    ],
)
def test_rate_limit_carries_bounded_retry_after(monkeypatch, header, expected):
    stub(monkeypatch, 429, {}, [], {"Retry-After": header} if header else {})
    with pytest.raises(RetryableError) as error:
        notify({"role": "Dentista", "source_url": "https://example.org"})
    assert error.value.retry_after == expected
    assert RetryableError("Falha").retry_after is None


def test_discord_confirmation_and_failure(monkeypatch):
    captured = []
    stub(monkeypatch, 200, {"id": "123"}, captured)
    assert notify({"role": "Dentista", "source_url": "https://example.org"}) == "123"
    assert "wait=true" in captured[0][0]
    assert captured[0][1]["allowed_mentions"] == {"parse": []}
    stub(monkeypatch, 500, {}, captured)
    with pytest.raises(UncertainError):
        notify({"role": "Dentista", "source_url": "https://example.org"})
    stub(monkeypatch, 429, {}, captured)
    with pytest.raises(RetryableError):
        notify({"role": "Dentista", "source_url": "https://example.org"})


def test_discord_contains_specialty_and_reason(monkeypatch):
    captured = []
    stub(monkeypatch, 200, {"id": "123"}, captured)
    notify(
        {
            "role": "Dentista",
            "specialty": "Odontopediatria",
            "reason": "Cargo prioritário",
            "source_url": "https://example.org",
        }
    )
    content = captured[0][1]["content"]
    assert "Odontopediatria" in content
    assert "Cargo prioritário" in content


@pytest.mark.parametrize(
    "deadline,expected",
    [
        ("2027-01-15", "Prazo: 15/01/2027\n"),
        ("15/01/2027", "Prazo: 15/01/2027\n"),
        ("2027-01-15T18:30:00-03:00", "Prazo: 15/01/2027 às 18:30\n"),
        ("2027-01-15T21:30:00+00:00", "Prazo: 15/01/2027 às 18:30\n"),
        (None, "Prazo: não informado\n"),
    ],
)
def test_discord_deadline_format(monkeypatch, deadline, expected):
    captured = []
    stub(monkeypatch, 200, {"id": "123"}, captured)
    notify(
        {"role": "Dentista", "deadline": deadline, "source_url": "https://example.org"}
    )
    assert expected in captured[0][1]["content"]


def test_discord_message_layout(monkeypatch):
    captured = []
    stub(monkeypatch, 200, {"id": "123"}, captured)
    job = {
        "role": "Dentista",
        "city": "Porto Alegre",
        "state": "RS",
        "deadline": "2027-01-15",
        "modality": None,
        "reason": "cargo +35, cidade +30, modalidade +20 (modalidade não informada)",
        "source_url": "https://example.org/edital.pdf",
    }
    notify(job)
    assert captured[0][1]["content"].splitlines() == [
        "Dentista · Porto Alegre · RS",
        "Prazo: 15/01/2027",
        "Modalidade: não informada",
        "Prioridade: cargo +35, cidade +30, modalidade +20 (modalidade não informada)",
        "https://example.org/edital.pdf",
    ]
    notify({**job, "modality": "presencial"})
    assert "\nModalidade: presencial\n" in captured[1][1]["content"]


def test_discord_limit_keeps_link(monkeypatch):
    captured = []
    stub(monkeypatch, 200, {"id": "123"}, captured)
    url = "https://example.org/" + "a" * 1000
    notify(
        {
            "role": "Dentista " * 500,
            "modality": "x" * 3000,
            "deadline": "2027-01-15",
            "reason": "motivo " * 1000,
            "source_url": url,
        }
    )
    content = captured[0][1]["content"]
    assert len(content) <= 2000
    assert content.endswith("\n" + url)
    assert "Prazo: 15/01/2027" in content
    with pytest.raises(ValueError, match="excede"):
        notify({"role": "Dentista", "source_url": url * 2})
    assert len(captured) == 1
