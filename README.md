# Job Searcher

Encontre e acompanhe vagas em um dashboard local. O Firecrawl coleta as fontes, o Hermes interpreta os dados e o Discord pode receber alertas. As oportunidades são armazenadas em SQLite.

O projeto está em desenvolvimento: as fontes reais e os alertas precisam ser configurados e validados antes do uso. Veja o [estado e as pendências](docs/retomada.md).

## Instalação no homelab

É necessário ter Bash, Docker com Compose, GitHub CLI (`gh`) autenticado, `tar`, `flock` e `ss`. Inicie o Firecrawl e crie sua rede Docker primeiro, seguindo o [guia de implantação](docs/deploy.md). O instalador usa `~/job-searcher`, exige que o diretório esteja vazio e não substitui uma instalação existente.

Baixe o instalador público da última release estável e execute-o:

```sh
curl -fsSL https://github.com/gdsantana/job-seacher/releases/latest/download/install.sh -o /tmp/job-searcher-install.sh && bash /tmp/job-searcher-install.sh
```

O instalador da release atual baixa o pacote com `gh` e as imagens com Docker. As imagens no GHCR ainda exigem autenticação; faça login no registro conforme o [guia de implantação](docs/deploy.md). O instalador cria o arquivo de configuração e inicia os serviços. O dashboard fica disponível em `http://127.0.0.1:4100` na máquina instalada; para acesso por proxy ou outra máquina, consulte o guia. Para atualizar uma instalação existente, execute `cd ~/job-searcher && ./update-homelab.sh`.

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
