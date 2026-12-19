import json

import pytest
import urllib3

from integrations import RetryableError, UncertainError, classify, notify


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name, value in {
        "HERMES_URL": "http://hermes",
        "HERMES_KEY": "secret",
        "HERMES_MODEL": "model",
        "DISCORD_WEBHOOK_URL": "https://discord.example/hook/secret",
    }.items():
        monkeypatch.setenv(name, value)


def stub(monkeypatch, status, data, captured):
    class Pool:
        def __init__(self, **kwargs):
            assert kwargs["retries"] is False

        def request(self, method, url, **kwargs):
            captured.append((url, json.loads(kwargs["body"]), kwargs))
            return type(
                "Response", (), {"status": status, "data": json.dumps(data).encode()}
            )()

    monkeypatch.setattr(urllib3, "PoolManager", Pool)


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
    with pytest.raises(ValueError):
        classify([], [])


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
