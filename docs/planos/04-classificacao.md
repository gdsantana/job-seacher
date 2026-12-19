# 04 · Extrair, classificar e decidir

[Ordem de execução](../../README.md) · [Regras e exemplo](../processamento.md) · [Hermes](../integracoes.md)

[Evidências e limites desta etapa](../retomada.md)

**Entrada** — documentos versionados do plano 03 e respostas de teste do Hermes. Usar o relógio e o perfil completo do exemplo. Manter o webhook do Discord desligado.

## Execução

- [x] **4.1** Criar amostras sintéticas de HTML, PDF textual, PDF misto e imagem em português. Implementar extração por página, OCR seletivo e registro do método. Processar só uma página de OCR por vez sem bloquear a agenda.
- [x] **4.2** Aplicar normalização, filtros e recorte de evidências. Cobrir contexto de tabela e datas em páginas diferentes. Guardar texto mesmo quando o perfil atual não encontrar candidatos.
- [x] **4.3** Implementar o cliente Hermes com o contrato do plano 01. Validar a resposta e associar evidências às versões corretas. Distinguir falha transitória de resposta inconclusiva.
- [x] **4.4** Resolver identidade, classificar o tipo de publicação e verificar prazo. Calcular pontos por perfil e consolidar as decisões. Persistir resultados e intenções de alerta sem despachá-las.

## Testes de saída

- [x] No edital 42/2026, verificar OCR na página 4, leitura textual nas páginas 1 e 9, jornada de 20h, salário nulo, nota 100 e uma intenção de alerta.
- [x] Simular dois cargos e duas cidades. Preservar cada combinação publicada, sem criar combinações inexistentes. Uma exclusão deve afetar só o cargo correspondente.
- [x] Testar os limites 39/40, 59/60 e 84/85 diretamente na regra de decisão. Em seguida testar o cálculo com os pesos configurados.
- [x] Avançar o relógio para depois do prazo. Testar também resultado, convocação e homologação. Nenhum desses casos pode gerar publicação de abertura.
- [x] Enviar para revisão casos com OCR ilegível, cidade ou prazo incerto, perfil incompleto, JSON inválido e evidência inventada. Instruções presentes no documento não podem alterar o destino.
- [x] Repetir a coleta inalterada. Os contadores de OCR e chamadas de classificação devem permanecer iguais. Alterar apenas pesos e conferir a nova decisão sem invocar o modelo.

**Evidência** — anexar relatório por página e por cargo com decisões, motivos e contagem de chamadas. Distinguir teste simulado de execução contra o classificador validado.

[Próximo · 05 — Oportunidades e revisão](05-oportunidades.md)
