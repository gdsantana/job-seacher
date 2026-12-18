import json

import pytest
import urllib3

from integrations import RetryableError, UncertainError, classify, import_job, notify


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name, value in {
        "HERMES_URL": "http://hermes",
        "HERMES_KEY": "secret",
        "HERMES_MODEL": "model",
        "JOBOPS_URL": "http://jobops",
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


def test_jobops_checks_identity(monkeypatch):
    captured = []
    job = {
        "role": "Dentista",
        "employer": "Hospital",
        "source_url": "https://example.org/file",
        "identity_key": "abc",
    }
    data = {
        "ok": True,
        "data": {
            "id": "123",
            "source": "manual",
            "sourceJobId": "abc",
            "status": "discovered",
            "jobUrl": job["source_url"],
        },
    }
    stub(monkeypatch, 200, data, captured)
    assert import_job(job) == "123"
    assert captured[0][1]["skipTailoring"] is True
    assert captured[0][1]["job"]["sourceJobId"] == "abc"
    data["data"]["sourceJobId"] = "different"
    with pytest.raises(ValueError, match="identidade"):
        import_job(job)
    del data["data"]["sourceJobId"]
    with pytest.raises(UncertainError):
        import_job(job)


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


def test_jobops_login_bearer_and_status(monkeypatch):
    monkeypatch.setenv("JOBOPS_USER", "test-user")
    monkeypatch.setenv("JOBOPS_PASSWORD", "test-password")
    requests = []

    class Pool:
        def __init__(self, **kwargs):
            pass

        def request(self, method, url, **kwargs):
            requests.append((url, kwargs))
            if url.endswith("/api/auth/login"):
                data = {"ok": True, "data": {"token": "test-token"}}
            else:
                assert kwargs["headers"]["Authorization"] == "Bearer test-token"
                data = {
                    "ok": True,
                    "data": {
                        "id": "1",
                        "source": "manual",
                        "sourceJobId": "abc",
                        "jobUrl": "https://example.org/file",
                        "status": "discovered",
                    },
                }
            return type(
                "Response", (), {"status": 200, "data": json.dumps(data).encode()}
            )()

    monkeypatch.setattr(urllib3, "PoolManager", Pool)
    assert (
        import_job(
            {
                "role": "Dentista",
                "employer": "Hospital",
                "source_url": "https://example.org/file",
                "identity_key": "abc",
            }
        )
        == "1"
    )
    assert json.loads(requests[0][1]["body"]) == {
        "username": "test-user",
        "password": "test-password",
    }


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


def test_jobops_duplicate_and_same_url_other_role(monkeypatch):
    captured = []
    job = {
        "role": "Dentista B2",
        "employer": "Hospital",
        "source_url": "https://example.org/file",
        "identity_key": "B2",
    }
    stub(
        monkeypatch,
        200,
        {
            "ok": True,
            "data": {
                "id": "a1",
                "source": "manual",
                "sourceJobId": "A1",
                "jobUrl": job["source_url"],
                "status": "discovered",
            },
        },
        captured,
    )
    with pytest.raises(ValueError, match="identidade"):
        import_job(job)
    stub(monkeypatch, 409, {}, captured)
    with pytest.raises(ValueError, match="409"):
        import_job(job)
