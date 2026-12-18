# Contratos entre Job Searcher, Firecrawl, Hermes, JobOps e Discord

[Índice](../README.md) · [Plano de validação](planos/01-contratos.md) · [Falhas e reconciliação](persistencia.md)

Os endpoints abaixo têm referência pública. Autenticação efetiva, formatos aceitos, versões e comportamento no homelab precisam de teste. Os exemplos internos orientam os adaptadores.

## Firecrawl — coleta de fontes públicas

O [cliente](../src/integrations/firecrawl.py) envia `POST /v2/scrape` à instância configurada. A listagem pede HTML completo. O detalhe pede Markdown com `parsers: []` para preservar PDFs em Base64. O adaptador confere status, URL final e formato, decodifica o PDF e entrega os bytes para o controle de versões. A configuração e os limites estão no [guia de operação](firecrawl.md). A amostra Gupy usa também `/v2/map` e `/v2/search`.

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

**Validação.** Conferir término completo, JSON, tipos, datas e evidências antes de aceitar. Uma resposta truncada, um trecho inexistente ou uma lista vazia em conflito com evidências fortes abre revisão. A URL, a versão, o método de leitura, a pontuação e o destino vêm do coletor. Uma falha de transporte do Hermes mantém a análise pendente.

## JobOps — apresentar a vaga

Clonar o [projeto oficial](https://github.com/DaKheera47/job-ops) em diretório separado e testar uma revisão identificável. A referência 0.10.0 do handoff é um ponto de partida. Registrar a revisão e fixar a imagem que passou nos testes.

A [documentação de importação manual](https://github.com/DaKheera47/job-ops/blob/main/docs-site/docs/extractors/manual.md) descreve `POST /api/manual-jobs/import` com `skipTailoring: true`. O resultado esperado é origem `manual` e estado `discovered`, sem pontuação por LLM ou geração de currículo nessa importação. Enviar campos estruturados diretamente. Validar o corpo exato no clone antes de implementar o cliente.

| Dado do coletor | Uso no painel |
|---|---|
| Cargo, especialidade e código | Título que permita distinguir cargos no mesmo edital |
| Instituição e município/UF | Organização e localização |
| URL pública verificada | Link original. Preservar também a notícia de origem quando houver |
| Edital, prazo, modalidade, jornada, remuneração e páginas | Descrição legível com evidências e link. Omitir valores desconhecidos |
| Identificador da resposta | Vínculo local para diagnóstico e reconciliação, conforme o contrato observado |

Exemplo de descrição para conferir no painel.

> Prefeitura Exemplo · Edital 42/2026 · Cargo A1\
> Odontopediatria em Porto Alegre/RS · Presencial · 20h semanais\
> Inscrições até 15/01/2027. Cargo na página 4 e prazo na página 9.\
> [Edital original fictício](https://example.org/edital-42.pdf)

O teste de colisão precisa distinguir a repetição de A1 da criação de B2 no mesmo link. Se o painel só suportar uma vaga por URL, guardar ambas localmente e revisar o conflito. Não fabricar URLs, sobrescrever o primeiro cargo ou confirmar o segundo com o ID do primeiro.

## Discord — avisar uma vez por abertura prioritária

Usar um único webhook do coletor para o canal escolhido. O gateway pessoal do Hermes não deve reenviar a mesma mensagem. A [API de webhooks do Discord](https://docs.discord.com/developers/resources/webhook#execute-webhook) permite solicitar confirmação com `wait=true`. Proposta — gravar o ID retornado e impedir menções automáticas com `allowed_mentions: {"parse": []}`. Usar o link verificado da fonte e texto limitado, sem conteúdo bruto de páginas.

> **Odontopediatria · Prefeitura Exemplo · Porto Alegre/RS**\
> Inscrições até 15/01/2027. Prioridade pelo cargo, cidade e modalidade presencial.\
> [Consultar edital 42/2026](https://example.org/edital-42.pdf)

Enviar somente após confirmação da importação e nova verificação da vigência. Testes automatizados usam um destino simulado. A ativação real depende de preferências e canal confirmados. Para uma resposta perdida, aplicar a mesma política de entrega incerta do JobOps.

## Configuração operacional proposta

Manter os endereços internos e o modelo em variáveis de ambiente. Guardar chaves, credenciais do JobOps conforme o método validado e URL completa do webhook apenas no ambiente de execução. O exemplo de implantação lista nomes sem valores. Restringir APIs à rede interna e separar os clientes de integração do cliente de coleta pública. Ocultar cabeçalhos de autenticação, URLs secretas, documentos e dados pessoais em logs, erros e amostras de teste.
