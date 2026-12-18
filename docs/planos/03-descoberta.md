# 03 · Obter os documentos de uma fonte

[Ordem de execução](../../README.md) · [Contrato dos conectores](../fontes-e-perfis.md)

[Evidências e limites desta etapa](../retomada.md)

**Entrada** — configuração, fila e armazenamento do plano 02. Começar por uma listagem HTML local com link para o edital fictício.

## Execução

- [x] **3.1** Usar o [Firecrawl](../firecrawl.md) para todas as leituras públicas. Conferir domínios, resolução pública, URL final, tamanho e tempo. Limitar concorrência por domínio. O isolamento das requisições internas do serviço fica no plano 07.
- [x] **3.2** Usar `discover` no HTML retornado pelo Firecrawl e `fetch` nos detalhes e anexos. Testar paginação limitada, ciclos, fragmentos, anexos, espera por JavaScript e lista vazia.
- [x] **3.3** Ligar agenda, `sources test` e `sources run`. Persistir lotes e tarefas antes de avançar o checkpoint. Revalidar páginas e anexos e enfileirar extração apenas para uma versão que ainda precise dela.
- [ ] **3.4** Identificar a página oficial de recrutamento do Hospital Vila Nova. Registrar data da inspeção, URL, domínios de anexos, plataforma, condições de acesso e método de descoberta. Verificar se a página cobre as vagas de interesse das UPAs.
- [ ] **3.5** Criar amostra sanitizada em `tests/fixtures/vila_nova/`. Reutilizar o adaptador se possível. Se a plataforma exigir outra estratégia pública, documentar a lacuna e testar a leitura via Firecrawl antes da ativação.

## Testes de saída

| Caso | Evidência esperada |
|---|---|
| Duas páginas com repetição de link e edital de título genérico | Uma referência por documento e todos os anexos válidos |
| Lista vazia reconhecida e depois seletor quebrado | Primeiro ciclo bem-sucedido, segundo com erro de layout e checkpoint preservado |
| Fonte desativada, uma com erro e outra saudável | Zero consultas agendadas à primeira e sucesso da última |
| Host inicial proibido ou URL final fora da lista | Bloqueio antes do envio da URL inicial ou rejeição do resultado redirecionado |
| Firecrawl indisponível | Falha registrada, sem consulta direta ou avanço do checkpoint |
| HTML inalterado, PDF trocado na mesma URL | Nova versão somente do PDF e tarefa de extração |
| Nova leitura com o mesmo SHA-256 | Verificação registrada sem repetir extração |

**Saída** — vincular resultados dos testes e relatório da inspeção real. Sem acesso público validado, manter Vila Nova desativado e seguir com o edital simulado. A demonstração real do MVP permanece pendente.

[Próximo · 04 — Classificação](04-classificacao.md)
