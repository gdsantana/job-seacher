#!/usr/bin/env bash
set -Eeuo pipefail
set +x
trap 'echo "Atualização interrompida. Verifique os serviços e o banco antes de continuar; não reverta imagens sem validar a migração. Consulte o backup para recuperação." >&2' ERR

for command in curl docker flock sha256sum tar python3; do
  command -v "$command" >/dev/null || { echo "Comando ausente: $command" >&2; exit 1; }
done
assume_yes=false
tag=
while [[ $# -gt 0 ]]; do
  case "$1" in
    -y|--yes) assume_yes=true ;;
    -h|--help) echo 'Uso: ./update-homelab.sh [-y] [vX.Y.Z]'; exit 0 ;;
    *) [[ -z $tag && $1 =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || { echo 'Uso: ./update-homelab.sh [-y] [vX.Y.Z]' >&2; exit 1; }; tag=$1 ;;
  esac
  shift
done
root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$root"
[[ -f .env && ! -L .env && -d config && ! -L config && -f config/sources.yaml && ! -L config/sources.yaml && -f config/profiles.yaml && ! -L config/profiles.yaml ]] || { echo 'Valide .env e os arquivos config/ antes de atualizar.' >&2; exit 1; }
mkdir -p .job-searcher
[[ ! -L .job-searcher ]] || { echo 'Diretório .job-searcher inválido.' >&2; exit 1; }
exec 9>.job-searcher/update.lock
flock -n 9 || { echo 'Outra atualização está em andamento.' >&2; exit 1; }
repo=gdsantana/job-seacher
release_url="https://api.github.com/repos/$repo/releases"
if [[ -z $tag ]]; then
  tag=$(curl -fsSL "$release_url/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')
fi
[[ $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || { echo 'Escolha uma release estável vX.Y.Z.' >&2; exit 1; }
curl -fsSL "$release_url/tags/$tag" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["tag_name"] == sys.argv[1] and not r["draft"] and not r["prerelease"]' "$tag" || { echo 'Release indisponível ou instável.' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
curl -fsSL "https://github.com/$repo/releases/download/$tag/job-searcher-deploy.tar.gz" -o "$work/deploy.tar.gz"
expected=(compose.yml update-homelab.sh version .env.example config/sources.yaml config/profiles.yaml)
mapfile -t members < <(tar -tzf "$work/deploy.tar.gz" | LC_ALL=C sort)
mapfile -t expected_sorted < <(printf '%s\n' "${expected[@]}" | LC_ALL=C sort)
[[ "${members[*]}" == "${expected_sorted[*]}" ]] || { echo 'Pacote de deploy inválido.' >&2; exit 1; }
while read -r mode _; do [[ $mode == -* ]] || { echo 'Pacote contém um link ou tipo de arquivo inválido.' >&2; exit 1; }; done < <(tar -tvzf "$work/deploy.tar.gz")
tar -xzf "$work/deploy.tar.gz" -C "$work" "${expected[@]}"
for file in "${expected[@]}"; do [[ -f $work/$file && ! -L $work/$file ]] || { echo 'Pacote de deploy inválido.' >&2; exit 1; }; done
[[ $(cat "$work/version") == "$tag" ]] || { echo 'Versão do pacote inválida.' >&2; exit 1; }
mkdir -p ".job-searcher/releases/$tag"
cp "$work/compose.yml" ".job-searcher/releases/$tag/compose.yml"
export JOB_SEARCHER_VERSION=$tag
compose=(docker compose --project-directory "$root" --env-file "$root/.env" -f "$root/.job-searcher/releases/$tag/compose.yml")
docker volume inspect job-searcher_collector_data >/dev/null || { echo 'Volume job-searcher_collector_data ausente; backup cancelado.' >&2; exit 1; }
"${compose[@]}" config --quiet
"${compose[@]}" pull web jobs-api collector
"${compose[@]}" run --rm -T --no-deps collector config validate
printf 'Alvo: %s\n' "$tag"
[[ ! -f .job-searcher/deployed-version ]] || printf 'Última versão concluída: %s\n' "$(cat .job-searcher/deployed-version)"
if [[ $assume_yes != true ]]; then
  printf 'Continuar com atualização e migração do banco? [y/N] '
  IFS= read -r answer || exit 1
  [[ $answer == y || $answer == Y ]] || { echo 'Atualização cancelada.'; exit 1; }
fi

"${compose[@]}" stop collector jobs-api web
backup_dir=${JOB_SEARCHER_BACKUP_DIR:-$HOME/job-searcher-backups}
umask 077
mkdir -p "$backup_dir"
backup=$(mktemp "$backup_dir/jobs-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX.sqlite.partial")
final=${backup%.partial}
python_code=$(cat <<'PY'
import shutil
import sqlite3
import sys
import tempfile

source = sqlite3.connect("file:/app/data/jobs.sqlite?mode=ro", uri=True)
if source.execute("PRAGMA integrity_check").fetchone() != ("ok",):
    raise RuntimeError("O banco de origem falhou no integrity_check")
with tempfile.NamedTemporaryFile() as snapshot:
    destination = sqlite3.connect(snapshot.name)
    source.backup(destination)
    destination.close()
    source.close()
    with open(snapshot.name, "rb") as backup_file:
        shutil.copyfileobj(backup_file, sys.stdout.buffer)
PY
)
"${compose[@]}" run --rm -T --no-deps --entrypoint python migrate -c "$python_code" > "$backup"
test -s "$backup"
python3 - "$backup" <<'PY'
import sqlite3
import sys

connection = sqlite3.connect("file:" + sys.argv[1] + "?mode=ro", uri=True)
result = connection.execute("PRAGMA integrity_check").fetchone()
connection.close()
if result != ("ok",):
    raise SystemExit("A cópia do backup falhou no integrity_check")
PY
mv "$backup" "$final"
sha256sum "$final" > "$final.sha256"
"${compose[@]}" run --rm -T --no-deps migrate
"${compose[@]}" up -d --no-deps --wait web jobs-api collector
"${compose[@]}" ps
printf '%s\n' "$tag" > .job-searcher/deployed-version
printf 'Atualização concluída. Backup: %s\n' "$final"
