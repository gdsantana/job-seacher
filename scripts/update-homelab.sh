#!/usr/bin/env bash
set -Eeuo pipefail
set +x

usage='Uso: ./update-homelab.sh [-y] [vX.Y.Z] | ./update-homelab.sh --backup'
phase=prepare
work=
backup=
final=
running=
cleanup() {
  [[ -z $work ]] || rm -rf -- "$work"
  [[ -z $backup ]] || rm -f -- "$backup"
  if [[ $phase == stopped && -n $running ]]; then
    echo 'Falha antes da migração: o banco não foi alterado. Religando os serviços da versão anterior.' >&2 || :
    # shellcheck disable=SC2086 # um ID de container por palavra
    docker start $running >&2 || echo 'Não foi possível religar os serviços. Verifique-os manualmente.' >&2
  fi
}
trap cleanup EXIT
trap 'echo "Operação interrompida antes da migração. O banco não foi alterado." >&2' ERR

for command in curl docker flock sha256sum tar python3; do
  command -v "$command" >/dev/null || { echo "Comando ausente: $command" >&2; exit 1; }
done
assume_yes=false
backup_only=false
tag=
while [[ $# -gt 0 ]]; do
  case "$1" in
    -y|--yes) assume_yes=true ;;
    --backup) backup_only=true ;;
    -h|--help) echo "$usage"; exit 0 ;;
    *) [[ -z $tag && $1 =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || { echo "$usage" >&2; exit 1; }; tag=$1 ;;
  esac
  shift
done
[[ $backup_only == false || -z $tag ]] || { echo "$usage" >&2; exit 1; }
root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$root"
[[ -f .env && ! -L .env && -d config && ! -L config && -f config/sources.yaml && ! -L config/sources.yaml && -f config/profiles.yaml && ! -L config/profiles.yaml ]] || { echo 'Valide .env e os arquivos config/ antes de atualizar.' >&2; exit 1; }
mkdir -p .job-searcher
[[ ! -L .job-searcher ]] || { echo 'Diretório .job-searcher inválido.' >&2; exit 1; }
exec 9>.job-searcher/update.lock
flock -n 9 || { echo 'Outra atualização ou backup está em andamento.' >&2; exit 1; }

use_release() {
  export JOB_SEARCHER_VERSION=$1
  compose=(docker compose --project-directory "$root" --env-file "$root/.env" -f "$root/.job-searcher/releases/$1/compose.yml")
  docker volume inspect job-searcher_collector_data >/dev/null || { echo 'Volume job-searcher_collector_data ausente; backup cancelado.' >&2; exit 1; }
}

# Copia o banco pela API de backup do SQLite, segura com os serviços ativos, e só
# publica o nome final depois de verificar a cópia. $1 é o prefixo do arquivo.
create_backup() {
  local python_code digest
  backup_dir=${JOB_SEARCHER_BACKUP_DIR:-$HOME/job-searcher-backups}
  umask 077
  mkdir -p "$backup_dir"
  backup=$(mktemp "$backup_dir/$1-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX.sqlite.partial")
  final=${backup%.partial}
  python_code=$(cat <<'PY'
import shutil
import sqlite3
import sys
import tempfile

source = sqlite3.connect("file:/app/data/jobs.sqlite?mode=ro", uri=True, timeout=30)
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
  digest=$(sha256sum < "$backup")
  printf '%s  %s\n' "${digest%% *}" "${final##*/}" > "$final.sha256"
  mv "$backup" "$final"
}

# Mantém as cópias diárias dos 14 dias mais recentes. Só considera nomes criados
# por --backup: as cópias feitas antes de atualizar e outros arquivos ficam.
prune_daily_backups() {
  local file day last='' days=0
  while IFS= read -r file; do
    [[ $file =~ ^jobs-daily-([0-9]{8})T[0-9]{6}Z-[A-Za-z0-9]{8}\.sqlite$ ]] || continue
    day=${BASH_REMATCH[1]}
    if [[ $day != "$last" ]]; then
      last=$day
      days=$((days + 1))
    fi
    (( days <= 14 )) || rm -f -- "$backup_dir/$file" "$backup_dir/$file.sha256"
  done < <(find "$backup_dir" -maxdepth 1 -type f -name 'jobs-daily-*.sqlite' -printf '%f\n' | LC_ALL=C sort -r)
}

if [[ $backup_only == true ]]; then
  trap 'echo "Backup interrompido. O banco e as cópias anteriores não foram alterados." >&2' ERR
  [[ -f .job-searcher/deployed-version ]] || { echo 'Nenhuma versão instalada; backup cancelado.' >&2; exit 1; }
  use_release "$(cat .job-searcher/deployed-version)"
  create_backup jobs-daily
  prune_daily_backups
  printf 'Backup concluído: %s\n' "$final"
  exit 0
fi

repo=gdsantana/job-seacher
release_url="https://api.github.com/repos/$repo/releases"
if [[ -z $tag ]]; then
  tag=$(curl -fsSL "$release_url/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')
fi
[[ $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || { echo 'Escolha uma release estável vX.Y.Z.' >&2; exit 1; }
curl -fsSL "$release_url/tags/$tag" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["tag_name"] == sys.argv[1] and not r["draft"] and not r["prerelease"]' "$tag" || { echo 'Release indisponível ou instável.' >&2; exit 1; }
work=$(mktemp -d)
curl -fsSL "https://github.com/$repo/releases/download/$tag/job-searcher-deploy.tar.gz" -o "$work/deploy.tar.gz"
# Versões instaladas conferem esta lista exata: incluir ou remover um arquivo do
# pacote impede que elas atualizem.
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
use_release "$tag"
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

running=$(docker ps -q --filter label=com.docker.compose.project=job-searcher --filter label=com.docker.compose.oneoff=False)
phase=stopped
"${compose[@]}" stop collector jobs-api web
create_backup jobs
phase=migrating
trap 'echo "Atualização interrompida. Verifique os serviços e o banco antes de continuar; não reverta imagens sem validar a migração. Backup para recuperação: $final" >&2' ERR
"${compose[@]}" run --rm -T --no-deps migrate
"${compose[@]}" up -d --no-deps --wait web jobs-api collector
"${compose[@]}" ps
printf '%s\n' "$tag" > .job-searcher/deployed-version
# Atualiza este script para a próxima execução, exceto ao instalar uma release
# antiga, cujo script não tem --backup e quebraria o agendamento.
if grep -Fq -- '--backup)' "$work/update-homelab.sh"; then
  install -m 755 "$work/update-homelab.sh" .job-searcher/update-homelab.sh.new
  mv -f .job-searcher/update-homelab.sh.new update-homelab.sh
  # shellcheck disable=SC2016 # expandido ao executar o atalho
  printf '%s\n' '#!/usr/bin/env bash' 'exec "$(dirname "${BASH_SOURCE[0]}")/update-homelab.sh" --backup' > backup-homelab.sh
  chmod 755 backup-homelab.sh
fi
printf 'Atualização concluída. Backup: %s\n' "$final"
