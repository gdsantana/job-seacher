import hashlib
import os
import shutil
import sqlite3
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
DAILY = "jobs-daily-*.sqlite"
# Installed versions compare this exact list and refuse any other bundle.
BUNDLE = [
    "compose.yml",
    "update-homelab.sh",
    "version",
    ".env.example",
    "config/sources.yaml",
    "config/profiles.yaml",
]


def _missing_gnu_tools():
    """The homelab scripts target Linux; macOS ships BSD tools and bash 3.2."""
    checks = {
        "flock": "command -v flock",
        "sha256sum": "command -v sha256sum",
        "bash 4+": "(( BASH_VERSINFO[0] >= 4 ))",
        "GNU cp": "cp --version | grep -q GNU",
        "GNU sed": "sed --version | grep -q GNU",
        "GNU find": "find --version | grep -q GNU",
    }
    if shutil.which("bash") is None:
        return ["bash"]
    return [
        name
        for name, check in checks.items()
        if subprocess.run(
            ["bash", "-c", check], capture_output=True, check=False
        ).returncode
    ]


MISSING = _missing_gnu_tools()
needs_gnu = pytest.mark.skipif(
    bool(MISSING), reason="Scripts exigem Linux; ausente: " + ", ".join(MISSING)
)


def _run(*args, env=None, cwd=None):
    return subprocess.run(
        args, capture_output=True, text=True, check=False, env=env, cwd=cwd
    )


def _release(tmp_path, tag):
    out = tmp_path / tag
    result = _run("bash", str(SCRIPTS / "package-release.sh"), tag, str(out), cwd=ROOT)
    assert result.returncode == 0, result.stderr
    return out


def _installed(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, log = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    root = tmp_path / "instance"
    result = _run("bash", str(release / "install.sh"), "v0.1.0", str(root), env=env)
    assert result.returncode == 0, result.stderr
    log.write_text("")
    return root, env, log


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
  *"volume ls"*) printf '%s\\n' "$VOLUMES" ;;
  *"ps -aq"*) printf '%s\\n' "$CONTAINERS" ;;
  *"ps -q"*) printf '%s\\n' old-web old-collector ;;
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
        "VOLUMES": "",
        "CONTAINERS": "",
        "MISSING_NETWORK": "",
    }
    return env, tmp_path / "commands.log"


def test_package_release_has_only_deploy_files(tmp_path):
    for tag in ("v0.1.0", "v0.1.1"):
        out = _release(tmp_path, tag)
        with tarfile.open(out / "job-searcher-deploy.tar.gz", "r:gz") as archive:
            assert sorted(archive.getnames()) == sorted(BUNDLE)
            payload = b"".join(
                archive.extractfile(member).read() for member in archive.getnames()
            )
            assert b"SECRET" not in payload and b"TOKEN=" not in payload
        assert (out / "install.sh").is_file()


@needs_gnu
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
    assert not any(line.startswith("start ") for line in commands)


@needs_gnu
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


@needs_gnu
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
    assert commands.splitlines()[-1] == "start old-web old-collector"
    assert not list((Path(env["HOME"]) / "job-searcher-backups").iterdir())


@needs_gnu
def test_failed_migration_keeps_services_stopped(tmp_path):
    root, env, log = _installed(tmp_path)
    env["FAIL_MATCH"] = "--no-deps migrate"
    result = _run("bash", str(root / "update-homelab.sh"), "--yes", "v0.1.0", env=env)
    assert result.returncode != 0
    commands = log.read_text().splitlines()
    assert commands[-1] == "MIGRATION"
    (backup,) = (Path(env["HOME"]) / "job-searcher-backups").glob("jobs-*.sqlite")
    assert str(backup) in result.stderr


@needs_gnu
def test_update_replaces_own_script_but_not_with_one_lacking_backup(tmp_path):
    root, env, _ = _installed(tmp_path)
    script = root / "update-homelab.sh"
    current = script.read_text()
    script.write_text(current + "# antigo\n")
    updated = _run("bash", str(script), "--yes", "v0.1.0", env=env)
    assert updated.returncode == 0, updated.stderr
    assert script.read_text() == current
    assert script.stat().st_mode & 0o777 == 0o755

    old = tmp_path / "old"
    old.mkdir()
    with tarfile.open(env["RELEASE_BUNDLE"]) as archive:
        archive.extractall(old, filter="data")
    (old / "update-homelab.sh").write_text("#!/usr/bin/env bash\n")
    with tarfile.open(tmp_path / "old.tar.gz", "w:gz") as archive:
        for name in BUNDLE:
            archive.add(old / name, name)
    env["RELEASE_BUNDLE"] = str(tmp_path / "old.tar.gz")
    updated = _run("bash", str(script), "--yes", "v0.1.0", env=env)
    assert updated.returncode == 0, updated.stderr
    assert script.read_text() == current


@needs_gnu
def test_daily_backup_is_verified_and_prunes_only_its_own_old_copies(tmp_path):
    root, env, log = _installed(tmp_path)
    backups = tmp_path / "backups"
    backups.mkdir()
    env["JOB_SEARCHER_BACKUP_DIR"] = str(backups)
    keep = [
        "jobs-20200101T000000Z-abcdefgh.sqlite",
        "jobs-daily-notas.sqlite",
        "outro.txt",
    ]
    daily = [
        f"jobs-daily-202001{day:02}T030000Z-abcdefgh.sqlite" for day in range(1, 16)
    ]
    # Two copies on one day must not push an older day out.
    daily.append("jobs-daily-20200115T040000Z-abcdefgh.sqlite")
    for name in [*keep, *daily, f"{daily[0]}.sha256"]:
        (backups / name).touch()

    env["FAIL_MATCH"] = "python"
    failed = _run(str(root / "backup-homelab.sh"), env=env)
    assert failed.returncode != 0
    assert {p.name for p in backups.iterdir()} == {*keep, *daily, f"{daily[0]}.sha256"}

    env["FAIL_MATCH"] = ""
    log.write_text("")
    result = _run(str(root / "backup-homelab.sh"), env=env)
    assert result.returncode == 0, result.stderr
    assert not any(" stop " in f" {line} " for line in log.read_text().splitlines())
    names = {p.name for p in backups.iterdir()}
    assert names >= {*keep, *daily[2:]}
    assert not names & {*daily[:2], f"{daily[0]}.sha256"}
    (new,) = {p for p in backups.glob(DAILY) if p.name not in {*keep, *daily}}
    assert new.stat().st_mode & 0o777 == 0o600
    digest = hashlib.sha256(new.read_bytes()).hexdigest()
    checksum = new.with_name(new.name + ".sha256").read_text()
    assert checksum == f"{digest}  {new.name}\n"


@needs_gnu
def test_backup_and_update_share_a_lock(tmp_path):
    root, env, log = _installed(tmp_path)
    with subprocess.Popen(
        ["flock", str(root / ".job-searcher/update.lock"), "sh", "-c", "echo; read _"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as holder:
        holder.stdout.readline()
        result = _run(str(root / "backup-homelab.sh"), env=env)
        holder.stdin.close()
    assert result.returncode != 0
    assert "em andamento" in result.stderr
    assert "BACKUP" not in log.read_text()


@needs_gnu
def test_install_without_image_access_creates_nothing(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, log = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    Path(env["HOME"]).mkdir()
    env |= {"MISSING_NETWORK": "1", "FAIL_MATCH": "pull"}
    root = tmp_path / "instance"
    result = _run("bash", str(release / "install.sh"), "v0.1.0", str(root), env=env)
    assert result.returncode != 0
    assert "docker login ghcr.io" in result.stderr
    assert not root.exists()
    assert not (Path(env["HOME"]) / "firecrawl-job-searcher").exists()
    assert " up " not in log.read_text()


@needs_gnu
def test_install_resumes_after_failure_without_losing_local_changes(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, log = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    Path(env["HOME"]).mkdir()
    env["WEB_HOST_PORT"] = "4200"
    env["FAIL_MATCH"] = "migrate"
    root = tmp_path / "instance"
    install = ("bash", str(release / "install.sh"), "v0.1.0", str(root))
    failed = _run(*install, env=env)
    assert failed.returncode != 0
    assert "retomar" in failed.stderr
    assert not (root / ".job-searcher/deployed-version").exists()

    del env["WEB_HOST_PORT"]
    env |= {
        "FAIL_MATCH": "",
        "VOLUMES": "job-searcher_collector_data",
        "CONTAINERS": "partial",
    }
    (root / "config/sources.yaml").write_text("sources: [local]\n")
    with (root / ".env").open("a") as file:
        file.write("LOCAL_SECRET=keep\n")
    log.write_text("")
    resumed = _run(*install, env=env)
    assert resumed.returncode == 0, resumed.stderr
    assert (root / "config/sources.yaml").read_text() == "sources: [local]\n"
    settings = (root / ".env").read_text()
    assert "LOCAL_SECRET=keep" in settings and "WEB_HOST_PORT=4200" in settings
    assert not (root / ".job-searcher/installing").exists()
    assert "volume rm" not in log.read_text() and " down" not in log.read_text()

    again = _run(*install, env=env)
    assert again.returncode != 0
    assert (root / ".job-searcher/deployed-version").read_text() == "v0.1.0\n"


@needs_gnu
def test_install_refuses_existing_volume_and_firecrawl_directory(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, _ = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    root = tmp_path / "instance"
    install = ("bash", str(release / "install.sh"), "v0.1.0", str(root))
    env["VOLUMES"] = "job-searcher_collector_data"
    assert _run(*install, env=env).returncode != 0
    assert not root.exists()

    firecrawl = Path(env["HOME"]) / "firecrawl-job-searcher"
    firecrawl.mkdir(parents=True)
    (firecrawl / ".env").write_text("POC_DB_PASSWORD=antiga\n")
    env |= {"VOLUMES": "", "MISSING_NETWORK": "1"}
    assert _run(*install, env=env).returncode != 0
    assert [p.name for p in firecrawl.iterdir()] == [".env"]
    assert not root.exists()


@needs_gnu
def test_install_resumes_firecrawl_with_the_same_password(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, _ = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    Path(env["HOME"]).mkdir()
    env |= {"MISSING_NETWORK": "1", "FAIL_MATCH": "up"}
    install = ("bash", str(release / "install.sh"), "v0.1.0", str(tmp_path / "i"))
    assert _run(*install, env=env).returncode != 0
    firecrawl = Path(env["HOME"]) / "firecrawl-job-searcher"
    password = (firecrawl / ".env").read_text()
    # Compose creates the network before failing on a container.
    env |= {"MISSING_NETWORK": "", "FAIL_MATCH": ""}
    resumed = _run(*install, env=env)
    assert resumed.returncode == 0, resumed.stderr
    assert (firecrawl / ".env").read_text() == password
    assert not (firecrawl / ".installing").exists()


@needs_gnu
def test_install_creates_firecrawl_when_network_is_missing(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, log = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    Path(env["HOME"]).mkdir()
    env["MISSING_NETWORK"] = "1"
    result = _run(
        "bash",
        str(release / "install.sh"),
        "v0.1.0",
        str(tmp_path / "instance"),
        env=env,
    )
    assert result.returncode == 0, result.stderr
    firecrawl = Path(env["HOME"]) / "firecrawl-job-searcher"
    assert (firecrawl / ".env").stat().st_mode & 0o777 == 0o600
    assert "--project-name job-searcher-firecrawl-poc" in log.read_text()


@needs_gnu
def test_install_selects_latest_release_without_gh(tmp_path):
    release = _release(tmp_path, "v0.1.0")
    env, _ = _fake_commands(tmp_path, release / "job-searcher-deploy.tar.gz")
    Path(env["HOME"]).mkdir()
    result = _run("bash", str(release / "install.sh"), env=env)
    assert result.returncode == 0, result.stderr
    assert (
        Path(env["HOME"]) / "job-searcher/.job-searcher/deployed-version"
    ).read_text() == "v0.1.0\n"
