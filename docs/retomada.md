# Retomada do MVP

O [índice](../README.md) descreve o escopo. Use `git log -12 --oneline` para localizar os marcos locais e `git status --short` para conferir trabalho pendente. Não há publicação automática dos commits.

## Coleta web em 18/12/2026

O commit `3a33f39` substituiu o acesso direto por [Firecrawl](firecrawl.md) na CLI e na agenda. Iniciar o serviço antes de testar fontes. As dez fontes cadastradas permanecem desativadas. O próximo passo de infraestrutura é conferir o isolamento e medir os recursos do Firecrawl na VM.

- Prefeitura — 23 referências a PDF na listagem. O edital 044/2026, verificado à parte, manteve o SHA-256 original e as 30 páginas.
- Sesc — 16 referências no estado e oito em Porto Alegre. A CLI em Docker confirmou a comunicação com a API. Em dois ciclos da vaga 39761 com SQLite temporário, houve um documento, uma versão e uma extração. A validação terminou antes da classificação, sem integrações de saída.
- A [amostra Gupy](firecrawl.md) continua independente da agenda. A repetição de uma vaga até o JobOps e o Discord é coberta por testes simulados. O piloto com integrações reais continua pendente.
- Na validação da migração, 108 testes passaram no host. O teste de OCR foi pulado pela ausência do Tesseract local. Na imagem Docker sem rede, a leitura da página 4 do PDF sintético confirmou o código A1, a jornada de 20h e a especialidade Odontopediatria.

## Plano 01 — contrato observado em ambiente isolado

Em 18/12/2026, clone separado [JobOps v0.14.0, revisão 7fac74f](https://github.com/DaKheera47/job-ops/blob/7fac74fc709aa64ba7b590042757101e39c5ec60/orchestrator/src/server/api/routes/manual-jobs.ts#L280). Imagem testada `ghcr.io/dakheera47/job-ops@sha256:4e94e734b03030a6299b4562d9d52b21185d7e3b797342bb30926039dfc92ab1`. Contêiner sem rede externa, armazenamento temporário, usuário sintético. Para repetir, use instância descartável vazia, configure a conta local e faça login via `POST /api/auth/login` com username e password. Use `data.token` como Bearer sem gravá-lo.

| Operação | Resultado real |
|---|---|
| POST anônimo de importação | HTTP 401 |
| [Requisição A1](../tests/fixtures/integrations/jobops-request.json) em `POST /api/manual-jobs/import` | HTTP 200. GET `/api/jobs/{id}` confirmou origem manual, estado discovered, prazo e URL. Pontuação, resumo personalizado e caminho de PDF nulos. |
| Repetição do mesmo A1 | HTTP 409, conflito |
| Trocar A1 por B2 mantendo a URL | HTTP 200, mesmo ID remoto. A leitura devolveu o sourceJobId de A1. Bloquear a confirmação de B2 e revisar a colisão. |

A verificação acima foi por API. Faltam inspeção visual do painel, edição de prazo, validação do perfil isolado do Hermes no CT 106 e piloto no homelab. Manter os envios desligados durante testes.

## Ponto de retomada em 18/12/2026

**Começar pelo plano 01 no ambiente de teste.** Confirmar o perfil do Hermes no CT 106 sem ferramentas de execução, navegação, acesso a arquivos ou sessão do Discord. Testar rejeição sem chave e resposta autenticada apenas com os trechos sintéticos. Não há credenciais, configuração de acesso ou confirmação desse isolamento neste repositório. Não enviar páginas reais ao agente enquanto a validação estiver pendente.

Em seguida, repetir a prova isolada abaixo. A versão mais recente do teste inclui verificações adicionais de páginas na descrição e edição de prazo com PATCH. Essas verificações ainda não foram executadas. A implementação do coletor continua encaminhando retificações para revisão humana.

| Marco local | Resultado e pendência |
|---|---|
| 01 · `1a937fc` | JobOps clonado em `../job-ops`. Colisão reproduzida na API e coberta pelo cliente. Falta validar Hermes e conferir o painel visualmente. |
| 02 · `4b207b6` | YAML com validação, fila com reserva, retomada e transações. Migração SQLite atual 2. A CLI lista dez fontes desativadas e um perfil. |
| 03 · `4b207b6`, `e0bb9bc`, `2ada0f6` | Descoberta HTML, paginação, anexos, validação de destinos, revalidação e versões. Teste público descrito abaixo. Falta uma listagem do Vila Nova. |
| 04 · `bda928a`, `e0bb9bc` | HTML, PDF, imagem, OCR, classificação e decisão por perfil. O contrato do Hermes foi simulado. |
| 05 e 06 · `2ada0f6`, `3ade119`, `3630c5b` | Entregas, revisão, reconciliação, agenda, CLI e testes de falhas. Repetição com SQLite reaberto entre os ciclos. Webhook real desligado. |
| 07 · `3e0052b` | Imagem do coletor construída, Compose validado e prova Docker realizada localmente. Sem implantação na VM ou piloto real. |
| 08 | Expansão após o piloto. |

## Como repetir a validação

Na raiz do checkout, use os comandos de instalação do [README](../README.md). A suíte padrão usa bancos temporários e simula as integrações. Não exige credenciais. Remova variáveis reais do ambiente de teste.

```sh
uv run pytest -q
uv run ruff check src tests
uv run ruff format --check src tests
docker compose -f deploy/compose.yaml config --quiet
sh tests/smoke_jobops.sh
```

O último comando constrói a imagem local e inicia uma instância descartável do JobOps pela imagem fixada. Os dois contêineres compartilham apenas a rede de loopback, sem publicar portas. O script usa uma conta sintética temporária, um PDF gerado localmente e o perfil de teste com modalidade presencial. Encerrar o script remove a instância de teste. Não executar o módulo Python de teste diretamente contra um servidor existente.

**Validação local** — 84 testes aprovados e um teste opcional ignorado no host. Ruff e validação do Compose passaram.

**Resultado observado da primeira prova Docker** — duas coletas do mesmo PDF, uma página com OCR, uma classificação simulada, uma vaga em `discovered` com origem `manual`, prazo e URL confirmados via GET e um aviso simulado. A suíte de testes cobre falha do Hermes, erro e confirmação perdida do Discord, timeout de importação, reservas vencidas, duas fontes, dois perfis e troca do documento durante uma entrega pendente. O teste opcional de Tesseract é ignorado quando o host não dispõe do idioma português.

## Fontes públicas inspecionadas

- [Hospital Vila Nova](https://ssvn.com.br/trabalhe-conosco/) — a página em `ssvn.com.br` apresentou formulário para envio de currículo. Não identificamos uma listagem pública de vagas das UPAs nem um formato de anexo para implementar o conector. Não preencher o formulário. Manter `vila_nova` desativada até obter uma fonte adequada.
- [Prefeitura de Porto Alegre](https://prefeitura.poa.br/smap/concursos-em-andamento) — o comando `sources test prefeitura_poa` encontrou 23 referências PDF com “abertura” no endereço, incluindo anexos. No teste anterior à migração, um dos editais tinha 580.221 bytes e 40 páginas. Essa contagem não representa vagas. O seletor é uma amostra e pode perder links com outros nomes. Os PDFs são processados individualmente. Uma data publicada apenas em anexo separado exige conferência humana.
- Conferir termos e regras de acesso antes de habilitar cada fonte. O coletor valida URLs de entrada e saída. O Firecrawl controla os acessos intermediários. A consulta de regras em `robots.txt` foi manual. As demais operadoras das UPAs ainda precisam ser identificadas.

## Operação e recuperação

1. Ajustar [fontes](../config/sources.yaml) e [perfis](../config/profiles.yaml). Manter as fontes desativadas durante `sources test`. Confirmar cidades, modalidades e canal. Enquanto `accepted_modalities` estiver vazio, a regra mantém oportunidades plausíveis em revisão.
2. O banco padrão é `data/jobs.sqlite`. Usar `--config DIRETORIO` e `--db CAMINHO` antes do subcomando para testar em outro local. O agendador lê configuração na inicialização. Reiniciar o serviço depois de mudar o YAML.
3. Usar variáveis de ambiente no host. Para Compose, copiar [deploy/.env.example](../deploy/.env.example) para `deploy/.env` somente se ainda não existir. Manter os valores fora do Git. `HERMES_URL` e `JOBOPS_URL` são endereços base sem os caminhos das APIs. O coletor espera modelo e chave do Hermes, usuário e senha do JobOps e, separadamente, o webhook do Discord. A ausência de um grupo de variáveis mantém aquela etapa pendente. Configurá-las pode liberar trabalho acumulado.
4. Após as validações, iniciar o [Firecrawl](firecrawl.md), habilitar uma fonte e iniciar `uv run job-searcher serve` ou `docker compose -f deploy/compose.yaml up -d --build`. Usar apenas uma instância do agendador por banco. No Compose, executar comandos operacionais com `docker compose -f deploy/compose.yaml exec collector job-searcher status` para acessar o mesmo volume.
5. Para um ciclo manual, usar `sources run ID`. Para reavaliar versões correntes, usar `profiles reprocess odontologia`. Ambos podem produzir efeitos externos quando configurados. A alteração de pesos reutiliza a resposta armazenada. Novos termos podem exigir outra chamada ao Hermes.

Exemplos de comandos de operação, substituindo os IDs e motivos por valores conferidos.

```sh
uv run job-searcher status
uv run job-searcher review list
uv run job-searcher review approve 12 --author operador --reason "Conferido no edital original"
uv run job-searcher review archive 13 --author operador --reason "Inscrições encerradas"
uv run job-searcher deliveries reconcile 7 --reference ID_REMOTO --author operador --reason "Vaga conferida no painel"
```

Usar o ID correspondente ao tipo exibido por `review list`. Somente o tipo `review` admite aprovação ou arquivamento. A aprovação exige elegibilidade e não cria prioridade. O tipo `delivery` exige conferência do canal e do registro remoto. Usar `--absent` no lugar de `--reference` somente ao comprovar ausência. Uma tarefa com falha permanente requer diagnóstico. A CLI ainda não oferece reabertura genérica de tarefas em revisão.

## Limites antes do piloto

A amostra original mostrou que o OCR pode trocar o algarismo 1 por letras em códigos curtos. O teste atual mantém o código no cabeçalho textual e lê cargo, especialidade e jornada na imagem. A confiança do Tesseract é heurística. Uma imagem pequena em página com texto pode ficar abaixo do limite de detecção. A filtragem de dados pessoais usa padrões e não garante anonimização de texto livre. Inspecionar amostras de cada fonte antes de liberar a classificação. Não compartilhar o banco, logs de terceiros nem trechos de revisão.

Medir consumo, retenção de temporários, tempo por página e relevância antes de aumentar a concorrência. A imagem limita CPU e memória via Compose. O limite de disco depende do host. Validar restauração de backup e reconciliar envios antes de retomar a fila.
