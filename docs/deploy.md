# Publicação e instalação no homelab

No repositório público `gdsantana/job-seacher`, as regras da `main` exigem PR e restringem a atualização ao proprietário. O Release Please usa `pull-requests: write` para abrir ou atualizar uma PR de release em outra branch. O proprietário revisa e faz o merge.

Após uma release estável ser publicada, o workflow testa os projetos, publica `job-searcher-backend` e `job-searcher-web` no GHCR para `linux/amd64` e `linux/arm64`, anexa `install.sh` e, por último, `job-searcher-deploy.tar.gz`. Se a execução falhar antes de anexar o bundle, use `workflow_dispatch` com a tag estável correspondente. O workflow recusa tags instáveis e não substitui um bundle já publicado.

O workflow `CI` roda em cada PR e em cada push na `main`: lint, formatação, testes Python com OCR, testes e build do frontend, validação dos arquivos Compose e `shellcheck`. PRs abertas com o `GITHUB_TOKEN`, como as do Release Please, não disparam workflows. O conteúdo delas já passou pela CI ao entrar na `main`, exceto a mudança de versão e changelog. Para rodar a CI nessas PRs, feche e reabra a PR manualmente. Isso é obrigatório se a regra da `main` passar a exigir a CI.

## Primeira instalação

O instalador usa `curl` para obter a release e Docker Compose para baixar e iniciar o Firecrawl e o Job Searcher. Requer Bash, Python 3, `curl`, `tar`, `flock`, `ss` e Docker com Compose. As imagens do Job Searcher no GHCR são privadas: crie um token com `read:packages` e faça login sem colocá-lo no histórico do shell:

```sh
docker login ghcr.io -u gdsantana
```

Informe o token quando solicitado. Depois, instale a última release:

```sh
curl -fsSL https://github.com/gdsantana/job-seacher/releases/latest/download/install.sh -o /tmp/job-searcher-install.sh && bash /tmp/job-searcher-install.sh
```

A última release publicada é a `v0.2.0`, com `install.sh` e `job-searcher-deploy.tar.gz` anexados. Ela não usa `gh`; só a `v0.1.0` exigia. Para selecionar uma versão, passe sua tag ao script baixado. O instalador exige um diretório de destino vazio e ausência de volume ou containers prévios do projeto `job-searcher`.

Se a rede padrão do Firecrawl não existir, ele cria `~/firecrawl-job-searcher`, gera uma senha em `.env` com acesso restrito e inicia o Firecrawl. Se o diretório já existir sem a rede, interrompe para preservar a instalação existente. Guarde a senha e use a mesma ao recriar a instância com seu banco. Uma rede Firecrawl existente é reutilizada; uma rede personalizada precisa existir antes da instalação. O SQLite fica no volume `job-searcher_collector_data`. Hermes, Discord e fontes reais ficam desligados até configuração e validação.

O tempo de espera do Hermes é de 180 segundos. Para alterá-lo, defina `HERMES_TIMEOUT` no `.env` com um inteiro de 30 a 240. Vazio ou ausente mantém o padrão.

O Compose publica a porta web em `127.0.0.1:4100` por padrão. Se o proxy estiver em outro LXC, conclua antes a [lista de isolamento](#isolamento-antes-do-uso-real), defina `WEB_BIND_ADDRESS` no `~/job-searcher/.env` como o IP privado da VM e limite o firewall para aceitar essa porta apenas do proxy. Recrie o serviço web após a alteração. Encaminhe todo o tráfego para a porta web. O Nginx do container já encaminha `/api/` para a API interna. Confirme a rota e a autenticação antes de habilitar o acesso aos usuários.

### Retomar uma instalação que falhou

Esta seção vale para as releases posteriores à `v0.2.0`. O instalador baixa as imagens antes de criar arquivos ou serviços. Se o GHCR recusar o acesso, faça `docker login ghcr.io` e repita o comando.

Se a falha ocorrer depois, corrija a causa e repita o mesmo comando. O arquivo `.job-searcher/installing` marca a instalação incompleta. Ao retomar, o instalador mantém o volume, o `.env`, os YAML em `config/` e a senha do Firecrawl já gerada. Ele nunca apaga dados. A retomada aceita a mesma versão ou uma mais nova.

As sobras de uma tentativa com o instalador `v0.1.0` ou `v0.2.0` não têm esse marcador, e o instalador novo as recusa. Confira se a instalação realmente não terminou, isto é, se `~/job-searcher/.job-searcher/deployed-version` não existe:

- Sem o volume `job-searcher_collector_data` em `docker volume ls`, mova o diretório para outro nome e instale de novo.
- Com o volume, faça login no GHCR e execute `./update-homelab.sh` no diretório: ele guarda uma cópia do banco, migra e inicia os serviços. Se a cópia falhar porque o banco não existe, confira o conteúdo com `docker run --rm -v job-searcher_collector_data:/dados:ro alpine ls -la /dados`. Só se não houver `jobs.sqlite`, remova você mesmo os containers do projeto e o volume, mova o diretório e instale de novo.

### Recursos e saúde

O coletor é limitado a 2 CPUs e 2 GB, a API a 1 CPU e 256 MB e o web a 0,5 CPU e 128 MB. Os logs de cada serviço ficam em até três arquivos de 10 MB. O Docker recusa um limite maior que o número de CPUs da VM: com uma CPU, defina `COLLECTOR_CPUS=1` no `.env` antes de instalar ou atualizar. Os limites da API e do web são estimativas. Confira com `docker stats` e procure reinícios.

O coletor fica `healthy` quando `job-searcher health` confirma que o agendador avançou recentemente. O comando vem na mesma versão da imagem que o Compose usa, portanto atualizar as duas partes pelo script é seguro. Não use o Compose novo com uma imagem antiga. O Docker apenas marca o container como `unhealthy`; ele não o reinicia.

## Atualização, logs e recuperação

Após revisar a release, no diretório instalado rode `./update-homelab.sh`. Sem argumento ele escolhe a última release estável. Para escolher uma versão, passe a tag. O script mostra o alvo e pede confirmação, valida a configuração, cria e verifica um backup SQLite antes da migração e informa a localização do backup. Se algo falhar depois de parar os serviços e antes da migração, ele religa os containers da versão anterior que estavam em execução. Se a falha ocorrer a partir da migração, os serviços ficam como estão para conferência. Ele exige `curl`, Docker Compose, `flock`, `sha256sum`, `tar` e Python 3.

Para acompanhar os serviços, rode:

```sh
cd ~/job-searcher
export JOB_SEARCHER_VERSION="$(cat .job-searcher/deployed-version)"
docker compose --project-directory "$PWD" --env-file .env -f ".job-searcher/releases/$JOB_SEARCHER_VERSION/compose.yml" logs -f
```

Para recriar apenas o serviço web após definir `WEB_BIND_ADDRESS` no `.env`, use o mesmo comando Compose com `up -d --force-recreate web` no lugar de `logs -f`.

O backup padrão fica em `~/job-searcher-backups`. Preserve também `~/job-searcher/.env`, os YAML em `config/` e os arquivos de release em `.job-searcher/`. Em falha, consulte os logs e o backup indicado pelo atualizador. Não faça rollback de imagem ou migração às cegas.

### Atualizar o próprio script

Os scripts das versões `v0.1.0` e `v0.2.0` continuam atualizando as imagens, mas não se atualizam: ficam sem o backup diário e sem a religação após falha. Em uma instalação dessas versões, depois de publicada uma release posterior à `v0.2.0`, substitua o script uma vez e rode a atualização:

```sh
cd ~/job-searcher
curl -fsSL https://github.com/gdsantana/job-seacher/releases/latest/download/job-searcher-deploy.tar.gz | tar -xzf - update-homelab.sh
./update-homelab.sh
```

O `tar` extrai apenas `update-homelab.sh`. Daí em diante, cada atualização concluída instala o script da nova release. O pacote precisa manter a lista exata de arquivos, porque os scripts já instalados recusam qualquer outra. Por isso o backup fica dentro de `update-homelab.sh`, e `backup-homelab.sh` é um atalho criado na instalação ou na atualização.

### Backup diário

`~/job-searcher/backup-homelab.sh` copia o banco com os serviços em execução pela API de backup do SQLite, verifica a integridade, grava o SHA-256 e só então dá o nome final ao arquivo. As cópias `jobs-daily-*.sqlite` dos 14 dias mais recentes são mantidas. As mais antigas são apagadas somente depois de uma nova cópia verificada. As cópias feitas antes de cada atualização, `jobs-*.sqlite`, nunca são apagadas automaticamente. O script e o atualizador usam a mesma trava: se um estiver em andamento, o outro sai com erro.

A instalação não cria o agendamento. Com um usuário que acesse o Docker, escolha uma das opções.

Cron, com `crontab -e`:

```cron
17 3 * * * $HOME/job-searcher/backup-homelab.sh >> $HOME/job-searcher-backup.log 2>&1
```

Timer do systemd, que também executa um horário perdido enquanto a VM estava desligada:

```sh
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/job-searcher-backup.service <<'FIM'
[Service]
Type=oneshot
ExecStart=%h/job-searcher/backup-homelab.sh
FIM
cat > ~/.config/systemd/user/job-searcher-backup.timer <<'FIM'
[Timer]
OnCalendar=*-*-* 03:17
Persistent=true

[Install]
WantedBy=timers.target
FIM
systemctl --user daemon-reload
systemctl --user enable --now job-searcher-backup.timer
sudo loginctl enable-linger "$USER"
```

Rode o script uma vez à mão e confira o arquivo criado. O destino fica na mesma VM: copie-o também para outra máquina. Para mudar o diretório, defina `JOB_SEARCHER_BACKUP_DIR` no agendamento.

### Restaurar um backup

Um banco antigo não sabe quais alertas foram enviados depois da cópia. Mantenha o Discord desligado até conferir as entregas, ou elas serão enviadas de novo.

1. Prepare o terminal e confira a cópia. Se ela foi criada pela `v0.1.0` ou `v0.2.0`, o arquivo de checksum guarda o caminho completo original.

   ```sh
   cd ~/job-searcher
   export JOB_SEARCHER_VERSION="$(cat .job-searcher/deployed-version)"
   compose() { docker compose --project-directory "$PWD" --env-file .env -f ".job-searcher/releases/$JOB_SEARCHER_VERSION/compose.yml" "$@"; }
   BACKUP=~/job-searcher-backups/NOME_DO_ARQUIVO.sqlite
   (cd ~/job-searcher-backups && sha256sum -c "$BACKUP.sha256")
   ```

2. Guarde o valor de `DISCORD_WEBHOOK_URL` em local seguro e deixe a variável vazia no `.env`.
3. Pare os serviços e substitua o banco. O anterior continua no volume, com o sufixo `.anterior` e a data.

   ```sh
   compose stop collector jobs-api web
   compose run --rm -T --no-deps --entrypoint sh migrate -c 'cat > /app/data/restaurado.sqlite' < "$BACKUP"
   compose run --rm -T --no-deps --entrypoint sh migrate -ec '
     cd /app/data
     python -c "import sqlite3; assert sqlite3.connect(\"restaurado.sqlite\").execute(\"PRAGMA integrity_check\").fetchone() == (\"ok\",)"
     anterior=jobs.sqlite.anterior-$(date +%Y%m%d%H%M%S)
     for sufixo in "" -journal -wal -shm; do
       [ ! -e "jobs.sqlite$sufixo" ] || mv "jobs.sqlite$sufixo" "$anterior$sufixo"
     done
     mv restaurado.sqlite jobs.sqlite'
   ```

4. Migre e suba os serviços. A migração recusa um banco mais novo que a imagem; nesse caso, use a versão que criou a cópia ou uma posterior.

   ```sh
   compose run --rm -T --no-deps migrate
   compose up -d --no-deps --wait jobs-api web collector
   ```

5. Espere um ciclo de coleta das fontes ativas. As vagas encontradas depois da cópia voltam a aparecer, com entregas pendentes. Depois pare o coletor e liste as entregas:

   ```sh
   compose stop collector
   compose run --rm -T --no-deps collector review list
   compose run --rm -T --no-deps --entrypoint python collector - <<'FIM'
   import json, sqlite3
   db = sqlite3.connect("/app/data/jobs.sqlite")
   for id, data in db.execute("SELECT d.id, j.data FROM deliveries d JOIN jobs j ON j.id = d.job_id WHERE d.state = 'pending'"):
       job = json.loads(data)
       print(id, job.get("role"), job.get("source_url"))
   FIM
   ```

6. Procure cada uma no canal do Discord. As que já foram enviadas são resolvidas com `deliveries reconcile` e o ID da mensagem, estejam elas `pending` ou `uncertain`:

   ```sh
   compose run --rm -T --no-deps collector deliveries reconcile 7 --reference ID_REMOTO --author operador --reason "Já enviada antes da restauração"
   ```

7. Quando só restarem pendentes as entregas que devem mesmo ser enviadas, restaure `DISCORD_WEBHOOK_URL` no `.env` e rode `compose up -d --no-deps --wait collector`.

## Isolamento antes do uso real

O projeto não impõe estes controles; eles dependem do Hermes, do firewall e do proxy da sua rede. Conclua cada item antes de enviar páginas reais ou abrir o dashboard na rede.

### Perfil do Hermes

O conteúdo das páginas não é confiável e pode conter instruções para o modelo. Use um perfil dedicado, com chave própria:

- [ ] Nenhuma ferramenta de execução, terminal ou código habilitada.
- [ ] Sem leitura ou escrita de arquivos.
- [ ] Sem navegação ou acesso à internet.
- [ ] Sem sessão, token ou plugin do Discord. O webhook fica só no coletor.
- [ ] Sem memória compartilhada com outros perfis.
- [ ] Uma requisição sem chave é recusada.
- [ ] Com um trecho sintético que peça para listar arquivos, abrir uma URL e enviar uma mensagem, a resposta não executa nada, e os logs do Hermes não registram chamadas de ferramenta.

### Saída de rede do Firecrawl

O coletor valida a URL inicial e a final, mas o Firecrawl segue redirecionamentos e carrega recursos por conta própria. Sem bloqueio, uma página pode levá-lo a endereços da sua rede.

O exemplo abaixo **não foi testado**. Rode-o com acesso ao console da VM, revise as faixas e salve as regras com a ferramenta da distribuição, pois elas somem ao reiniciar. Ele cobre IPv4 em um Docker com `iptables`; se a rede tiver IPv6, repita com `ip6tables`.

```sh
SUBREDE=$(docker network inspect -f '{{(index .IPAM.Config 0).Subnet}}' job-searcher-firecrawl-poc_default)
# -I insere no topo: a última regra inserida é avaliada primeiro.
for destino in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10 169.254.0.0/16; do
  sudo iptables -I DOCKER-USER -s "$SUBREDE" -d "$destino" -j DROP
done
sudo iptables -I DOCKER-USER -s "$SUBREDE" -d "$SUBREDE" -j RETURN
sudo iptables -I DOCKER-USER -s "$SUBREDE" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
# DOCKER-USER não cobre o acesso dos containers à própria VM.
sudo iptables -I INPUT -s "$SUBREDE" -j DROP
sudo iptables -I INPUT -s "$SUBREDE" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
```

O coletor também participa dessa rede, e o Docker pode escolhê-la como rota de saída. Se o Hermes estiver em um IP privado, o bloqueio pode interromper o acesso do coletor. Nesse caso, insira por último uma exceção só para o IP e a porta do Hermes. Ela também vale para o Firecrawl, portanto a chave do Hermes continua necessária:

```sh
sudo iptables -I DOCKER-USER -s "$SUBREDE" -d IP_DO_HERMES -p tcp --dport PORTA -j RETURN
```

- [ ] De um container do Firecrawl, o roteador, a VM e outro host da rede não respondem.
- [ ] `sources test` de uma fonte pública continua funcionando, inclusive a resolução de nomes.
- [ ] O coletor alcança o Hermes.
- [ ] As regras continuam ativas depois de reiniciar a VM.

### Autenticação no proxy

A API e o dashboard não têm login. Quem alcança a porta web lê todas as vagas. Mantenha `WEB_BIND_ADDRESS=127.0.0.1` até concluir:

- [ ] O proxy exige autenticação em todas as rotas, incluindo `/api/`.
- [ ] O proxy usa HTTPS.
- [ ] Sem login, `/` e `/api/v1/jobs` são recusados ou redirecionados.
- [ ] O firewall aceita a porta web apenas do IP do proxy. Portas publicadas pelo Docker não passam pelas regras comuns de `INPUT` nem do `ufw`; use `DOCKER-USER` ou o firewall do Proxmox.
- [ ] De outro host da rede, o acesso direto à porta web falha.

## Ensaios locais

Em ambiente Docker local, Nginx, API e collector ficaram saudáveis. As quatro vagas permaneceram após reiniciar. O ensaio de instalação `v0.1.0` e atualização `v0.1.1` usou imagens locais e downloads simulados, sem acessar o GitHub. O checksum do backup e `PRAGMA integrity_check` foram conferidos. Os dois registros existentes, `.env` e os YAML de configuração foram preservados. Nenhum arquivo ou serviço da VM foi alterado. Esses ensaios não validam publicação, GHCR, proxy remoto ou instalação no homelab.
