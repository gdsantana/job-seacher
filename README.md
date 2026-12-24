# Job Searcher

Encontre e acompanhe vagas em um dashboard local. O Firecrawl coleta as fontes, o Hermes interpreta os dados e o Discord pode receber alertas. As oportunidades são armazenadas em SQLite.

O projeto está em desenvolvimento: as fontes reais e os alertas precisam ser configurados e validados antes do uso. Veja o [estado e as pendências](docs/retomada.md).

## Instalação no homelab

É necessário ter Bash, Docker com Compose, `curl`, Python 3, `tar`, `flock` e `ss`. Faça login no GHCR para acessar as imagens privadas, conforme o [guia de implantação](docs/deploy.md). O instalador usa `~/job-searcher`, exige que o diretório esteja vazio e não substitui uma instalação existente. Se uma instalação falhar no meio, veja [como retomar](docs/deploy.md#retomar-uma-instalação-que-falhou).

Baixe o instalador público da última release estável e execute-o:

```sh
curl -fsSL https://github.com/gdsantana/job-seacher/releases/latest/download/install.sh -o /tmp/job-searcher-install.sh && bash /tmp/job-searcher-install.sh
```

O instalador baixa o pacote com `curl`, instala o Firecrawl quando necessário e usa Docker para baixar e iniciar as imagens. Ele preserva uma rede Firecrawl existente e cria o arquivo de configuração. Desde a `v0.2.0`, a instalação e a atualização não usam `gh`. O dashboard fica disponível em `http://127.0.0.1:4100` na máquina instalada; para acesso por proxy ou outra máquina, consulte o guia. Para atualizar uma instalação existente, execute `cd ~/job-searcher && ./update-homelab.sh`. O [backup diário](docs/deploy.md#backup-diário) precisa ser agendado por você.

## Desenvolvimento

Com Python 3.12 ou superior e [uv](https://docs.astral.sh/uv/):

```sh
uv sync --frozen
uv run job-searcher config validate
uv run job-searcher status
uv run pytest -q
```

O OCR requer Tesseract com o idioma português. Para executar o dashboard localmente, consulte o [guia do dashboard](docs/dashboard.md).

## Documentação

- [Implantação, atualização e recuperação](docs/deploy.md)
- [Fontes e perfis](docs/fontes-e-perfis.md)
- [Ingestão e recomendações](docs/ingestao.md)
- [Arquitetura](docs/arquitetura.md)
- [Estado do projeto e próximos passos](docs/retomada.md)

Distribuído sob a [licença MIT](LICENSE).
