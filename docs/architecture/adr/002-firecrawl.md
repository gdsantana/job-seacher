# 002 · Firecrawl como único motor de coleta web

**Decisão aceita em 18/12/2026.** Aplica-se a todas as fontes e amostras do Job Searcher. A busca nativa do JobOps continua independente.

## Motivo

Na listagem do Sesc, a leitura direta encontrou zero cartões. Com cinco segundos de espera o Firecrawl renderizou 46. Na Prefeitura, em três consultas por método, ambos localizaram os mesmos 23 links para PDFs. A mediana foi de 0,30 s no acesso direto e 4,70 s no Firecrawl. A frequência prevista das coletas permite aceitar essa diferença para manter um único caminho de acesso. Essa amostra não mede disponibilidade em produção.

## Responsabilidades

- O Firecrawl acessa as URLs, executa JavaScript e devolve o conteúdo. Uma fonte incompatível fica pendente, sem segundo cliente de scraping.
- O Job Searcher escolhe as fontes, os links e os anexos. Conserva a procedência, processa o material recebido, seleciona trechos e aplica filtros e regras de identidade. Os PDFs originais permitem verificar cada página e executar OCR local.
- O Hermes interpreta evidências. O coletor valida as respostas e controla revisão, importação e alertas conforme a [decisão sobre o JobOps](001-coletor-independente.md).

## Consequências

Uma indisponibilidade do Firecrawl interrompe novas leituras. A fila separa coleta, processamento de versões existentes e entrega. A validação da URL inicial e da URL final no coletor não controla cada requisição intermediária do navegador. Antes do piloto, testar o isolamento de rede do serviço e seus limites de recursos. Registrar os resultados no [plano 07](../../planos/07-piloto.md).

Reavaliar a decisão se houver perda de conteúdo, indisponibilidade ou consumo de recursos incompatível com o intervalo das fontes. Ver [operação e migração](../../firecrawl.md).
