import json

import cli


def report(role="Dentista"):
    return {
        "collected_at": "2026-12-18T09:59:32-03:00",
        "listing_url": "https://www.trabalhenosistema.com.br/vagas/vagas-disponiveis",
        "jobs": [
            {
                "external_id": "123",
                "role": role,
                "employer": "SESC Centro",
                "city": "Porto Alegre",
                "source_url": "https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/123",
            }
        ],
    }


def test_import_repeat_and_dry_run(tmp_path, capsys):
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report()), encoding="utf-8")
    db = tmp_path / "nested" / "jobs.db"
    args = ["--db", str(db), "ingest", "--file", str(path)]
    assert cli.main(args + ["--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["inserted"] == 1
    assert not db.parent.exists()
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["inserted"] == 1
    before = db.read_bytes()
    assert cli.main(args + ["--dry-run"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["unchanged"] == 1 and output["dry_run"] is True
    assert db.read_bytes() == before
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["unchanged"] == 1


def test_filter_and_all_roles(tmp_path, capsys):
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report("Auxiliar administrativo")), encoding="utf-8")
    args = ["--db", str(tmp_path / "db"), "ingest", "--file", str(path)]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["skipped"] == 1
    assert cli.main(args + ["--all-roles"]) == 0
    assert json.loads(capsys.readouterr().out)["inserted"] == 1


def test_invalid_batch_never_creates_db(tmp_path, capsys):
    good = tmp_path / "good.json"
    bad = tmp_path / "bad.json"
    good.write_text(json.dumps(report()), encoding="utf-8")
    bad.write_text('{"secret":', encoding="utf-8")
    db = tmp_path / "nested" / "db"
    assert (
        cli.main(["--db", str(db), "ingest", "--file", str(good), "--file", str(bad)])
        == 1
    )
    assert not db.parent.exists()
    assert "secret" not in capsys.readouterr().err


def test_dry_run_migrates_only_memory(tmp_path, capsys):
    import sqlite3

    from storage import SCHEMA

    db = tmp_path / "old.db"
    with sqlite3.connect(db) as connection:
        connection.executescript(SCHEMA)
        connection.execute("PRAGMA user_version=1")
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report()), encoding="utf-8")
    before = db.read_bytes()
    assert cli.main(["--db", str(db), "ingest", "--file", str(path), "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["inserted"] == 1
    assert db.read_bytes() == before


def test_error_messages_are_safe_and_identify_file(tmp_path, capsys):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(report()), encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text('{"secret":', encoding="utf-8")
    args = ["--db", str(tmp_path / "db"), "ingest", "--file", str(good), "--file"]
    assert cli.main(args + [str(bad)]) == 1
    err = capsys.readouterr().err
    assert "arquivo 2" in err and "JSON inválido" in err and "secret" not in err
    assert cli.main(args + [str(tmp_path / "missing")]) == 1
    assert "ler o arquivo 2" in capsys.readouterr().err
    bad.write_text("{}", encoding="utf-8")
    assert cli.main(args + [str(bad)]) == 1
    assert "formato não reconhecido" in capsys.readouterr().err


def test_import_visible_in_api_without_tasks_or_deliveries(tmp_path, capsys):
    from contextlib import closing

    from cli.api import application
    from domain.config import load_config
    from storage import connect
    from tests.test_api import request

    db = tmp_path / "db"
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report()), encoding="utf-8")
    with closing(connect(db)) as connection:
        assert connection.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 0
    assert cli.main(["--db", str(db), "ingest", "--file", str(path)]) == 0
    capsys.readouterr()
    sources, _ = load_config("config", cli.ADAPTERS)
    response = request(application(db, sources))
    assert response["status"] == "200 OK"
    assert response["body"]["jobs"][0]["role"] == "Dentista"
    with closing(connect(db)) as connection:
        assert connection.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 0


def test_conflict_error_does_not_echo_data(tmp_path, capsys):
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report()), encoding="utf-8")
    args = ["--db", str(tmp_path / "db"), "ingest", "--file", str(path)]
    assert cli.main(args) == 0
    capsys.readouterr()
    changed = report("Dentista especialista")
    path.write_text(json.dumps(changed), encoding="utf-8")
    assert cli.main(args) == 1
    err = capsys.readouterr().err
    assert "Conflito" in err and "secret" not in err


def test_single_invalid_item_rejects_the_whole_offline_file(tmp_path, capsys):
    data = report()
    data["jobs"].append(dict(data["jobs"][0], external_id="abc"))
    path = tmp_path / "report.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    db = tmp_path / "nested" / "db"
    assert cli.main(["--db", str(db), "ingest", "--file", str(path)]) == 1
    assert "arquivo 1" in capsys.readouterr().err
    assert not db.parent.exists()
