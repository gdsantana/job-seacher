# ADR-001: Manter o coletor independente do JobOps

## Status
Accepted — decisão do handoff, integração pendente de teste\
Date: 2026-12-18\
Authors: autoria não indicada no [handoff do projeto](../../../handoff-vagas-odontologia-v2.md), seções 1, 5 e 7

## Context
O JobOps já é o painel escolhido. As fontes locais exigem leitura de editais, OCR, evidências por página e tratamento de retificações. A mesma publicação pode interessar a vários perfis.

O coletor precisa conseguir retomar uma análise durante indisponibilidade do Hermes ou do painel. Uma requisição interrompida também pode ter sido recebida pelo destino.

## Decision drivers
1. Preservar a identidade da vaga e o histórico ao repetir a coleta.
2. Compartilhar extração entre perfis e manter as regras verificáveis.
3. Atualizar o JobOps sem manter alterações locais no produto.

## Options considered

### Option A: Coletor Python com SQLite e API de importação
- **What**: processar e decidir localmente, publicando somente vagas aprovadas.
- **Pros**: isola OCR e permite retomar cada entrega.
- **Cons**: exige reconciliação quando se perde a confirmação.
- **Cost to implement**: medium
- **Cost to reverse**: medium
- **Operational footprint**: um serviço e um volume adicionais.

### Option B: Implementar o fluxo dentro do JobOps
- **What**: manter conectores, OCR, perfis e histórico junto ao painel.
- **Pros**: reduz a comunicação entre processos para a importação.
- **Cons**: acopla regras e implantação ao ciclo de atualização do projeto externo.
- **Cost to implement**: high
- **Cost to reverse**: high
- **Operational footprint**: manutenção das alterações a cada atualização.

### Option C: Manter a coleta manual
- **What**: consultar os sites e cadastrar as vagas individualmente.
- **Pros**: dispensa infraestrutura adicional.
- **Cons**: mantém o trabalho de acompanhar anexos, prazos e repetições.
- **Cost to implement**: low
- **Cost to reverse**: low
- **Operational footprint**: acompanhamento humano recorrente.

## Decision
Adotar a opção A.

O SQLite garante consistência local entre decisão e trabalho pendente. A consistência com JobOps e Discord é eventual. Durante uma falha, a vaga pode estar visível no painel enquanto o aviso ainda aguarda confirmação.

O coletor guarda o identificador remoto quando disponível. Uma resposta perdida exige conferência antes de repetir o envio. Essa separação permite atualizar o clone e testar o contrato sem migrar os dados do coletor.

## Consequences
- **Positive**: uma nova configuração reaproveita documentos e evidências.
- **Negative**: uma colisão de URL no painel pode exigir revisão humana.
- **Neutral**: o painel e o coletor mantêm agendas e notas próprias.

## Exit criteria
Rever a integração se a versão testada impedir a importação de campos essenciais ou se as colisões entre cargos do mesmo edital excederem a capacidade de revisão manual. Rever o SQLite se, após limitar OCR e encurtar transações, a fila continuar crescendo entre ciclos por contenção de escrita medida no piloto.

## Related
- [Teste do contrato](../../planos/01-contratos.md)
- [Modelo de consistência e recuperação](../../persistencia.md)
