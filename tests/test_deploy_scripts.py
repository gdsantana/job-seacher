import os
import sqlite3
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _run(*args, env=None, cwd=None):
    return subprocess.run(
        args, capture_output=True, text=True, check=False, env=env, cwd=cwd
    )


def _release(tmp_path, tag):
    out = tmp_path / tag
    result = _run("bash", str(SCRIPTS / "package-release.sh"), tag, str(out), cwd=ROOT)
    assert result.returncode == 0, result.stderr
    return out


def _fake_commands(tmp_path, bundle):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    commands = {
        "curl": """#!/bin/bash
url=
out=
while [[ $# -gt 0 ]]; do
  case "$1" in -o) out=$2; shift 2 ;; http*) url=$1; shift ;; *) shift ;; esac
done
case "$url" in
  */releases/latest|*/releases/tags/*) printf '{"tag_name":"%s","draft":false,"prerelease":false}\\n' "$RELEASE_TAG" ;;
  */job-searcher-deploy.tar.gz) cp "$RELEASE_BUNDLE" "$out" ;;
  */deploy/firecrawl.compose.yaml) printf 'services: {}\\n' > "$out" ;;
  *) exit 1 ;;
esac
""",
        "ss": "#!/bin/bash\nexit 0\n",
        "docker": """#!/bin/bash
if [[ " $* " == *" --entrypoint python "* ]]; then
  printf '%s\\n' BACKUP >> "$COMMAND_LOG"
elif [[ " $* " == *" run "* && " $* " == *" migrate "* ]]; then
  printf '%s\\n' MIGRATION >> "$COMMAND_LOG"
else
  printf '%s\\n' "$*" >> "$COMMAND_LOG"
fi
case "$*" in
  *"volume ls"*) printf '%s\\n' "" ;;
  *"ps -aq"*) printf '%s\\n' "" ;;
  *"network inspect"*) [[ "$MISSING_NETWORK" != 1 ]] || exit 1; printf '%s\\n' "[]" ;;
  *"run"*"--entrypoint python"*) cat "$BACKUP_DB" ;;
esac
if [[ " $* " == *" $FAIL_MATCH "* && -n "$FAIL_MATCH" ]]; then exit 1; fi
exit 0
""",
    }
    for name, body in commands.items():
        path = bindir / name
        path.write_text(body)
        path.chmod(0o755)
    db = tmp_path / "synthetic.sqlite"
    con = sqlite3.connect(db)
    con.execute("create table jobs (id integer)")
    con.commit()
    con.close()
    env = os.environ | {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": str(tmp_path / "home"),
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
        "RELEASE_TAG": bundle.parent.name,
        "RELEASE_BUNDLE": str(bundle),
        "COMMAND_LOG": str(tmp_path / "commands.log"),
        "BACKUP_DB": str(db),
        "FAIL_MATCH": "",
        "MISSING_NETWORK": "",
    }
    return env, tmp_path / "commands.log"


def test_package_release_has_only_deploy_files(tmp_path):
    for tag in ("v0.1.0", "v0.1.1"):
        out = _release(tmp_path, tag)
        with tarfile.open(out / "job-searcher-deploy.tar.gz", "r:gz") as archive:
            assert sorted(archive.getnames()) == sorted(
                [
                    "compose.yml",
                    "update-homelab.sh",
                    "version",
                    ".env.example",
                    "config/sources.yaml",
                    "config/profiles.yaml",
                ]
            )
            payload = b"".join(
                archive.extractfile(member).read() for member in archive.getnames()
            )
            assert b"SECRET" not in payload and b"TOKEN=" not in payload
        assert (out / "install.sh").is_file()


def test_install_and_update_preserve_local_config_and_back_up_before_migration(
    tmp_path,
):
    first = _release(tmp_path, "v0.1.0")
    second = _release(tmp_path, "v0.1.1")
    env, log = _fake_commands(tmp_path, first / "job-searcher-deploy.tar.gz")
    temp = tmp_path / "user's temp"
    temp.mkdir()
    env["TMPDIR"] = str(temp)
    root = tmp_path / "instance"
    installed = _run("bash", str(first / "install.sh"), "v0.1.0", str(root), env=env)
    assert installed.returncode == 0, installed.stderr
    assert (root / ".job-searcher/deployed-version").read_text() == "v0.1.0\n"
    log.write_text("")
    (root / ".env").write_text("LOCAL_SECRET=keep\n")
    (root / "config/sources.yaml").write_text("sources: [local]\n")
    env |= {
        "RELEASE_TAG": "v0.1.1",
        "RELEASE_BUNDLE": str(second / "job-searcher-deploy.tar.gz"),
    }
    updated = _run("bash", str(root / "update-homelab.sh"), "--yes", "v0.1.1", env=env)
    assert updated.returncode == 0, updated.stderr
    assert not list(temp.iterdir())
    assert (root / ".env").read_text() == "LOCAL_SECRET=keep\n"
    assert (root / "config/sources.yaml").read_text() == "sources: [local]\n"
    assert (root / ".job-searcher/deployed-version").read_text() == "v0.1.1\n"
    commands = log.read_text().splitlines()
    backup = commands.index("BACKUP")
    migration = commands.index("MIGRATION")
    assert backup < migration


def test_install_rejects_nonempty_destination_and_wrong_bundle_tag(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, _ = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep").touch()
    result = _run("bash", str(release / "install.sh"), "v0.1.0", str(occupied), env=env)
    assert result.returncode != 0
    assert (occupied / "keep").exists()
    wrong = _run(
        "bash", str(release / "install.sh"), "v0.1.1", str(tmp_path / "wrong"), env=env
    )
    assert wrong.returncode != 0
    assert not (tmp_path / "wrong/.job-searcher/deployed-version").exists()


def test_failed_backup_prevents_migration_and_version_marker(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, log = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    root = tmp_path / "instance"
    assert (
        _run(
            "bash", str(release / "install.sh"), "v0.1.0", str(root), env=env
        ).returncode
        == 0
    )
    log.write_text("")
    (root / ".job-searcher/deployed-version").unlink()
    env["FAIL_MATCH"] = "python"
    result = _run("bash", str(root / "update-homelab.sh"), "--yes", "v0.1.0", env=env)
    assert result.returncode != 0
    assert not (root / ".job-searcher/deployed-version").exists()
    commands = log.read_text()
    assert "BACKUP" in commands
    assert "MIGRATION" not in commands


def test_install_creates_firecrawl_when_network_is_missing(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, log = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    Path(env["HOME"]).mkdir()
    env["MISSING_NETWORK"] = "1"
    result = _run("bash", str(release / "install.sh"), "v0.1.0", str(tmp_path / "instance"), env=env)
    assert result.returncode == 0, result.stderr
    firecrawl = Path(env["HOME"]) / "firecrawl-job-searcher"
    assert (firecrawl / ".env").stat().st_mode & 0o777 == 0o600
    assert "--project-name job-searcher-firecrawl-poc" in log.read_text()


def test_install_selects_latest_release_without_gh(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, _ = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    Path(env["HOME"]).mkdir()
    result = _run("bash", str(release / "install.sh"), env=env)
    assert result.returncode == 0, result.stderr
    assert (Path(env["HOME"]) / "job-searcher/.job-searcher/deployed-version").read_text() == "v0.1.0\n"
