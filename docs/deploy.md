# Publicação e instalação no homelab

No repositório privado `gdsantana/job-seacher`, a regra [main-owner-only](https://github.com/gdsantana/job-seacher/settings/rules/30070488) permite que apenas `gdsantana` atualize a `main` por push ou merge. O Release Please usa `pull-requests: write` para abrir ou atualizar uma PR de release em outra branch. O proprietário revisa e faz o merge. O commit que ativa esse workflow inclui `Release-As: 0.1.0` para a primeira versão.

Após uma release estável ser publicada, o workflow testa os projetos, publica `job-searcher-backend` e `job-searcher-web` no GHCR para `linux/amd64` e `linux/arm64`, anexa `install.sh` e, por último, `job-searcher-deploy.tar.gz`. Se a execução falhar antes de anexar o bundle, use `workflow_dispatch` com a tag estável correspondente. O workflow recusa tags instáveis e não substitui um bundle já publicado.

## Primeira instalação

O Firecrawl é independente do Job Searcher e precisa estar iniciado antes dele. Na VM, autentique o GitHub CLI com leitura do repositório privado e `read:packages`. Faça login no GHCR antes de baixar arquivos ou imagens privadas.

```sh
gh auth login --hostname github.com --web --scopes repo,read:packages
gh auth token | docker login ghcr.io -u "$(gh api user --jq .login)" --password-stdin
```

O token não aparece nos argumentos do processo nem no histórico do shell. Use um diretório Firecrawl novo e privado para obter o Compose da mesma release, sem clonar o repositório. Substitua `TAG` pela tag estável desejada.

```sh
mkdir -m 700 ~/firecrawl-job-searcher
cd ~/firecrawl-job-searcher
gh api 'repos/gdsantana/job-seacher/contents/deploy/firecrawl.compose.yaml?ref=TAG' --jq .content | base64 -d > firecrawl.compose.yaml
umask 077
test ! -e .env || { echo '.env já existe; preserve a senha atual.' >&2; exit 1; }
printf 'POC_DB_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env
docker compose --project-name job-searcher-firecrawl-poc --env-file .env -f firecrawl.compose.yaml up -d
```

Guarde a senha do Firecrawl separadamente da senha do GHCR. Use a mesma senha ao recriar a instância com seu banco existente. O projeto Compose explícito mantém a rede esperada pelo Job Searcher, `job-searcher-firecrawl-poc_default`. Não publique a porta da API além de loopback.

Com `gh` e Docker já autenticados, baixe e execute o instalador.

```sh
install_dir=$(mktemp -d)
gh release download TAG --repo gdsantana/job-seacher --pattern install.sh --dir "$install_dir"
bash "$install_dir/install.sh" TAG
rm -rf "$install_dir"
```

O instalador exige Bash, Docker Compose, `gh`, `ss`, `flock` e `tar`, além de diretório de destino vazio, rede externa do Firecrawl existente e ausência de volume ou containers prévios com o projeto `job-searcher`. Ele cria `.env` com permissão restrita a partir de `.env.example` e pede outra porta se a padrão estiver ocupada. O volume `job-searcher_collector_data` guarda o SQLite. Hermes, Discord e fontes reais ficam desligados até revisão e configuração deliberada.

O Compose publica a porta web em `127.0.0.1:4100` por padrão. Se o proxy estiver em outro LXC, defina `WEB_BIND_ADDRESS` no `~/job-searcher/.env` como o IP privado da VM e limite o firewall para aceitar essa porta apenas do proxy. Recrie o serviço web após a alteração. Encaminhe todo o tráfego para a porta web. O Nginx do container já encaminha `/api/` para a API interna. Confirme a rota e a autenticação antes de habilitar o acesso aos usuários.

## Atualização, logs e recuperação

Após revisar a release, no diretório instalado rode `./update-homelab.sh`. Sem argumento ele escolhe a última release estável. Para escolher uma versão, passe a tag. O script mostra o alvo e pede confirmação, valida a configuração, cria e verifica um backup SQLite antes da migração e informa a localização do backup. Ele exige `gh`, Docker Compose, `flock`, `sha256sum`, `tar` e Python 3.

Para acompanhar os serviços, rode:

```sh
cd ~/job-searcher
export JOB_SEARCHER_VERSION="$(cat .job-searcher/deployed-version)"
docker compose --project-directory "$PWD" --env-file .env -f ".job-searcher/releases/$JOB_SEARCHER_VERSION/compose.yml" logs -f
```

Para recriar apenas o serviço web após definir `WEB_BIND_ADDRESS` no `.env`, use o mesmo comando Compose com `up -d --force-recreate web` no lugar de `logs -f`.

O backup padrão fica em `~/job-searcher-backups`. Preserve também `~/job-searcher/.env`, os YAML em `config/` e os arquivos de release em `.job-searcher/`. Em falha, consulte os logs e o backup indicado pelo atualizador. Restaure uma cópia verificada do banco e valide a versão do schema antes de retomar os serviços. Não faça rollback de imagem ou migração às cegas.

## Ensaios locais

Em ambiente Docker local, Nginx, API e collector ficaram saudáveis. As quatro vagas permaneceram após reiniciar. O ensaio de instalação `v0.1.0` e atualização `v0.1.1` usou imagens locais e downloads simulados, sem acessar o GitHub. O checksum do backup e `PRAGMA integrity_check` foram conferidos. Os dois registros existentes, `.env` e os YAML de configuração foram preservados. Nenhum arquivo ou serviço da VM foi alterado. Esses ensaios não validam publicação, GHCR, proxy remoto ou instalação no homelab.
