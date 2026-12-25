# Retomada do MVP

O [índice](../README.md) descreve o escopo. Use `git log -12 --oneline` para localizar os marcos locais e `git status --short` para conferir trabalho pendente. Não há publicação automática dos commits.

## Estado em 24/12/2026

A release v0.2.0 está publicada. As correções abaixo estão na árvore de trabalho, ainda sem release, e foram verificadas somente com respostas simuladas.

- Fontes estruturadas pontuam e geram alertas. Modalidade ausente não bloqueia o alerta, e falhas de itens não descartam o lote.
- O fluxo documental aceita editais sem modalidade, reavalia inscrições futuras e permite aprovar prazo alterado ou ausente.
- Tarefas esgotadas podem ser reabertas, e `job-searcher health` verifica o progresso do agendador.
- O painel mostra a última coleta e as fontes com falha. O CI em PRs e o backup diário estão descritos em [deploy](deploy.md).

Após atualizar uma instalação com dados, execute `profiles reprocess odontologia` uma vez para recuperar editais retidos pelas regras antigas. Isso gera novas chamadas ao Hermes e pode liberar alertas se o webhook estiver configurado.

Pendências: validar com três a cinco editais reais, OCR com Tesseract real, imagens e limites em Docker, isolamento do Hermes e da saída do Firecrawl. Faltam fontes públicas para Vila Nova e UPAs. O modo estruturado da Prefeitura lê apenas o edital 044/2026, já encerrado.

## Estado em 20/12/2026

O backend guarda oportunidades no SQLite v3. A API é somente leitura e as migrações v1 e v2 são executadas por `init-db`, inclusive para decisões legadas, sem criar entregas. As fontes distribuídas continuam desativadas. Integrações reais Hermes e Discord não foram testadas.

O [guia de ingestão](ingestao.md) cobre reavaliação de vagas e perfis, retomada de alertas suspensos e limites de ausência em listagens. Fontes estruturadas sem perfil ativo aplicável não avançam o relógio da agenda. A coleta valida DNS e URL final, com intervalo mínimo de um segundo por domínio.

A validação offline das amostras foi feita em SQLite v2 e v3. Com `--all-roles`, os quatro registros foram únicos e o `--dry-run` preservou os bytes do banco. O teste fim a fim simulado da Gupy cobriu uma vaga com ID longo.

O [dashboard](dashboard.md) consulta o SQLite por uma API local em processo separado. A amostra é explícita e independente do banco. A validação local anterior usou três vagas sintéticas em SQLite temporário e cobriu reinício, atualização externa, recuperação de rede, teclado, foco, larguras de 320, 390 e 844 px e fuso de Tóquio. Ainda faltam implantação privada, leitor de tela e rotação física.

O procedimento de publicação e instalação privada está em [deploy](deploy.md). Os ensaios locais de Nginx, API, collector, instalação e atualização passaram com imagens locais e downloads simulados. Não houve release no GitHub, execução na VM ou validação do proxy privado. O dashboard ainda não está publicado na rede privada.

## Validação de ingestão com Firecrawl local

As fases 2 e 3 foram exercitadas com Firecrawl local e SQLite temporário isolado por ciclo, sem alterar o YAML distribuído. A Gupy retornou duas vagas de Dentista, Protesista e Avaliador, ambas a conferir. O Sesc com perfil de odontologia retornou zero. Com filtro temporário `auxiliar administrativo i`, retornou uma vaga a conferir. A Prefeitura, com o par de PDFs 044 e 048 do CP 871, retornou uma oportunidade encerrada.

A reabertura preservou os resultados e respeitou o intervalo, sem criar fila. O Firecrawl foi parado após o teste e nenhuma mensagem foi enviada. Hermes e Discord reais não foram testados.

A fase 4 foi testada de ponta a ponta com respostas simuladas de Firecrawl, Hermes e Discord, sem serviços externos. Dois enfileiramentos do mesmo ID resultaram em um despacho simulado. Consulte o [guia de ingestão](ingestao.md) para reproduzir o procedimento com configuração separada.

## Coleta web em 18/12/2026

O commit `3a33f39` substituiu o acesso direto por [Firecrawl](firecrawl.md) na CLI e na agenda. Iniciar o serviço antes de testar fontes. As onze fontes cadastradas permanecem desativadas. O próximo passo de infraestrutura é conferir o isolamento e medir os recursos do Firecrawl na VM.

- Prefeitura — 23 referências a PDF na listagem. O edital 044/2026, verificado à parte, manteve o SHA-256 original e as 30 páginas.
- Sesc — 16 referências no estado e oito em Porto Alegre. A CLI em Docker confirmou a comunicação com a API. Em dois ciclos da vaga 39761 com SQLite temporário, houve um documento, uma versão e uma extração. A validação terminou antes da classificação, sem integrações de saída.
- A [amostra Gupy](firecrawl.md) continua disponível separadamente. A coleta estruturada Gupy também integra a agenda quando a fonte é ativada. A repetição de uma vaga até o aviso no Discord é coberta por testes simulados. O piloto com integrações reais continua pendente.
- Na validação da migração, 108 testes passaram no host. O teste de OCR foi pulado pela ausência do Tesseract local. Na imagem Docker sem rede, a leitura da página 4 do PDF sintético confirmou o código A1, a jornada de 20h e a especialidade Odontopediatria.

## Ponto de retomada em 20/12/2026

**No backend, começar pelo plano 01 no ambiente de teste.** Confirmar o perfil do Hermes no CT 106 sem ferramentas de execução, navegação, acesso a arquivos ou sessão do Discord. Testar rejeição sem chave e resposta autenticada apenas com os trechos sintéticos. Não há credenciais, configuração de acesso ou confirmação desse isolamento neste repositório. Não enviar páginas reais ao agente enquanto a validação estiver pendente.

As decisões vigentes são `archive`, `review`, `keep` e `notify`. Ao atualizar um perfil personalizado, use `keep_threshold` como limiar de retenção. Reprocesse as versões salvas com os alertas desligados e confira os resultados antes de configurar o webhook. Só entregas do canal Discord são elegíveis. O histórico armazenado é preservado.

| Marco local | Resultado e pendência |
|---|---|
| 01 | Firecrawl local validado. Falta validar o isolamento do Hermes no CT 106. |
| 02 · `4b207b6` | YAML com validação, fila com reserva, retomada e transações. Migração SQLite atual 3. |
| 03 · `4b207b6`, `e0bb9bc`, `2ada0f6` | Descoberta HTML, paginação, anexos, validação de destinos, revalidação e versões. Teste público descrito abaixo. Falta uma listagem do Vila Nova. |
| 04 · `bda928a`, `e0bb9bc` | HTML, PDF, imagem, OCR, classificação e decisão por perfil. O contrato do Hermes foi simulado. |
| 05 e 06 · `2ada0f6`, `3ade119`, `3630c5b` | Entregas, revisão, reconciliação, agenda, CLI e testes de falhas. Repetição com SQLite reaberto entre os ciclos. Webhook real desligado. |
| 07 · `3e0052b` | Imagem do coletor construída, Compose validado e prova Docker realizada localmente. Sem implantação na VM ou piloto real. |
| 08 | Expansão após o piloto. |
| 09 | API e integração local validadas. Faltam leitor de tela, rotação física e implantação privada. |

Na validação da ingestão em banco separado, o `--dry-run` padrão aceitou três registros e ignorou um. Com `--all-roles`, foram incluídos quatro. Na repetição, o resultado foi quatro `unchanged` e zero nos demais contadores. Não foram criadas tarefas nem entregas e o banco padrão permaneceu inalterado.

## Como repetir a validação

Na raiz do checkout, use os comandos de instalação do [README](../README.md). A suíte padrão usa bancos temporários e simula as integrações. Não exige credenciais. Remova variáveis reais do ambiente de teste.

```sh
uv run pytest -q
uv run ruff check src tests
uv run ruff format --check src tests
docker compose -f deploy/compose.yaml config --quiet
```

## Validação da fila em 19/12/2026

Os testes de ponta a ponta simulam a coleta, o OCR, Hermes e Discord. O SQLite é reaberto entre ciclos. Um aviso por abertura, falha transitória, resposta incerta, alteração de prazo e revisão manual têm cobertura em `tests/test_pipeline.py`, `tests/test_delivery.py` e `tests/test_review.py`.

## Fontes públicas inspecionadas

- [Hospital Vila Nova](https://ssvn.com.br/trabalhe-conosco/) — a página em `ssvn.com.br` apresentou formulário para envio de currículo. Não identificamos uma listagem pública de vagas das UPAs nem um formato de anexo para implementar o conector. Não preencher o formulário. Manter `vila_nova` desativada até obter uma fonte adequada.
- [Prefeitura de Porto Alegre](https://prefeitura.poa.br/smap/concursos-em-andamento) — o comando `sources test prefeitura_poa` encontrou 23 referências PDF com “abertura” no endereço, incluindo anexos. No teste anterior à migração, um dos editais tinha 580.221 bytes e 40 páginas. Essa contagem não representa vagas. O seletor é uma amostra e pode perder links com outros nomes. Os PDFs são processados individualmente. Uma data publicada apenas em anexo separado exige conferência humana.
- Conferir termos e regras de acesso antes de habilitar cada fonte. O coletor valida URLs de entrada e saída. O Firecrawl controla os acessos intermediários. A consulta de regras em `robots.txt` foi manual. As demais operadoras das UPAs ainda precisam ser identificadas.

## Operação e recuperação

1. Ajustar [fontes](../config/sources.yaml) e [perfis](../config/profiles.yaml). Manter as fontes desativadas durante `sources test`. Confirmar cidades, modalidades e canal. `accepted_modalities` vazio aceita qualquer modalidade.
2. O banco padrão é `data/jobs.sqlite`. Usar `--config DIRETORIO` e `--db CAMINHO` antes do subcomando para testar em outro local. O agendador lê configuração na inicialização. Reiniciar o serviço depois de mudar o YAML.
3. Usar variáveis de ambiente no host. Para Compose, copiar [deploy/.env.example](../deploy/.env.example) para `deploy/.env` somente se ainda não existir. Manter os valores fora do Git. `HERMES_URL` é o endereço base sem o caminho da API. O coletor espera modelo e chave do Hermes e, separadamente, o webhook do Discord. A ausência de um grupo de variáveis mantém aquela etapa pendente. Configurá-las pode liberar trabalho acumulado.
4. Após as validações, iniciar o [Firecrawl](firecrawl.md), habilitar uma fonte e iniciar `uv run job-searcher serve` ou `docker compose -f deploy/compose.yaml up -d --build`. Usar apenas uma instância do agendador por banco. No Compose, executar comandos operacionais com `docker compose -f deploy/compose.yaml exec collector job-searcher status` para acessar o mesmo volume.
5. Para um ciclo manual, usar `sources run ID`. Para reavaliar versões correntes, usar `profiles reprocess odontologia`. Ambos podem produzir efeitos externos quando configurados. A alteração de pesos reutiliza a resposta armazenada. Novos termos podem exigir outra chamada ao Hermes.

Exemplos de comandos de operação, substituindo os IDs e motivos por valores conferidos.

```sh
uv run job-searcher status
uv run job-searcher review list
uv run job-searcher review approve 12 --author operador --reason "Conferido no edital original"
uv run job-searcher review archive 13 --author operador --reason "Inscrições encerradas"
uv run job-searcher deliveries reconcile 7 --reference ID_REMOTO --author operador --reason "Mensagem conferida no Discord"
```

Usar o ID correspondente ao tipo exibido por `review list`. Somente o tipo `review` admite aprovação ou arquivamento. A aprovação exige elegibilidade e não cria prioridade. Ela é aceita para prazo alterado ou ausente, mas não para inscrição encerrada ou ainda não aberta. O tipo `delivery` exige conferência do canal e do registro remoto. Usar `--absent` no lugar de `--reference` somente ao comprovar ausência. Uma tarefa com falha permanente requer diagnóstico. Depois de corrigir a causa, usar `tasks retry ID` para reabri-la.

## Limites antes do piloto

A amostra original mostrou que o OCR pode trocar o algarismo 1 por letras em códigos curtos. O teste atual mantém o código no cabeçalho textual e lê cargo, especialidade e jornada na imagem. A confiança do Tesseract é heurística. Uma imagem pequena em página com texto pode ficar abaixo do limite de detecção. A filtragem de dados pessoais usa padrões e não garante anonimização de texto livre. Inspecionar amostras de cada fonte antes de liberar a classificação. Não compartilhar o banco, logs de terceiros nem trechos de revisão.

Medir consumo, retenção de temporários, tempo por página e relevância antes de aumentar a concorrência. A imagem limita CPU e memória via Compose. O limite de disco depende do host. Validar restauração de backup e reconciliar envios antes de retomar a fila.
