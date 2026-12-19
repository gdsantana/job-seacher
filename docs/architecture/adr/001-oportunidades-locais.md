# 001 · Oportunidades locais e avisos diretos

**Decisão aceita em 19/12/2026.** O backend Python é o dono do acervo. Cada oportunidade tem uma identidade no SQLite, com versões dos documentos, evidências, avaliações por perfil e histórico de revisão. O link original permite conferir a publicação.

## Regras

- Dois cargos no mesmo edital podem ter a mesma URL. Identificar a vaga por instituição, edital, cargo, especialidade e localidade. Encaminhar dados insuficientes para revisão.
- As decisões são `archive`, `review`, `keep` e `notify`. Uma aprovação manual elegível resulta em `keep`. O registro local é suficiente para consultar a oportunidade.
- Só `notify` pode gerar um aviso de abertura no Discord. A decisão e a intenção de envio são gravadas juntas. O processo verifica novamente o perfil, a versão, o prazo e as revisões antes de enviar.
- A entrega é independente da leitura da vaga. Se a resposta do webhook se perder, reconciliar pelo ID da mensagem antes de reenviar.

## Consequências

A operação depende de preservar e restaurar o volume SQLite. Os segredos permanecem no backend. O canal é opcional e sua indisponibilidade não impede o armazenamento das vagas. Ao configurar o webhook, conferir as entregas pendentes que ainda possam estar vigentes.

Ver [processamento](../../processamento.md), [persistência](../../persistencia.md) e [contratos](../../integracoes.md).
