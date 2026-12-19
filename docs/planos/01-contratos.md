# 01 · Validar coleta, classificação e alertas

[Índice](../../README.md) · [Contratos](../integracoes.md) · [Retomada](../retomada.md)

## Execução

- [x] **1.1** Confirmar acesso à API privada do Firecrawl e verificar HTML renderizado, Markdown e PDF original em amostras públicas. Ver [evidências](../firecrawl.md).
- [x] **1.2** Testar o contrato do Hermes com respostas simuladas, inclusive JSON inválido, saída truncada e evidências incompatíveis.
- [ ] **1.3** Confirmar no CT 106 um perfil isolado do Hermes, sem acesso a ferramentas, arquivos nem conversas pessoais. Conferir autenticação recusada sem chave e resposta estruturada com um edital sintético. Registrar somente os resultados sanitizados.
- [x] **1.4** Verificar com webhook simulado a confirmação da mensagem Discord, as menções desativadas e o tratamento de resposta perdida.

**Saída** — confirmar a classificação isolada antes de enviar trechos reais ao Hermes. Usar simulações enquanto o ambiente não estiver disponível. Ativar alertas reais somente com canal e preferências validados no piloto.

[Próximo · 02 — Base do coletor](02-base.md)
