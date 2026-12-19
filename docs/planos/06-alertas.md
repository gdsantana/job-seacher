# 06 · Notificar e demonstrar a retomada

[Ordem de execução](../../README.md) · [Contrato do Discord](../integracoes.md) · [Recuperação](../persistencia.md)

[Evidências e limites desta etapa](../retomada.md)

**Entrada** — oportunidade prioritária do [plano 05](05-oportunidades.md). Usar um receptor simulado de webhook e começar com banco e destinos de teste conhecidos. Manter envios reais desativados.

## Execução

- [x] **6.1** Implementar a mensagem consolidada por vaga, com motivo, município, instituição, cargo, prazo e fonte original. Conferir prioridade, vigência e versão do documento imediatamente antes de enviar.
- [x] **6.2** Registrar confirmação e referência externa. Implementar espera para falha transitória comprovada, revisão após esgotamento e reconciliação de envio incerto.
- [x] **6.3** Executar a mesma listagem duas vezes, reiniciando o coletor entre elas. Usar o [edital 42/2026](../processamento.md) e medir totais acumulados no coletor e nos destinos.

| Execução | Versões do PDF | OCR da página 4 | Classificações | Vagas no SQLite | Alertas recebidos no simulador |
|---|---:|---:|---:|---:|---:|
| Primeira coleta | 1 | 1 | 1 | 1 | 1 |
| Segunda coleta | 1 | 1 | 1 | 1 | 1 |

Conferir também uma vaga de 65 pontos. Ela deve ficar salva localmente sem produzir aviso.

## Interrupções a reproduzir separadamente

| Interrupção | Resultado exigido |
|---|---|
| Hermes indisponível depois do OCR | Retomar a análise com texto salvo, sem nova extração |
| Queda após reservar tarefa local | Recuperar a reserva vencida e concluir a etapa uma vez |
| Queda após gravar a oportunidade e a intenção de envio | Encontrar o alerta pendente ao reiniciar |
| Webhook recusa temporariamente a entrega | Repetir só a notificação |
| Discord recebe e a confirmação se perde | Reconciliar antes de reenviar |
| Prazo vence durante a espera | Suprimir o alerta e registrar o motivo |

**Saída** — guardar as contagens observadas e a transição de estados de cada falha. Demonstrar o cenário completo em ambiente controlado. A confirmação no canal real pertence ao plano 07.

[Próximo · 07 — MVP e piloto](07-piloto.md)
