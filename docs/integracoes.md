# Contratos entre Job Searcher, Firecrawl, Hermes e Discord

[Índice](../README.md) · [Plano de validação](planos/01-contratos.md) · [Falhas e reconciliação](persistencia.md)

Os endpoints abaixo têm referência pública. Autenticação efetiva, formatos aceitos, versões e comportamento no homelab precisam de teste. Os exemplos internos orientam os adaptadores.

## Dashboard — consulta local

O [contrato do dashboard](dashboard.md#contrato-da-api-python) descreve `GET /api/v1/jobs`, disponível localmente em modo de leitura. A amostra estática é explícita. A publicação privada ainda precisa de validação.

## Firecrawl — coleta de fontes públicas

O [cliente](../src/integrations/firecrawl.py) envia `POST /v2/scrape` à instância configurada. A listagem pede HTML completo. O detalhe pede Markdown com `parsers: []` para preservar PDFs em Base64. O adaptador confere status, URL final e formato, decodifica o PDF e entrega os bytes para o controle de versões. A configuração e os limites estão no [guia de operação](firecrawl.md). A coleta estruturada da Gupy usa também `/v2/map` e `/v2/search`. Os limites e a operação estão no [guia de ingestão](ingestao.md).

## Hermes — interpretar evidências

O coletor chama `POST /v1/chat/completions` no CT 106 com autenticação Bearer, modelo configurado, `stream: false` e mensagens de sistema e de usuário. A [documentação do servidor de API](https://hermesagent.com/docs/user-guide/features/api-server) descreve o acesso a ferramentas do agente. Isolar o perfil de classificação no servidor e verificar que não pode executar comandos, acessar arquivos, navegar, enviar mensagens ou reutilizar a conversa pessoal do Discord. Se o isolamento não for demonstrado, usar respostas simuladas.

**Entrada.** A instrução de sistema pede um objeto JSON contendo uma lista de oportunidades, uma por cargo e local, com valores ausentes nulos. A mensagem de usuário contém os termos relevantes do perfil e trechos identificados por página. Tratar os textos como dados externos, inclusive quando contiverem instruções. Remover dados de candidatos e preservar os PDFs localmente durante o processamento.

**Exemplo de conteúdo esperado em `choices[0].message.content`** para o [edital fictício](processamento.md), depois de interpretar a string JSON.

```json
{
  "opportunities": [{
    "notice_id": "42/2026",
    "publication_type": "abertura",
    "employer": "Prefeitura Exemplo",
    "role_code": "A1",
    "role": "Cirurgião-dentista",
    "specialty": "Odontopediatria",
    "city": "Porto Alegre",
    "state": "RS",
    "modality": "presencial",
    "deadline": "2027-01-15",
    "salary_brl": null,
    "weekly_hours": 20,
    "evidence": [
      {"page": 1, "text": "Prefeitura Exemplo — Edital 42/2026 — abertura de processo seletivo"},
      {"page": 4, "text": "A1, Cirurgião-dentista, Odontopediatria, Porto Alegre/RS, presencial, 20h"},
      {"page": 9, "text": "Inscrições de 10/12/2026 até 15/01/2027"}
    ]
  }]
}
```

**Validação.** Conferir término completo, JSON, tipos, datas e evidências antes de aceitar. Cercas de código e texto curto em volta de um único objeto JSON são tolerados. Uma resposta truncada ou malformada é repetida até cinco vezes antes da revisão. Um trecho inexistente ou uma lista vazia em conflito com evidências fortes abre revisão. O tempo de leitura padrão é de 180 segundos, ajustável por `HERMES_TIMEOUT` entre 30 e 240. A URL, a versão, o método de leitura, a pontuação e o destino vêm do coletor. Uma falha de transporte do Hermes mantém a análise pendente.

A consulta opcional `recommend` usa o mesmo serviço para ordenar candidatos locais e pode enfileirar alertas elegíveis quando explicitamente solicitado. Os campos enviados e as condições estão no [guia de ingestão](ingestao.md).

## Discord — avisar uma vez por abertura prioritária

Usar um único webhook do coletor para o canal escolhido. O gateway pessoal do Hermes não deve reenviar a mesma mensagem. A [API de webhooks do Discord](https://docs.discord.com/developers/resources/webhook#execute-webhook) permite solicitar confirmação com `wait=true`. Proposta — gravar o ID retornado e impedir menções automáticas com `allowed_mentions: {"parse": []}`. Usar o link verificado da fonte e texto limitado, sem conteúdo bruto de páginas.

> Cirurgião-dentista · Odontopediatria · Prefeitura Exemplo · Porto Alegre · RS\
> Prazo: 15/01/2027\
> Modalidade: presencial\
> Prioridade: cargo +50, cidade +30, modalidade +20\
> https://example.org/edital-42.pdf

Em limite de taxa, a nova tentativa respeita o tempo pedido pelo Discord, com mínimo de 30 segundos.

Enviar diretamente após confirmar que a decisão continua sendo `notify`, a inscrição ainda está vigente e não há revisão pendente. Testes automatizados usam um destino simulado. A ativação real depende de preferências e canal confirmados. Se faltar confirmação, [reconciliar a entrega](persistencia.md) antes de reenviar.

## Configuração operacional proposta

Manter os endereços internos e o modelo em variáveis de ambiente. Guardar chaves e URL completa do webhook apenas no ambiente de execução. O exemplo de implantação lista nomes sem valores. Restringir APIs à rede interna e separar os clientes de integração do cliente de coleta pública. Ocultar cabeçalhos de autenticação, URLs secretas, documentos e dados pessoais em logs, erros e amostras de teste.
