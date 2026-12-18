# 05 · Importar, revisar e reconciliar

[Ordem de execução](../../README.md) · [JobOps](../integracoes.md) · [Estados e identidade](../persistencia.md)

[Evidências e limites desta etapa](../retomada.md)

**Entrada** — decisões persistidas no plano 04 e contrato do JobOps testado no plano 01. Usar uma instância isolada e manter a publicação no Discord desligada.

## Execução

- [x] **5.1** Implementar o cliente de importação. Mapear os campos para a revisão fixada e definir `skipTailoring: true` explicitamente. Conferir a resposta conforme as evidências do plano 01.
- [x] **5.2** Antes do POST, verificar vigência, conflitos e entrega prévia. Registrar envio em andamento. Confirmar o vínculo com a vaga certa e, se prioritária, registrar na mesma transação a notificação pendente.
- [x] **5.3** Expor na CLI as ações de revisão e reconciliação abaixo. Exigir autor, data e motivo para mudanças. Preservar evidências originais e impedir que uma aprovação contorne inconsistências de identidade ou prazo.
- [ ] **5.4** Executar a coleta do edital fictício até o painel. Repetir com uma amostra autorizada do Vila Nova quando disponível. Usar uma vaga real apenas se houver oportunidade elegível, identificando claramente qualquer simulação.

## Operação proposta

| Comando futuro | Efeito |
|---|---|
| `job-searcher review list` | Listar pendências com origem, trechos, motivo e entrega associada |
| `job-searcher review approve <id>` | Registrar a decisão humana, conferir os dados e liberar a importação se válida. A aprovação sozinha não gera prioridade. |
| `job-searcher review archive <id>` | Encerrar a pendência, registrando o motivo e preservando o histórico |
| `job-searcher deliveries reconcile <id>` | Conferir o destino, vincular a referência existente ou registrar ausência comprovada antes de permitir nova tentativa |

## Testes de saída

- [ ] A1 aparece em `discovered` com origem `manual`, prazo e link conferidos no painel. Uma segunda execução não faz novo POST.
- [ ] A1 e B2 com URL idêntica ficam distintos localmente. Confirmar ambos no painel ou demonstrar o conflito em revisão sem perder o primeiro vínculo.
- [x] Simular criação remota seguida de timeout. Conferir entrega incerta, zero alertas antecipados e reconciliação sem recriar a vaga.
- [ ] Substituir o arquivo por uma retificação de prazo. Verificar duas versões vinculadas à mesma vaga, pendência de correção e nenhuma nova abertura.
- [x] Revisar uma vaga de 50 pontos e arquivar outra. Verificar autoria e motivo no histórico.

**Evidência** — registrar contagem local e remota, referência sanitizada e resultado da inspeção do painel. Deixar a notificação de teste isolada dos canais reais.

[Próximo · 06 — Alertas e retomada](06-alertas.md)
