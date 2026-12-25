#!/usr/bin/env bash
set -Eeuo pipefail
set +x

work=
started=false
cleanup() {
  [[ -z $work ]] || rm -rf -- "$work"
  if [[ $started == true ]]; then
    echo 'Instalação interrompida; nenhum dado foi apagado. Corrija a causa e execute o mesmo comando para retomar.' >&2
  fi
}
trap cleanup EXIT

main() {
  for command in curl python3 tar docker flock ss; do
    command -v "$command" >/dev/null || { echo "Comando ausente: $command" >&2; exit 1; }
  done
  [[ $# -le 2 ]] || { echo 'Uso: bash install.sh [vX.Y.Z] [diretório]' >&2; exit 1; }

  local tag=${1:-} root=${2:-$HOME/job-searcher} repo=gdsantana/job-seacher
  [[ ! -L $root ]] || { echo 'O diretório não pode ser um link simbólico.' >&2; exit 1; }
  # O marcador só existe entre o início e a conclusão de uma instalação deste script.
  local marker=$root/.job-searcher/installing resuming=false pending
  if [[ -f $marker && ! -e $root/.job-searcher/deployed-version ]]; then
    resuming=true
  elif [[ -e $root ]]; then
    [[ -d $root && -z $(find "$root" -mindepth 1 -maxdepth 1 -print -quit) ]] || { echo "Escolha um diretório vazio. $root não foi alterado. Se ele sobrou de uma tentativa que falhou, veja \"Retomar uma instalação que falhou\" em docs/deploy.md." >&2; exit 1; }
  fi
  local release_url="https://api.github.com/repos/$repo/releases"
  [[ -z $tag ]] && tag=$(curl -fsSL "$release_url/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')
  [[ $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || { echo 'Informe uma tag estável no formato vX.Y.Z.' >&2; exit 1; }

  local saved_network='' saved_port=''
  if [[ $resuming == true ]]; then
    pending=$(cat "$marker")
    [[ $(printf '%s\n' "$pending" "$tag" | sort -V | tail -n 1) == "$tag" ]] || { echo "Há uma instalação incompleta da $pending em $root. Retome com essa versão ou uma mais nova." >&2; exit 1; }
    echo "Retomando a instalação incompleta em $root."
    if [[ -f $root/.env ]]; then
      saved_network=$(sed -n 's/^FIRECRAWL_NETWORK=//p' "$root/.env")
      saved_port=$(sed -n 's/^WEB_HOST_PORT=//p' "$root/.env")
    fi
  fi
  local lock_dir=${XDG_RUNTIME_DIR:-$HOME/.cache}/job-searcher network=${FIRECRAWL_NETWORK:-${saved_network:-job-searcher-firecrawl-poc_default}} web_port=${WEB_HOST_PORT:-${saved_port:-4100}}
  [[ $network =~ ^[A-Za-z0-9_.-]+$ ]] || { echo 'Nome da rede Docker inválido.' >&2; exit 1; }
  [[ $web_port =~ ^[0-9]{1,5}$ ]] && (( web_port > 0 && web_port <= 65535 )) || { echo 'Porta WEB_HOST_PORT inválida.' >&2; exit 1; }
  mkdir -p "$lock_dir"
  exec 9>"$lock_dir/install.lock"
  flock -n 9 || { echo 'Outra instalação está em andamento.' >&2; exit 1; }
  docker info >/dev/null
  local containers
  containers=$(docker ps -aq --filter label=com.docker.compose.project=job-searcher)
  if [[ $resuming != true ]]; then
    while IFS= read -r volume; do
      [[ $volume != job-searcher_collector_data ]] || { echo 'Já existe um volume de dados do job-searcher; ele não foi alterado. Veja "Retomar uma instalação que falhou" em docs/deploy.md.' >&2; exit 1; }
    done < <(docker volume ls --format '{{.Name}}')
    [[ -z $containers ]] || { echo 'Já existem containers do job-searcher; eles não foram alterados. Veja "Retomar uma instalação que falhou" em docs/deploy.md.' >&2; exit 1; }
  fi
  # Ao retomar, a porta pode estar em uso pelo próprio container web.
  if [[ -z $containers && -n $(ss -H -ltn "sport = :$web_port") ]]; then
    printf 'A porta %s está ocupada. Informe WEB_HOST_PORT alternativo: ' "$web_port"
    read -r web_port || exit 1
    [[ $web_port =~ ^[0-9]{1,5}$ ]] && (( web_port > 0 && web_port <= 65535 )) || { echo 'Porta inválida.' >&2; exit 1; }
    [[ -z $(ss -H -ltn "sport = :$web_port") ]] || { echo "A porta $web_port também está ocupada." >&2; exit 1; }
  fi

  local bundle
  work=$(mktemp -d)
  bundle="$work/job-searcher-deploy.tar.gz"
  curl -fsSL "$release_url/tags/$tag" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["tag_name"] == sys.argv[1] and not r["draft"] and not r["prerelease"]' "$tag" || { echo 'Release indisponível ou instável.' >&2; exit 1; }
  curl -fsSL "https://github.com/$repo/releases/download/$tag/job-searcher-deploy.tar.gz" -o "$bundle"
  local expected=(compose.yml update-homelab.sh version .env.example config/sources.yaml config/profiles.yaml)
  mapfile -t members < <(tar -tzf "$bundle" | LC_ALL=C sort)
  mapfile -t expected_sorted < <(printf '%s\n' "${expected[@]}" | LC_ALL=C sort)
  [[ "${members[*]}" == "${expected_sorted[*]}" ]] || { echo 'Pacote de deploy inválido.' >&2; exit 1; }
  while read -r mode _; do [[ $mode == -* ]] || { echo 'Pacote contém um link ou tipo de arquivo inválido.' >&2; exit 1; }; done < <(tar -tvzf "$bundle")
  tar -xzf "$bundle" -C "$work" "${expected[@]}"
  for file in "${expected[@]}"; do [[ -f $work/$file && ! -L $work/$file ]] || { echo 'Pacote de deploy inválido.' >&2; exit 1; }; done
  [[ $(cat "$work/version") == "$tag" ]] || { echo 'Versão do pacote incompatível com a release.' >&2; exit 1; }

  # Baixa as imagens antes de criar qualquer arquivo ou serviço.
  export JOB_SEARCHER_VERSION=$tag
  if ! docker compose --project-directory "$work" --env-file "$work/.env.example" -f "$work/compose.yml" pull web jobs-api collector; then
    echo 'Não foi possível baixar as imagens; nenhum arquivo ou serviço foi criado nesta execução. Faça login com "docker login ghcr.io", usando um token com read:packages, e execute o mesmo comando.' >&2
    exit 1
  fi

  started=true
  local firecrawl_dir=$HOME/firecrawl-job-searcher
  local firecrawl_marker=$firecrawl_dir/.installing
  if [[ $network == job-searcher-firecrawl-poc_default && -f $firecrawl_marker ]] || ! docker network inspect "$network" >/dev/null 2>&1; then
    [[ $network == job-searcher-firecrawl-poc_default ]] || { echo "Rede Docker ausente: $network" >&2; exit 1; }
    [[ -f $firecrawl_marker || ( ! -e $firecrawl_dir && ! -L $firecrawl_dir ) ]] || { echo "Rede ausente e diretório já existe: $firecrawl_dir. Verifique o Firecrawl antes de continuar." >&2; exit 1; }
    curl -fsSL "https://raw.githubusercontent.com/$repo/$tag/deploy/firecrawl.compose.yaml" -o "$work/firecrawl.compose.yaml"
    # Ao retomar, a senha já gerada é mantida: o PostgreSQL pode tê-la gravado.
    (umask 077; mkdir -p "$firecrawl_dir"; touch "$firecrawl_marker"; cp "$work/firecrawl.compose.yaml" "$firecrawl_dir/firecrawl.compose.yaml"; [[ -s $firecrawl_dir/.env ]] || python3 -c 'import secrets; print("POC_DB_PASSWORD=" + secrets.token_hex(24))' > "$firecrawl_dir/.env")
    docker compose --project-name job-searcher-firecrawl-poc --env-file "$firecrawl_dir/.env" -f "$firecrawl_dir/firecrawl.compose.yaml" up -d
    rm -f "$firecrawl_marker"
  fi

  mkdir -p "$root/.job-searcher"
  root=$(cd "$root" && pwd)
  printf '%s\n' "$tag" > "$root/.job-searcher/installing"
  for file in "${expected[@]}"; do
    [[ $file == config/* && -e $root/$file ]] || (cd "$work" && cp --parents "$file" "$root/")
  done
  chmod 755 "$root/config"
  chmod 644 "$root/config/"*.yaml
  chmod 755 "$root/update-homelab.sh"
  if grep -Fq -- '--backup)' "$root/update-homelab.sh"; then
    # shellcheck disable=SC2016 # expandido ao executar o atalho
    printf '%s\n' '#!/usr/bin/env bash' 'exec "$(dirname "${BASH_SOURCE[0]}")/update-homelab.sh" --backup' > "$root/backup-homelab.sh"
    chmod 755 "$root/backup-homelab.sh"
  fi
  [[ -e $root/.env ]] || (umask 077; cp "$root/.env.example" "$root/.env")
  sed -i "s/^WEB_HOST_PORT=.*/WEB_HOST_PORT=$web_port/; s/^FIRECRAWL_NETWORK=.*/FIRECRAWL_NETWORK=$network/" "$root/.env"
  chmod 600 "$root/.env"
  mkdir -p "$root/.job-searcher/releases/$tag"
  cp "$root/compose.yml" "$root/.job-searcher/releases/$tag/compose.yml"
  local compose=(docker compose --project-directory "$root" --env-file "$root/.env" -f "$root/.job-searcher/releases/$tag/compose.yml")
  "${compose[@]}" config --quiet
  [[ -z $containers ]] || "${compose[@]}" stop collector jobs-api web
  "${compose[@]}" --profile ops run --rm -T --no-deps migrate
  "${compose[@]}" up -d --no-deps --wait jobs-api collector web
  printf '%s\n' "$tag" > "$root/.job-searcher/deployed-version"
  rm -f "$root/.job-searcher/installing"
  started=false
  printf 'Instalação concluída: %s em %s.\n' "$tag" "$root"
}
main "$@"
