# 03 · Obter os documentos de uma fonte

[Ordem de execução](../../README.md) · [Contrato dos conectores](../fontes-e-perfis.md)

[Evidências e limites desta etapa](../retomada.md)

**Entrada** — configuração, fila e armazenamento do plano 02. Começar por uma listagem HTML local com link para o edital fictício.

## Execução

- [x] **3.1** Implementar o cliente HTTP compartilhado. Definir limites de tempo, tamanho, redirecionamentos e concorrência por domínio. Validar esquema, host permitido e destino público na conexão e em cada redirecionamento. Recusar endereços locais, privados e de metadados. Respeitar regras de acesso do portal.
- [x] **3.2** Implementar `discover` e `fetch` do HTML configurável, com paginação limitada, detecção de ciclos, anexos e indicação de lista vazia. Preservar links de origem e destino.
- [x] **3.3** Ligar agenda, `sources test` e `sources run`. Persistir lotes e tarefas antes de avançar o checkpoint. Revalidar páginas e anexos e enfileirar extração apenas para uma versão que ainda precise dela.
- [ ] **3.4** Identificar a página oficial de recrutamento do Hospital Vila Nova. Registrar data da inspeção, URL, domínios de anexos, plataforma, condições de acesso e método de descoberta. Verificar se a página cobre as vagas de interesse das UPAs.
- [ ] **3.5** Criar amostra sanitizada em `tests/fixtures/vila_nova/`. Reutilizar o adaptador se possível. Se a plataforma exigir outra estratégia pública, documentar a lacuna e testar o adaptador necessário antes da ativação.

## Testes de saída

| Caso | Evidência esperada |
|---|---|
| Duas páginas com repetição de link e edital de título genérico | Uma referência por documento e todos os anexos válidos |
| Lista vazia reconhecida e depois seletor quebrado | Primeiro ciclo bem-sucedido, segundo com erro de layout e checkpoint preservado |
| Fonte desativada, uma com erro e outra saudável | Zero consultas agendadas à primeira e sucesso da última |
| Redirecionamento para host externo não autorizado ou endereço privado | Bloqueio antes da requisição ao destino |
| HTML inalterado, PDF trocado na mesma URL | Nova versão somente do PDF e tarefa de extração |
| `304` ou `200` com o mesmo hash | Verificação registrada sem repetir extração |

**Saída** — vincular resultados dos testes e relatório da inspeção real. Sem acesso público validado, manter Vila Nova desativado e seguir com o edital simulado. A demonstração real do MVP permanece pendente.

[Próximo · 04 — Classificação](04-classificacao.md)
