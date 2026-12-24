# Operar o Firecrawl no Job Searcher

O [Firecrawl auto-hospedado](https://docs.firecrawl.dev/contributing/self-host) é o único motor de acesso aos portais. A [decisão 002](architecture/adr/002-firecrawl.md) registra os motivos e as responsabilidades. As fontes reais continuam desativadas até a validação do piloto.

## Iniciar o serviço

Na raiz do projeto, use Docker Compose, Python 3.12+ e uv. A API local em `127.0.0.1:13002` não exige chave. Não exponha essa porta fora da máquina. A instância precisa de internet para acessar os sites.

Em uma instalação nova, execute os comandos abaixo. Guarde a senha gerada em um gerenciador de segredos para uma eventual recriação com o mesmo banco. A senha do PostgreSQL pertence à instalação do Firecrawl.

```sh
uv sync --frozen
export POC_DB_PASSWORD="$(openssl rand -hex 24)"
docker compose -f deploy/firecrawl.compose.yaml up -d
```

Se os contêineres já existem e estão parados, use apenas `POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml start`. O valor temporário satisfaz a leitura do Compose. O comando `start` mantém as credenciais originais. Os serviços voltam sozinhos quando o Docker reinicia, exceto se você os parou com `stop`. Os nomes do projeto Docker e da variável preservam a instalação das provas iniciais.

## Religar após reiniciar a VM

Instalações feitas até a `v0.2.0` não têm política de reinício: após reiniciar a VM, o Firecrawl fica parado enquanto o coletor volta e falha. O atualizador não altera `~/firecrawl-job-searcher`. Aplique a política uma vez aos containers existentes, sem recriá-los nem reiniciá-los:

```sh
docker ps -aq --filter label=com.docker.compose.project=job-searcher-firecrawl-poc | xargs -r docker update --restart unless-stopped
```

O filtro limita o comando aos containers do Firecrawl. Se eles estiverem parados, inicie-os em seguida. Inclua também `restart: unless-stopped` em cada serviço de `~/firecrawl-job-searcher/firecrawl.compose.yaml`, ou a política se perde quando os containers forem recriados.

## Medir antes de limitar recursos

O Compose não limita CPU e memória do Firecrawl. A API inicia vários processos e o Playwright abre um navegador, e ainda não há medição que justifique um valor. Um limite baixo faria o sistema encerrar processos durante a coleta. Durante ciclos reais, acompanhe:

```sh
docker stats $(docker ps -q --filter label=com.docker.compose.project=job-searcher-firecrawl-poc)
```

Anote o pico de cada serviço e adicione `mem_limit` com folga sobre ele. Depois confirme que nenhum foi encerrado por falta de memória com:

```sh
docker ps -aq --filter label=com.docker.compose.project=job-searcher-firecrawl-poc | xargs -r docker inspect -f '{{.Name}} {{.State.OOMKilled}}'
```

## Validar sem publicar

```sh
curl -fsS --retry 20 --retry-all-errors --retry-delay 3 http://127.0.0.1:13002/ -o /dev/null
uv run --frozen job-searcher config validate
uv run --frozen job-searcher sources test prefeitura_poa
uv run --frozen job-searcher sources test sesc_rs
```

Os testes de fonte mostram referências da listagem e dispensam Hermes e Discord. Não alteram a fila. Na sessão de 18/12/2026 a Prefeitura retornou 23 referências a PDFs, incluindo anexos. O seletor do Sesc encontrou 16 anúncios no estado, oito deles em Porto Alegre.

## Migrar fontes e executar em Docker

1. Em configurações próprias, substitua `adapter: html` por `adapter: firecrawl`. Mantenha URL, domínios, seletores e intervalos. Configure `wait_for_ms` se o conteúdo depender de JavaScript. A validação recusa o adaptador antigo. Fontes pendentes continuam com adaptador e URL nulos.
2. No host, o cliente usa `http://127.0.0.1:13002` por padrão. Para outra instância privada, defina `FIRECRAWL_URL` com a origem, sem o sufixo `/v2`. O cliente atual usa a API auto-hospedada sem autenticação.
3. No Docker, o [coletor](../deploy/compose.yaml) acessa `http://api:3002` pela rede externa `job-searcher-firecrawl-poc_default`. Inicie o Firecrawl antes do coletor. Para testar somente a rede e a listagem, use `docker compose -f deploy/compose.yaml run --build --rm --no-deps collector sources test sesc_rs`.
4. Para habilitar a agenda depois do aceite de uma fonte, siga a [operação do MVP](retomada.md#operação-e-recuperação). Para parar a instalação local, pare antes o coletor se estiver ativo e depois execute `POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml stop`.

## Falhas e limites

- O cliente limita a resposta a 16 MiB e o adaptador aceita até 10 milhões de bytes por documento. Os tempos de conexão e leitura são de 5 e 65 segundos. O coletor serializa chamadas por domínio com intervalo de um segundo por processo.
- Se o Firecrawl falhar, a descoberta registra a tentativa e mantém o último lote. Tarefas de leitura têm até cinco tentativas antes de revisão. Uma listagem sem links exige um seletor de vazio reconhecido. Não existe acesso direto de contingência.
- O coletor confere os domínios, a resolução pública do destino inicial e a URL final informada. O Firecrawl segue os redirecionamentos internos. Validar a [política de saída da rede](deploy.md#saída-de-rede-do-firecrawl) do serviço antes de ativar fontes.
- Os detalhes web viram Markdown. Para PDFs, o Firecrawl entrega o arquivo original. Uma resposta HTML no lugar de uma URL de PDF gera erro. Imagens avulsas ainda precisam de validação de transporte pelo Firecrawl.

## Amostras locais em JSON

Os dois comandos de amostra usam o mesmo cliente Firecrawl e gravam apenas arquivos em `data/`. A coleta estruturada também usa esses coletores na agenda, conforme o [guia de ingestão](ingestao.md). Não abrem o banco do MVP nem publicam vagas. Os arquivos locais ignorados podem ser importados separadamente pela [ingestão offline](dashboard.md#importar-relatórios-locais), sem nova conexão ao Firecrawl.

### Dentistas na Gupy

```sh
uv run --frozen python -m cli.firecrawl_poc
uv run --frozen python -m json.tool --no-ensure-ascii data/firecrawl-poa.json
```

Confira `collected_at`, `errors`, as URLs e as evidências de cada vaga. Se nenhuma vaga passar pelo filtro, a CLI imprime o relatório de diagnóstico na saída de erro, retorna 1 e preserva o JSON anterior. Com resultados parciais, grava os sucessos e os erros juntos.

### Testar uma vaga do Sesc em Porto Alegre

Com o Firecrawl em execução, rode os comandos abaixo na raiz do projeto.

```sh
uv run --frozen python -m cli.sesc_poc
uv run --frozen python -m json.tool --no-ensure-ascii data/sesc-poa.json
```

A prova aguarda cinco segundos pela renderização da [listagem do Sistema Fecomércio-RS](https://www.trabalhenosistema.com.br/vagas/vagas-disponiveis). Conta os cartões com URL individual, filtra a cidade exata e a unidade Sesc e abre um anúncio de qualquer área. Dá preferência a Auxiliar Administrativo I para repetir a amostra. Se esse cargo sair da lista, usa o primeiro anúncio compatível. Confere cargo, cidade, unidade e presença do código antes de salvar. Uma falha preserva o arquivo anterior.

Em 18/12/2026, havia 46 cartões carregados e oito do Sesc em Porto Alegre. A [vaga 39761](https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/4927/99/1622/97) indicava a função de caixa no Sesc Centro Histórico e a marcação “Vaga PCD”. O campo `published_on` guarda a divulgação exibida na consulta. A amostra cobre apenas os cartões renderizados e não confirma o prazo de inscrição. A fonte agendada e o perfil de odontologia permanecem inalterados.

## O que entra na amostra de odontologia

1. A CLI chama `/v2/map` no [portal da Oral Sin](https://oralsin.gupy.io/), limita o mapa a 150 links e seleciona cinco anúncios pelos maiores IDs numéricos. A ordem dos IDs não comprova a data de publicação.
2. `/v2/search` procura até cinco resultados por município em páginas de vagas da Gupy. O recorte inclui Porto Alegre, Canoas, Gravataí e Viamão. A CLI remove parâmetros e duplicatas e limita o total a dez anúncios. O campo `origin` indica `search` quando a busca também retornou um link do mapa.
3. `/v2/scrape` lê cada página. O leitor usa o título e o endereço do registro `JobPosting` em JSON-LD, as palavras do perfil `odontologia` e o texto visível para contrato, modalidade e prazo. Menções à profissão na descrição não bastam. A cidade precisa pertencer ao recorte e o estado deve ser RS.
4. A extração não confirma candidatura aberta. `registration_open` vale `false` se o texto indicar encerramento e `null` nos demais casos. Quando os prazos divergem, `deadline_conflict` vale `true`, `deadline` fica nulo e `evidence` preserva as duas datas.

## Resultado observado em 18/12/2026

O mapa trouxe 35 URLs individuais. Dos cinco anúncios lidos, três ficaram fora do filtro e dois passaram, sem erros. As quatro buscas web retornaram zero resultados nessa execução. A cobertura observada se limita à amostra de um empregador. Para ampliar o piloto, vale medir quantas vagas cada novo portal acrescenta e conferir manualmente os descartes.

| Anúncio em Porto Alegre | Contrato | Prazo no texto | Prazo no JSON-LD |
|---|---|---|---|
| [Dentista Avaliador (a)](https://oralsin.gupy.io/jobs/13029363) | Pessoa jurídica | 12/02/2027 | 18/01/2027 |
| [Dentista Protesista](https://oralsin.gupy.io/jobs/13034067) | Efetivo | 13/02/2027 | 18/01/2027 |

As duas páginas indicavam trabalho presencial na Oral Sin Implantes, com publicação em 15/12/2026. Os anúncios e a amostra podem mudar. Para testar o código sem rede, rode `uv run --frozen pytest -q tests/test_firecrawl*.py tests/test_gupy_jobs.py`.
