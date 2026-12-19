# 05 · Consolidar oportunidades e revisar decisões

[Índice](../../README.md) · [Decisão de armazenamento](../architecture/adr/001-oportunidades-locais.md) · [Operação](../retomada.md)

**Entrada** — as evidências e os resultados por perfil do [plano 04](04-classificacao.md). Usar SQLite temporário e respostas simuladas.

## Execução e aceite

- [x] **5.1** Guardar uma vaga por identidade, com URL da fonte, prazo, pontuação e evidências. O mesmo cargo em duas fontes ou perfis compartilha o registro e conserva a relação com as versões.
- [x] **5.2** Separar a decisão de manter a vaga (`keep`) da de notificar (`notify`). A primeira não gera entrega. A segunda registra no máximo uma intenção por abertura. Um webhook ausente mantém o aviso pendente.
- [x] **5.3** Listar revisões com evidência sanitizada. Aprovar apenas vagas elegíveis e vigentes. Registrar autor, ação e justificativa. Aprovação manual não aumenta a prioridade.
- [x] **5.4** Suspender o alerta se o documento for substituído ou o perfil mudar. Reavaliar os dados. Mudança de prazo ou de tipo de publicação requer revisão.

Rode `uv run pytest -q tests/test_pipeline.py tests/test_review.py tests/test_delivery.py`. Confira também as [variações do edital 42/2026](../processamento.md) antes do piloto.

[Próximo · 06 — Alertas e retomada](06-alertas.md)
