#!/usr/bin/env bash
set -Eeuo pipefail
set +x

main() {
  for command in gh tar docker flock ss; do
    command -v "$command" >/dev/null || { echo "Comando ausente: $command" >&2; exit 1; }
  done
  [[ $# -le 2 ]] || { echo 'Uso: bash install.sh [vX.Y.Z] [diretório]' >&2; exit 1; }

  local tag=${1:-} root=${2:-$HOME/job-searcher} repo=gdsantana/job-seacher
  [[ ! -L $root ]] || { echo 'O diretório não pode ser um link simbólico.' >&2; exit 1; }
  if [[ -e $root ]]; then
    [[ -d $root && -z $(find "$root" -mindepth 1 -maxdepth 1 -print -quit) ]] || { echo 'Escolha um diretório vazio.' >&2; exit 1; }
  fi
  root=$(mkdir -p "$root" && cd "$root" && pwd)
  [[ -z $tag ]] && tag=$(gh release view --repo "$repo" --json tagName,isDraft,isPrerelease --jq 'select(.isDraft == false and .isPrerelease == false) | .tagName')
  [[ $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || { echo 'Informe uma tag estável no formato vX.Y.Z.' >&2; exit 1; }

  local lock_dir=${XDG_RUNTIME_DIR:-$HOME/.cache}/job-searcher network=${FIRECRAWL_NETWORK:-job-searcher-firecrawl-poc_default} web_port=${WEB_HOST_PORT:-4100}
  [[ $network =~ ^[A-Za-z0-9_.-]+$ ]] || { echo 'Nome da rede Docker inválido.' >&2; exit 1; }
  [[ $web_port =~ ^[0-9]{1,5}$ ]] && (( web_port > 0 && web_port <= 65535 )) || { echo 'Porta WEB_HOST_PORT inválida.' >&2; exit 1; }
  mkdir -p "$lock_dir"
  exec 9>"$lock_dir/install.lock"
  flock -n 9 || { echo 'Outra instalação está em andamento.' >&2; exit 1; }
  docker info >/dev/null
  docker network inspect "$network" >/dev/null || { echo "Rede Docker ausente: $network" >&2; exit 1; }
  while IFS= read -r volume; do
    [[ $volume != job-searcher_collector_data ]] || { echo 'Já existe um volume de dados do job-searcher.' >&2; exit 1; }
  done < <(docker volume ls --format '{{.Name}}')
  [[ -z $(docker ps -aq --filter label=com.docker.compose.project=job-searcher) ]] || { echo 'Já existem containers do job-searcher.' >&2; exit 1; }
  if [[ -n $(ss -H -ltn "sport = :$web_port") ]]; then
    printf 'A porta %s está ocupada. Informe WEB_HOST_PORT alternativo: ' "$web_port"
    read -r web_port || exit 1
    [[ $web_port =~ ^[0-9]{1,5}$ ]] && (( web_port > 0 && web_port <= 65535 )) || { echo 'Porta inválida.' >&2; exit 1; }
    [[ -z $(ss -H -ltn "sport = :$web_port") ]] || { echo "A porta $web_port também está ocupada." >&2; exit 1; }
  fi

  local bundle
  work=$(mktemp -d)
  trap 'rm -rf -- "$work"' EXIT
  bundle="$work/job-searcher-deploy.tar.gz"
  gh release view "$tag" --repo "$repo" --json tagName,isDraft,isPrerelease --jq 'select(.isDraft == false and .isPrerelease == false) | .tagName' | grep -Fxq "$tag" || { echo 'Release indisponível ou instável.' >&2; exit 1; }
  gh release download "$tag" --repo "$repo" --pattern job-searcher-deploy.tar.gz --dir "$work"
  local expected=(compose.yml update-homelab.sh version .env.example config/sources.yaml config/profiles.yaml)
  mapfile -t members < <(tar -tzf "$bundle" | LC_ALL=C sort)
  mapfile -t expected_sorted < <(printf '%s\n' "${expected[@]}" | LC_ALL=C sort)
  [[ "${members[*]}" == "${expected_sorted[*]}" ]] || { echo 'Pacote de deploy inválido.' >&2; exit 1; }
  while read -r mode _; do [[ $mode == -* ]] || { echo 'Pacote contém um link ou tipo de arquivo inválido.' >&2; exit 1; }; done < <(tar -tvzf "$bundle")
  tar -xzf "$bundle" -C "$work" "${expected[@]}"
  for file in "${expected[@]}"; do [[ -f $work/$file && ! -L $work/$file ]] || { echo 'Pacote de deploy inválido.' >&2; exit 1; }; done
  [[ $(cat "$work/version") == "$tag" ]] || { echo 'Versão do pacote incompatível com a release.' >&2; exit 1; }

  (cd "$work" && cp --parents "${expected[@]}" "$root/")
  chmod 755 "$root/config"
  chmod 644 "$root/config/"*.yaml
  chmod 755 "$root/update-homelab.sh"
  (umask 077; cp -n "$root/.env.example" "$root/.env")
  sed -i "s/^WEB_HOST_PORT=.*/WEB_HOST_PORT=$web_port/; s/^FIRECRAWL_NETWORK=.*/FIRECRAWL_NETWORK=$network/" "$root/.env"
  chmod 600 "$root/.env"
  mkdir -p "$root/.job-searcher/releases/$tag"
  cp "$root/compose.yml" "$root/.job-searcher/releases/$tag/compose.yml"
  export JOB_SEARCHER_VERSION=$tag
  local compose=(docker compose --project-directory "$root" --env-file "$root/.env" -f "$root/.job-searcher/releases/$tag/compose.yml")
  "${compose[@]}" config --quiet
  "${compose[@]}" pull web jobs-api collector
  "${compose[@]}" --profile ops run --rm -T --no-deps migrate
  "${compose[@]}" up -d --no-deps --wait jobs-api collector web
  printf '%s\n' "$tag" > "$root/.job-searcher/deployed-version"
  printf 'Instalação concluída: %s em %s.\n' "$tag" "$root"
}
main "$@"
