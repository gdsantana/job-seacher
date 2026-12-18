import sys
import types

import pytest

import cli


@pytest.fixture
def configured(tmp_path, monkeypatch):
    sources = [
        {"id": "s", "adapter": "firecrawl", "enabled": True, "interval_minutes": 5},
        {"id": "off", "adapter": "firecrawl", "enabled": False, "interval_minutes": 5},
    ]
    profiles = [{"id": "p", "enabled": True}]
    monkeypatch.setattr(cli, "load_config", lambda *args: (sources, profiles))
    calls = []
    worker = types.ModuleType("cli.worker")
    worker.run_once = lambda db, src, prof, clock: calls.append(("run", src)) or 0
    worker.drain = lambda *args, stages: calls.append(("drain", stages))
    worker.serve = lambda *args: calls.append(("serve",))
    monkeypatch.setitem(sys.modules, "cli.worker", worker)
    return ["--db", str(tmp_path / "db")], calls


def test_sources_run_and_disabled(configured):
    args, calls = configured
    assert cli.main(args + ["sources", "run", "s"]) == 0
    assert calls[0][1][0]["id"] == "s"
    assert cli.main(args + ["sources", "run", "off"]) == 1
    assert len(calls) == 1


def test_test_source_never_calls_worker(configured, monkeypatch, capsys):
    args, calls = configured

    class Adapter:
        def __init__(self, source):
            pass

        def discover(self, source, checkpoint):
            return {
                "references": [
                    {"url": "https://example.org/a?secret=x", "attachments": []}
                ]
            }

    monkeypatch.setitem(cli.ADAPTERS, "firecrawl", Adapter)
    assert cli.main(args + ["sources", "test", "s"]) == 0
    assert not calls and "secret" not in capsys.readouterr().out


def test_reprocess_and_serve(configured, monkeypatch):
    args, calls = configured
    import domain.analysis

    monkeypatch.setattr(
        domain.analysis,
        "reprocess",
        lambda db, profile, ids, now: calls.append(("reprocess", ids)),
    )
    assert cli.main(args + ["profiles", "reprocess", "p"]) == 0
    assert calls == [("reprocess", {"s"}), ("drain", ["analyze", "deliver"])]
    assert cli.main(args + ["serve"]) == 0
    assert calls[-1] == ("serve",)


def test_reconcile_arguments_and_sanitized_failure(configured, monkeypatch, capsys):
    args, _ = configured
    with pytest.raises(SystemExit) as exc:
        cli.main(
            args + ["deliveries", "reconcile", "1", "--author", "a", "--reason", "b"]
        )
    assert exc.value.code == 2

    def fail(*args):
        raise ValueError("secret credentials")

    monkeypatch.setattr(cli, "load_config", fail)
    assert cli.main(args + ["review", "list"]) == 1
    assert "secret credentials" not in capsys.readouterr().err


def test_run_with_real_worker(tmp_path, monkeypatch):
    from cli import worker

    source = {"id": "s", "adapter": "firecrawl", "enabled": True, "interval_minutes": 5}
    monkeypatch.setattr(cli, "load_config", lambda *args: ([source], []))
    observed = []
    monkeypatch.setattr(
        worker.collector, "discover", lambda db, src, now: observed.append(src["id"])
    )
    assert cli.main(["--db", str(tmp_path / "db"), "sources", "run", "s"]) == 0
    assert observed == ["s"]


def test_status_hides_payload(configured, capsys):
    import storage

    args, _ = configured
    db = storage.connect(args[1])
    storage.enqueue(db, "analyze", "1", {"text": "sensitive"}, 1)
    db.close()
    assert cli.main(args + ["status"]) == 0
    output = capsys.readouterr().out
    assert "tasks analyze pending 1" in output and "sensitive" not in output
