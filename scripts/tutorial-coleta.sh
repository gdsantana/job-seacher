#!/usr/bin/env bash
set -Eeuo pipefail
set +x

usage() {
  cat <<'EOF'
Uso: scripts/tutorial-coleta.sh [--source ID]... [--collect-only]

Configura e executa a coleta local do Job Searcher:
  1. instala as dependências Python e inicia o Firecrawl;
  2. cria data/local/config com as fontes escolhidas ativadas, se ainda não existir;
  3. valida, testa, inicializa o banco e executa a coleta;
  4. inicia agendador, API e dashboard, salvo com --collect-only.

Fontes aceitas: gupy, sesc_rs, prefeitura_poa (padrão: todas).
Um data/local/config/sources.yaml existente é preservado: sem --source, o script
usa as fontes já ativadas nele. Com --source, ativa apenas o que faltar e guarda
uma cópia do arquivo anterior.
--collect-only  configura e coleta uma vez, sem iniciar os serviços.
EOF
}

fail() {
  echo "$*" >&2
  exit 1
}

sources=()
collect_only=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --source)
      [[ $# -ge 2 && -n $2 ]] || fail 'Informe o ID da fonte após --source.'
      sources+=("$2")
      shift 2
      ;;
    --source=*)
      [[ -n ${1#*=} ]] || fail 'Informe o ID da fonte após --source=.'
      sources+=("${1#*=}")
      shift
      ;;
    --collect-only)
      collect_only=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opção inválida: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"
for file in pyproject.toml uv.lock deploy/firecrawl.compose.yaml config/sources.yaml config/profiles.yaml; do
  [[ -f $file ]] || fail "Arquivo ausente: $file"
done

missing=false
for command in uv docker curl python3; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "Comando ausente: $command" >&2
    missing=true
  fi
done
if [[ $missing == true ]]; then
  echo 'Instale as dependências do tutorial antes de continuar.' >&2
  exit 1
fi
docker info >/dev/null 2>&1 || fail 'Docker não está em execução.'
docker compose version >/dev/null 2>&1 || fail 'Docker Compose não está disponível.'

local_dir="$repo/data/local"
config_dir="$local_dir/config"
db="$local_dir/jobs.sqlite"
env_file="$local_dir/firecrawl.env"
log_dir="$local_dir/logs"
firecrawl_url="http://127.0.0.1:13002"
api_url="http://127.0.0.1:8000"
api_port=8000
mkdir -p "$config_dir" "$log_dir"

echo '==> Instalando dependências Python'
uv sync --frozen
[[ -x "$repo/.venv/bin/job-searcher" ]] || fail 'Executável do projeto não foi instalado em .venv/bin/job-searcher.'
job=("$repo/.venv/bin/job-searcher" --config "$config_dir" --db "$db")

echo '==> Preparando configuração local'
[[ -f "$config_dir/profiles.yaml" ]] || cp config/profiles.yaml "$config_dir/profiles.yaml"
selected_file="$local_dir/.fontes-selecionadas"
uv run --frozen python - config/sources.yaml "$config_dir/sources.yaml" ${sources[@]+"${sources[@]}"} >"$selected_file" <<'PY'
import copy
import shutil
import sys
import time
from pathlib import Path

import yaml

SUPPORTED = ("gupy", "sesc_rs", "prefeitura_poa")
template, path = Path(sys.argv[1]), Path(sys.argv[2])
requested = list(dict.fromkeys(sys.argv[3:]))
existing = path.is_file()


def load(file):
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        raise SystemExit(f"{file} inválido")
    return data, {
        item["id"]: item
        for item in data["sources"]
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }


data, available = load(path if existing else template)
original = copy.deepcopy(data)
unsupported = set(requested) - set(SUPPORTED)
if unsupported:
    raise SystemExit(
        "Fonte sem configuração pronta para coleta: " + ", ".join(sorted(unsupported))
    )
if existing and not requested:
    selected = [i for i in SUPPORTED if available.get(i, {}).get("enabled")]
    if not selected:
        raise SystemExit(f"Nenhuma fonte ativada em {path}. Use --source ID para ativar.")
else:
    selected = requested or list(SUPPORTED)
    for source_id in selected:
        if source_id not in available:
            item = load(template)[1].get(source_id)
            if item is None:
                raise SystemExit("Fonte não encontrada: " + source_id)
            data["sources"].append(item)
            available[source_id] = item
        available[source_id].update(enabled=True, structured=True)
    if not existing:
        for item in available.values():
            item["enabled"] = item["id"] in selected
    if "prefeitura_poa" in selected:
        for field, url in (
            (
                "notice_url",
                "https://prefeitura.poa.br/sites/default/files/usu_doc/sites/smap/EDITAL%20DE%20ABERTURA%20044-2026.pdf",
            ),
            (
                "schedule_url",
                "https://prefeitura.poa.br/sites/default/files/usu_doc/sites/smap/ANEXO%20%C3%9ANICO%20DO%20EDITAL%20DE%20RETIFICA%C3%87%C3%83O%20048-2026%20%E2%80%93%20CRONOGRAMA%20ESTIMADO%20DE%20EXECU%C3%87%C3%83O.pdf",
            ),
        ):
            if not available["prefeitura_poa"].get(field):
                available["prefeitura_poa"][field] = url
if existing and data == original:
    print(f"Mantido sem alterações: {path}", file=sys.stderr)
else:
    if existing:
        saved = path.with_name(f"sources.yaml.{time.strftime('%Y%m%d-%H%M%S')}.bak")
        shutil.copy2(path, saved)
        print(
            f"Fontes ativadas em {path}: {', '.join(selected)}. "
            f"As demais entradas foram mantidas; os comentários ficam só na cópia {saved}.",
            file=sys.stderr,
        )
    else:
        print(f"Criado: {path}", file=sys.stderr)
    path.write_text(
        yaml.safe_dump(
            data, allow_unicode=True, sort_keys=False, default_flow_style=False
        ),
        encoding="utf-8",
    )
print("\n".join(selected))
PY
sources=()
while IFS= read -r source; do
  sources+=("$source")
done <"$selected_file"
rm -f "$selected_file"

echo '==> Validando configuração'
"${job[@]}" config validate

firecrawl_ready() {
  curl -fsS --max-time 2 "$firecrawl_url/" -o /dev/null 2>/dev/null
}

wait_for_url() {
  local url=$1 attempts=${2:-90} index
  for ((index = 0; index < attempts; index++)); do
    if curl -fsS --max-time 2 "$url" -o /dev/null 2>/dev/null; then
      return 0
    fi
    sleep 2
  done
  return 1
}

echo '==> Garantindo Firecrawl local'
if firecrawl_ready; then
  echo "Firecrawl já está respondendo em $firecrawl_url."
else
  existing=$(docker ps -aq --filter label=com.docker.compose.project=job-searcher-firecrawl-poc)
  if [[ -z $existing ]]; then
    if [[ ! -s $env_file ]]; then
      (umask 077; printf 'POC_DB_PASSWORD=%s\n' "$(python3 -c 'import secrets; print(secrets.token_hex(24))')" > "$env_file")
    fi
    chmod 600 "$env_file"
    docker compose --env-file "$env_file" -f deploy/firecrawl.compose.yaml up -d
  else
    POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml start
  fi
  if ! wait_for_url "$firecrawl_url/" 90; then
    echo 'Firecrawl não respondeu. Verifique os logs:' >&2
    echo '  POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml logs --tail=100 api' >&2
    exit 1
  fi
fi

failures=0
for source in "${sources[@]}"; do
  echo "==> Testando fonte: $source"
  if ! "${job[@]}" sources test "$source"; then
    echo "Aviso: o teste de $source falhou; continuando." >&2
    failures=$((failures + 1))
  fi
done

echo '==> Inicializando banco local'
"${job[@]}" init-db

for source in "${sources[@]}"; do
  echo "==> Coletando fonte: $source"
  if ! "${job[@]}" sources run "$source"; then
    echo "Aviso: a coleta de $source falhou; continuando." >&2
    failures=$((failures + 1))
  fi
done
"${job[@]}" status

if [[ $failures -ne 0 ]]; then
  echo "Atenção: $failures etapa(s) de fonte falharam. Veja as mensagens acima e os logs em $log_dir." >&2
fi

if [[ $collect_only == true ]]; then
  echo "Coleta concluída. Banco: $db"
  echo "Para abrir o dashboard manualmente:"
  echo "  ${job[*]} api"
  echo "  cd frontend && npm run dev -- --host 127.0.0.1"
  exit 0
fi

for command in node npm; do
  command -v "$command" >/dev/null 2>&1 || fail "Comando ausente: $command (instale Node.js 24+ e npm para abrir o dashboard)."
done
if ! python3 - "$api_port" <<'PY'
import socket
import sys

sock = socket.socket()
try:
    sock.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    raise SystemExit(1)
finally:
    sock.close()
PY
then
  fail "A porta $api_port já está em uso. Pare o processo anterior e rode novamente."
fi
if [[ ! -d frontend/node_modules || frontend/package-lock.json -nt frontend/node_modules ]]; then
  echo '==> Instalando dependências do dashboard'
  (cd frontend && npm ci)
fi

collector_pid=
api_pid=
cleanup() {
  trap - EXIT INT TERM
  for pid in "$api_pid" "$collector_pid"; do
    if [[ -n $pid ]]; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT INT TERM

echo '==> Iniciando agendador e API'
env -u HERMES_URL -u HERMES_MODEL -u HERMES_KEY -u DISCORD_WEBHOOK_URL \
  "$repo/.venv/bin/job-searcher" --config "$config_dir" --db "$db" serve \
  >"$log_dir/collector.log" 2>&1 &
collector_pid=$!
sleep 1
if ! kill -0 "$collector_pid" 2>/dev/null; then
  cat "$log_dir/collector.log" >&2
  fail 'O agendador encerrou ao iniciar.'
fi
"$repo/.venv/bin/job-searcher" --config "$config_dir" --db "$db" api \
  --host 127.0.0.1 --port "$api_port" >"$log_dir/api.log" 2>&1 &
api_pid=$!
if ! wait_for_url "$api_url/api/v1/jobs" 30; then
  cat "$log_dir/api.log" >&2
  fail 'A API não respondeu em http://127.0.0.1:8000/api/v1/jobs.'
fi

echo "Banco: $db"
echo "Logs: $log_dir/api.log e $log_dir/collector.log"
echo 'Abra a URL exibida pelo Vite abaixo. Pressione Ctrl+C para encerrar.'
echo 'O Firecrawl continua ativo; para parar: POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml stop'
(cd "$repo/frontend" && npm run dev -- --host 127.0.0.1)
