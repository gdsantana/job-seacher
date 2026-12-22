# Publicação e instalação no homelab

No repositório público `gdsantana/job-seacher`, as regras da `main` exigem PR e restringem a atualização ao proprietário. O Release Please usa `pull-requests: write` para abrir ou atualizar uma PR de release em outra branch. O proprietário revisa e faz o merge.

Após uma release estável ser publicada, o workflow testa os projetos, publica `job-searcher-backend` e `job-searcher-web` no GHCR para `linux/amd64` e `linux/arm64`, anexa `install.sh` e, por último, `job-searcher-deploy.tar.gz`. Se a execução falhar antes de anexar o bundle, use `workflow_dispatch` com a tag estável correspondente. O workflow recusa tags instáveis e não substitui um bundle já publicado.

## Primeira instalação

O instalador usa `curl` para obter a release e Docker Compose para baixar e iniciar o Firecrawl e o Job Searcher. Requer Bash, Python 3, `curl`, `tar`, `flock`, `ss` e Docker com Compose. As imagens do Job Searcher no GHCR são privadas: crie um token com `read:packages` e faça login sem colocá-lo no histórico do shell:

```sh
docker login ghcr.io -u gdsantana
```

Informe o token quando solicitado. Depois, instale a última release:

```sh
curl -fsSL https://github.com/gdsantana/job-seacher/releases/latest/download/install.sh -o /tmp/job-searcher-install.sh && bash /tmp/job-searcher-install.sh
```

O instalador sem `gh` estará disponível na próxima release que contenha estas alterações; a release `v0.1.0` ainda exige `gh`. Para selecionar uma versão, passe sua tag ao script baixado. O instalador exige um diretório de destino vazio e ausência de volume ou containers prévios do projeto `job-searcher`.

Se a rede padrão do Firecrawl não existir, ele cria `~/firecrawl-job-searcher`, gera uma senha em `.env` com acesso restrito e inicia o Firecrawl. Se o diretório já existir sem a rede, interrompe para preservar a instalação existente. Guarde a senha e use a mesma ao recriar a instância com seu banco. Uma rede Firecrawl existente é reutilizada; uma rede personalizada precisa existir antes da instalação. O SQLite fica no volume `job-searcher_collector_data`. Hermes, Discord e fontes reais ficam desligados até configuração e validação.

O Compose publica a porta web em `127.0.0.1:4100` por padrão. Se o proxy estiver em outro LXC, defina `WEB_BIND_ADDRESS` no `~/job-searcher/.env` como o IP privado da VM e limite o firewall para aceitar essa porta apenas do proxy. Recrie o serviço web após a alteração. Encaminhe todo o tráfego para a porta web. O Nginx do container já encaminha `/api/` para a API interna. Confirme a rota e a autenticação antes de habilitar o acesso aos usuários.

## Atualização, logs e recuperação

Após revisar a release, no diretório instalado rode `./update-homelab.sh`. Sem argumento ele escolhe a última release estável. Para escolher uma versão, passe a tag. O script mostra o alvo e pede confirmação, valida a configuração, cria e verifica um backup SQLite antes da migração e informa a localização do backup. Ele exige `curl`, Docker Compose, `flock`, `sha256sum`, `tar` e Python 3.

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
