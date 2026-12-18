# 08 · Expandir uma instituição por vez

[Ordem de execução](../../README.md) · [Backlog de fontes](../fontes-e-perfis.md)

**Entrada** — piloto com três instituições e relatório do plano 07. Esta etapa fica fora do aceite do MVP.

## Sequência sugerida

- [ ] **8.1** Inspecionar Senac-RS, Senai-RS e Sesc-RS. O Sesc e o Senac compartilham a plataforma. A [amostra do Sesc](../firecrawl.md) está validada em Porto Alegre. Faltam validação separada do Senac e inspeção do Senai.
- [ ] **8.2** Avaliar SESI-RS, Fecomércio-RS e FIERGS com o mesmo procedimento. Preservar um ID por instituição mesmo em portais compartilhados.
- [ ] **8.3** Aplicar o procedimento a prefeituras, hospitais, clínicas e notícias. Para agregadores, testar o vínculo notícia → edital original e a deduplicação por identidade da oportunidade.

## Critério por fonte

1. Registrar instituição, URL oficial, data, domínios permitidos, formato e condições de acesso. Deixar desativada se faltar confirmação.
2. Testar seletores e espera via Firecrawl. Se a resposta for insuficiente, preservar a fonte desativada e registrar a lacuna. Avaliar outros formatos do mesmo motor.
3. Testar paginação, lista vazia, layout quebrado, anexos, nova versão na mesma URL e isolamento de falhas. Executar uma consulta de amostra sem publicar.
4. Comparar os resultados com a página original. Habilitar uma fonte por vez e acompanhar o impacto em fila, memória, erros e relevância frente ao piloto.

**Saída** — registrar para cada fonte a decisão de ativar, manter pendente ou descartar, com justificativa e evidência. Não ampliar concorrência sem medições. A leitura de vagas nativas do JobOps exige avaliação própria de escopo e recursos.

[Voltar ao índice](../../README.md)
