# Persistência e recuperação

[Índice](../README.md) · [Base do coletor](planos/02-base.md) · [Testes de retomada](planos/06-alertas.md)

O SQLite é privado do coletor e reside em volume persistente. Abaixo estão as responsabilidades lógicas para orientar as migrações. O esquema físico e os nomes de estados são propostas.

## Quatro perguntas diferentes

| Pergunta | Dados a preservar | Regra de repetição |
|---|---|---|
| Já consultei este endereço? | Fonte, documento, URL canônica, origem, links de anexos, última consulta e status da página | Documento por fonte e URL canônica. Preservar parâmetros que alterem o conteúdo. |
| Já li esta publicação? | Versão, SHA-256 dos bytes do PDF ou do Markdown devolvido pelo Firecrawl, texto por página, método, data e caminho temporário | Único por documento e hash. Se o hash se repetir, reaproveitar extração. |
| É a mesma vaga? | Instituição, edital, código do cargo, especialidade, município/UF, histórico de prazos e evidências | Identidade de negócio independente da URL e do perfil. Uma versão pode originar muitas vagas. |
| Já publiquei este evento? | Vaga, canal, evento, estado, tentativas, referência remota e motivo | Único por `(vaga, canal, evento)`. Para a abertura, uma importação no JobOps e no máximo um alerta confirmado no Discord. |

**Identidade proposta.** Combinar instituição normalizada, número e ano do edital, código de cargo e município/UF. Distinguir especialidades se o código for compartilhado. Sem código, usar cargo e especialidade quando inequívocos. Na falta de identidade confiável, inclusive para clínicas sem número de edital, manter candidato em revisão. Não fundir vagas apenas por título ou URL. Guardar o vínculo decidido pelo operador.

**Retificação.** Anexar a versão e as evidências à vaga anterior, preservar os valores substituídos e suspender entregas afetadas. Se houver mudança de prazo, revisar a correção no painel. Até comprovar a edição na versão instalada, não fazer nova importação nem emitir um segundo aviso de abertura.

## O que permite reprocessar

- **Fonte** mantém o checkpoint e o último sucesso. Avançar o checkpoint junto com a gravação durável das referências e tarefas de busca. Uma falha antes desse ponto permite repetir o lote. Uma falha posterior permite retomar o documento pendente.
- **Versão** mantém texto suficiente para novas buscas. Se houver anexos, associar as versões que compõem cada análise. Registrar a versão atualmente observada, inclusive se um arquivo antigo voltar a ser servido.
- **Análise** guarda resultado validado, versões de entrada, trechos e critérios semânticos enviados. Reutilizar a resposta quando a entrada semântica e o contrato forem iguais. Uma alteração só de pesos ou limiares recalcula a decisão local. Novos termos podem exigir outro recorte e outra classificação, sem novo download ou OCR.
- **Evidência** associa vaga, versão, página ou seção, trecho e método. Preservar também a referência do erro para revisão quando a leitura falhar antes de identificar a vaga.
- **Perfil e correspondência** guardam a configuração efetiva e `MATCH` único por `(vaga, perfil, versão da configuração)`. Guardar a decisão vigente nesse registro. Anexar ao histórico a análise, data, pontos, motivo e decisão anterior quando o documento ou o prazo mudar sob a mesma configuração.
- **Revisão** identifica a pendência, o autor, a data, a ação e o motivo. Reavaliar dados corrigidos pelas mesmas regras antes de liberar efeitos externos.

## Agenda, fila e entrega

1. Consultar via Firecrawl e comparar o SHA-256 por documento. Reconsultar os anexos conhecidos mesmo se a listagem estiver igual. As colunas antigas de ETag e Last-Modified permanecem por compatibilidade e ficam nulas após uma nova leitura. O primeiro Markdown pode criar uma nova versão de uma página antes armazenada como HTML.
2. Persistir em transação curta o resultado de uma etapa com a tarefa seguinte ou a intenção de entrega. Impedir tarefas ativas duplicadas para a mesma etapa e entrada. Uma tarefa guarda etapa, alvo, estado, tentativas, próxima execução, titular e vencimento da reserva e último erro sanitizado.
3. Reservar uma tarefa elegível de forma atômica. Fazer HTTP, OCR e análise fora da transação. Renovar a reserva de trabalho longo e só aceitar conclusão do titular vigente. Reservas vencidas de processamento local podem voltar à fila.
4. Antes do envio externo, persistir `em_envio`. Ao confirmar JobOps, gravar o vínculo remoto e criar a entrega Discord elegível na mesma transação. Se a reserva vencer durante o envio, tratar como incerta. Não repetir um POST apenas porque o processo reiniciou.

| Resultado observado | Próxima ação |
|---|---|
| Erro transitório sem efeito remoto, limite de taxa ou Hermes indisponível | Reagendar só a etapa, respeitar a espera indicada pelo serviço ou usar espera crescente com teto e limite de tentativas. Ao esgotar, revisar. |
| Layout inesperado, autorização negada ou contrato inválido | Registrar diagnóstico, conter a falha na fonte ou integração afetada e corrigir antes de repetir. |
| Confirmação de criação ou mensagem perdida | Marcar `incerta` e conferir o destino por referência, instituição, cargo, edital e link. Vincular a entrega encontrada ou liberar nova tentativa apenas após comprovar ausência. |
| Múltiplos resultados ou destino sem consulta confiável | Manter pendente para conferência humana. Não inferir sucesso nem ausência. |
| Discord recusou o envio de forma comprovada | Corrigir ou reagendar só a notificação. Preservar a importação confirmada. |

A restrição local de unicidade evita duas intenções para o mesmo evento. A entrega remota depende da confirmação ou reconciliação. Uma restauração de backup também exige reconciliar o intervalo posterior à cópia antes de retomar os envios.
