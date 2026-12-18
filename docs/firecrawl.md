# Coleta de vagas com Firecrawl local

Esta prova mede se conseguimos descobrir anúncios públicos e extrair campos conferíveis em JSON. Usa [Firecrawl hospedado localmente](https://docs.firecrawl.dev/contributing/self-host), Docker Compose, Python 3.12+ e uv. Precisa de internet para consultar os sites. A API fica em `127.0.0.1:13002` sem autenticação. Execute em uma máquina de confiança. O coletor não abre o banco do MVP, não envia dados ao Hermes e não publica vagas ou alertas.

## Repetir na raiz do projeto

Os cinco contêineres usados no teste local ficaram parados. Se ainda estiverem disponíveis, retome com `POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml start` e siga a partir do comando `curl`. O valor temporário só permite ao Compose ler o arquivo. O comando `start` preserva a senha original dos contêineres.

Em uma instalação nova, execute o bloco completo no mesmo terminal. O PostgreSQL é exclusivo do ambiente temporário do Firecrawl.

```sh
uv sync --frozen
export POC_DB_PASSWORD="$(openssl rand -hex 24)"
docker compose -f deploy/firecrawl.compose.yaml up -d
curl -fsS --retry 20 --retry-connrefused --retry-delay 3 http://127.0.0.1:13002/ -o /dev/null
uv run --frozen python -m cli.firecrawl_poc
uv run --frozen python -m json.tool --no-ensure-ascii data/firecrawl-poa.json
```

Confira `collected_at`, `errors`, as URLs e as evidências de cada vaga. Se nenhuma vaga passar pelo filtro, a CLI imprime o relatório de diagnóstico na saída de erro, retorna 1 e preserva o JSON anterior. Com resultados parciais, grava os sucessos e os erros juntos.

Para parar e manter o ambiente para o próximo teste, execute o comando abaixo. O JSON local permanece em `data/`, ignorado pelo Git.

```sh
POC_DB_PASSWORD=unused docker compose -f deploy/firecrawl.compose.yaml stop
unset POC_DB_PASSWORD
```

## Testar uma vaga do Sesc em Porto Alegre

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
