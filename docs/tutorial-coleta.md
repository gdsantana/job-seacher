# Tutorial: rodar o projeto e coletar as fontes localmente

[Índice](../README.md) · [Firecrawl](firecrawl.md) · [Ingestão](ingestao.md) · [Dashboard](dashboard.md) · [Retomada](retomada.md)

## Atalho automático

Para configurar e executar a coleta local de uma vez, use o script:

```sh
bash scripts/tutorial-coleta.sh
```

Ele instala as dependências Python, inicia o Firecrawl, cria `data/local/config` com Gupy, Sesc e Prefeitura estruturada ativadas, se ainda não existir, valida e testa as fontes, cria o banco `data/local/jobs.sqlite`, executa a coleta e inicia agendador, API e dashboard. Pressione `Ctrl+C` para encerrar os processos locais; o Firecrawl continua ativo.

Opções:

```sh
bash scripts/tutorial-coleta.sh --collect-only
bash scripts/tutorial-coleta.sh --source gupy --source sesc_rs
```

Se `data/local/config/sources.yaml` já existir, suas edições são preservadas. Sem `--source`, o script usa as fontes já ativadas no arquivo e não o altera. Com `--source`, ativa apenas o que faltar, mantém as demais entradas e guarda uma cópia `.bak`, onde ficam os comentários, que a regravação remove. Para recomeçar do modelo distribuído, renomeie o arquivo.

O script não instala `uv` nem Docker, não configura Hermes/Discord e exige que as fontes escolhidas tenham configuração pronta (`gupy`, `sesc_rs` e `prefeitura_poa`).

## Pré-requisitos

- Python 3.12+ e `uv`
- Docker com Docker Compose
- Internet (o Firecrawl acessa os portais)
- Opcional: Node.js 24+ e npm, para o dashboard
- Opcional: Tesseract com português, para OCR de PDFs digitalizados

No macOS:

```sh
brew install uv
# Opcional:
brew install tesseract tesseract-lang
```

## 1. Preparar o projeto

```sh
cd ~/job-seacher
uv sync --frozen
uv run --frozen job-searcher config validate
```

## 2. Subir o Firecrawl

```sh
export POC_DB_PASSWORD="$(openssl rand -hex 24)"
docker compose -f deploy/firecrawl.compose.yaml up -d
curl -fsS --retry 20 --retry-all-errors --retry-delay 3 http://127.0.0.1:13002/ -o /dev/null
```

Guarde a senha gerada. O Firecrawl fica em `http://127.0.0.1:13002`.

Para consultar os containers:

```sh
docker compose -f deploy/firecrawl.compose.yaml ps
```

## 3. Ativar as fontes

As fontes reais vêm desativadas. Crie uma configuração local separada:

```sh
mkdir -p data/local/config
cp config/sources.yaml config/profiles.yaml data/local/config/
```

Edite `data/local/config/sources.yaml` e mude `enabled: false` para `enabled: true` nas fontes desejadas.

Fontes já configuradas para usar diretamente:

- `gupy`: coleta estruturada da Gupy
- `sesc_rs`: coleta estruturada do Sesc RS

As demais (`vila_nova`, `upa_operadora_2`, etc.) estão como placeholders, com `adapter: null`. Não é possível ativá-las sem configurar URL e adaptador antes.

### Opcional: incluir a Prefeitura de Porto Alegre no modo estruturado

Substitua a entrada `prefeitura_poa` em `data/local/config/sources.yaml` por:

```yaml
  - id: prefeitura_poa
    name: Prefeitura de Porto Alegre — concursos em andamento
    enabled: true
    listing_url: https://prefeitura.poa.br/smap/concursos-em-andamento
    adapter: firecrawl
    allowed_domains: [prefeitura.poa.br, www.prefeitura.poa.br]
    link_selector: 'a[href*="/sites/"][href*="abertura" i][href$=".pdf" i]'
    interval_minutes: 120
    ocr: auto
    structured: true
    notice_url: "https://prefeitura.poa.br/sites/default/files/usu_doc/sites/smap/EDITAL%20DE%20ABERTURA%20044-2026.pdf"
    schedule_url: "https://prefeitura.poa.br/sites/default/files/usu_doc/sites/smap/ANEXO%20%C3%9ANICO%20DO%20EDITAL%20DE%20RETIFICA%C3%87%C3%83O%20048-2026%20%E2%80%93%20CRONOGRAMA%20ESTIMADO%20DE%20EXECU%C3%87%C3%83O.pdf"
```

Esse exemplo usa o processo público CP 871, que já está encerrado, mas serve para validar a coleta.

Ajuste também `data/local/config/profiles.yaml` se quiser captar outros cargos ou cidades. O perfil distribuído é o de odontologia.

## 4. Validar e testar as fontes

```sh
uv run --frozen job-searcher --config data/local/config config validate
uv run --frozen job-searcher --config data/local/config sources test gupy
uv run --frozen job-searcher --config data/local/config sources test sesc_rs
```

Se ativou a Prefeitura estruturada:

```sh
uv run --frozen job-searcher --config data/local/config sources test prefeitura_poa
```

O comando `sources test` acessa a rede, mas não grava vagas no banco.

## 5. Criar o banco e rodar a coleta

```sh
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite init-db
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite sources run gupy
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite sources run sesc_rs
```

Se ativou a Prefeitura:

```sh
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite sources run prefeitura_poa
```

Confira o resultado:

```sh
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite status
```

Cada `sources run` imprime contadores como `inserted`, `updated`, `unchanged` e `skipped`.

Se `inserted` for zero, pode ser que não haja vagas correspondentes aos termos e cidades do perfil naquele momento. Ajuste `data/local/config/profiles.yaml` e rode novamente.

## 6. Rodar a coleta contínua (opcional)

Para o agendador coletar periodicamente conforme `interval_minutes`:

```sh
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite serve
```

Use apenas uma instância do `serve` por banco. Para a primeira validação, os ciclos manuais com `sources run` já bastam.

## 7. Abrir o dashboard

Em um terminal, suba a API:

```sh
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite api
```

Em outro terminal:

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Abra a URL exibida pelo Vite, normalmente `http://127.0.0.1:5173`. A API fica em `http://127.0.0.1:8000`.

Para conferir direto a API:

```sh
curl -s http://127.0.0.1:8000/api/v1/jobs
```

## 8. Hermes e Discord (opcional)

As fontes estruturadas (`gupy`, `sesc_rs` e `prefeitura_poa` com `structured: true`) gravam direto no banco e aparecem no dashboard sem Hermes.

Fontes documentais, como `prefeitura_poa` sem `structured: true`, precisam do Hermes para a etapa de análise. Sem ele, o Firecrawl baixa e extrai os documentos, mas as tarefas ficam pendentes em `analyze` e nenhuma vaga é criada.

Para habilitar Hermes e Discord:

```sh
export HERMES_URL="http://ENDERECO_DO_HERMES"
export HERMES_MODEL="MODELO"
export HERMES_KEY="CHAVE"
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
```

Mantenha esses valores fora do Git. Não envie páginas reais ao Hermes antes de validar o isolamento do perfil no CT 106.

## Comandos úteis

Recriar o banco local do zero:

```sh
rm -f data/local/jobs.sqlite
uv run --frozen job-searcher --config data/local/config --db data/local/jobs.sqlite init-db
```

Parar o Firecrawl:

```sh
POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml stop
```

Voltar a iniciar o Firecrawl sem recriar o banco:

```sh
POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml start
```

## Problemas comuns

- `Fonte desativada`: confira `enabled: true` em `data/local/config/sources.yaml` e use `--config data/local/config`.
- `Fonte desconhecida ou sem configuração`: a fonte está sem `adapter` ou `listing_url`.
- `config validate` falhando: confira URLs HTTPS, domínios em `allowed_domains` e os campos `notice_url` e `schedule_url` distintos.
- Dashboard vazio: confira `status`, os termos e cidades do perfil e rode `sources run` novamente.
- Erro de conexão com Firecrawl: confirme `http://127.0.0.1:13002` com o `curl` do passo 2.

## Documentação relacionada

- [Operar o Firecrawl](firecrawl.md)
- [Ingestão e recomendações](ingestao.md)
- [Dashboard de oportunidades](dashboard.md)
- [Retomada do MVP](retomada.md)
