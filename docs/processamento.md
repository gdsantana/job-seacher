# Do documento à decisão

[Índice](../README.md) · [Configuração](fontes-e-perfis.md) · [Plano 04](planos/04-classificacao.md)

## 1. Extrair uma vez por versão

1. Pedir ao Firecrawl o Markdown da página ou os bytes do PDF e preservar a URL de origem. Abrir anexos de editais genéricos mesmo sem menção à profissão no título.
2. Em PDF, usar PyMuPDF página a página. Avaliar a parte que contém os dados. Um cabeçalho legível pode esconder uma tabela digitalizada. Usar Tesseract em português na região ou página necessária e nas imagens avulsas.
3. Salvar o texto original útil, método e página a partir de 1. Para páginas web, registrar o Markdown com método `firecrawl` e página lógica 0. A leitura de HTML bruto continua disponível para versões antigas já enfileiradas. Preservar a ligação ao documento e à versão. Limitar bytes, páginas, tempo e memória. Em página com texto, uma imagem ilegível não descarta o documento: a página recebe o método `ocr_partial`. Imagens sem palavras, como brasões, são ignoradas. Uma página só de imagem ilegível fica sem texto, com `ocr_unreadable`. Se um documento com leitura parcial não tiver indícios do perfil, abrir revisão. Tesseract ausente, falha do processo ou limite de tempo ainda rejeitam o documento inteiro.
4. Gerar uma representação de busca sem variação de caixa, acento ou hífen. Preservar o original para evidência. Aplicar os termos dos perfis ativos e procurar contexto como concurso, contratação, credenciamento e processo seletivo. Sem indício em leitura confiável, arquivar com motivo e manter texto para novos perfis.

## 2. Separar os cargos e validar a abertura

Agrupar trecho do cargo, cabeçalho da tabela, instituição, município, remuneração e cronograma, mesmo em páginas diferentes. Enviar ao [Hermes](integracoes.md) apenas os trechos relevantes e critérios de busca, com até 40.000 caracteres por documento. Páginas longas são recortadas em volta dos termos. Números de CPF são mascarados, e somente listas de candidatos são descartadas. Solicitar um item por cargo, especialidade e local. Aplicar exclusões a cada item do perfil, preservando os demais cargos do edital.

O coletor confere os tipos e procura cada trecho na página indicada. Ausência de salário, jornada ou modalidade resulta em `null` e não descarta a vaga. Aceitar datas por extenso, como “15 de janeiro de 2027”. Exigir evidências para os fatos usados na decisão. Avaliar as condições abaixo antes de pontuar.

| Situação | Destino |
|---|---|
| Resultado, convocação, homologação ou inscrição comprovadamente encerrada | Arquivar com motivo, sem alerta |
| Inscrição futura | Revisar e reavaliar automaticamente na data de início, sem nova chamada ao Hermes |
| Retificação | Vincular à vaga anterior, guardar o novo texto e revisar alterações. Se o vínculo for incerto, revisar antes de qualquer envio. |
| Cargo sem relação com o perfil ou exclusão aplicável ao cargo | Arquivar a correspondência daquele perfil |
| Evidências conflitantes, localização ausente, prazo ambíguo, OCR ruim ou identidade duvidosa | Revisar antes de aprovar |
| Perfil incompleto e oportunidade plausível | Revisar, mesmo com nota potencialmente alta |
| Abertura com inscrição vigente e dados comprovados | Pontuar por perfil |

Comparar datas em `America/Sao_Paulo`. Proposta para prazo com dia explícito e sem hora — considerar a data inclusiva até o fim do dia local. Respeitar o horário informado quando houver. Nunca completar ano ou fuso contraditório por suposição. Conferir novamente a vigência antes de publicar ou repetir uma entrega pendente.

## 3. Pontuar e consolidar

Usar o maior peso de cargo aplicável, somar região preferida e modalidade aceita. Modalidade não informada, ou perfil sem restrição de modalidade, mantém os pontos, e o alerta indica “não informada”. As exclusões do perfil consideram apenas cargo e especialidade. Guardar os componentes e a justificativa. Os números são valores iniciais configuráveis.

| Cargo | Região | Modalidade | Total | Decisão |
|---|---|---|---|---|
| Prioritário, 50 | 30 | 20 | 100 | Guardar e avisar no Discord (85–100) |
| Geral, 35 | 30 | 20 | 85 | Guardar e avisar no Discord (85–100) |
| Geral, 35, modalidade fora da lista aceita | 30 | 0 | 65 | Guardar sem aviso (60–84) |
| Prioritário, 50 | 0 | 0 | 50 | Revisar (40–59) |
| Geral, 35 | 0 | 0 | 35 | Arquivar (0–39) |

Uma região conhecida fora da preferência soma zero. Informação geográfica ambígua exige revisão. Calcular cada decisão com os limiares do próprio perfil. Consolidar por identidade de vaga. Entre perfis válidos, uma aprovação basta para manter a vaga e uma prioridade basta para avisar. Registrar todos os perfis correspondentes. Uma inconsistência na própria vaga bloqueia a publicação para todos. Usar uma entrega por vaga, canal e evento, inclusive ao reavaliar perfis.

## 4. Exemplo reproduzível — edital 42/2026

Fixar o relógio em **18/12/2026 às 10h de Porto Alegre**. Usar o perfil de teste completo e a fonte `prefeitura_exemplo`. A listagem diz apenas “Processo seletivo 42/2026”. O anexo fictício está em `https://example.org/edital-42.pdf`.

| Página | Conteúdo de teste | Método esperado |
|---|---|---|
| 1 | Prefeitura Exemplo — Edital 42/2026 — abertura de processo seletivo | Texto |
| 4 | Tabela em imagem sob cabeçalho textual — A1, Cirurgião-dentista, Odontopediatria, Porto Alegre/RS, presencial, 20h | OCR da tabela |
| 9 | Inscrições de 10/12/2026 até 15/01/2027 | Texto |

Esperar uma abertura, salário desconhecido, jornada de 20h, nota `50 + 30 + 20 = 100` e uma oportunidade local. As evidências devem permitir localizar as páginas 4 e 9. O aviso inclui a razão da prioridade e o prazo. Repetir sem mudanças deve acrescentar apenas o registro da verificação.

**Variações para testar isoladamente** — adicionar ao mesmo PDF o cargo B2 de cirurgião-dentista generalista em Porto Alegre, presencial e com o mesmo prazo (85 pontos), substituir o prazo por uma retificação na mesma URL, alterar o relógio para 16/01/2027 e incluir um segundo perfil compatível. Os resultados esperados estão nos [planos 04](planos/04-classificacao.md), [05](planos/05-oportunidades.md) e [07](planos/07-piloto.md).
