# Dashboard de oportunidades

[Índice](../README.md) · [Decisão de arquitetura](architecture/adr/003-dashboard-react.md) · [Plano de entrega](planos/09-dashboard.md)

A tela permite comparar vagas, consultar o prazo e abrir a publicação original. Por padrão, consulta o SQLite existente pela API local. A amostra de quatro registros de 18/12/2026 é separada do banco e só aparece com `?demo=1`.

## Executar localmente

Na raiz, com Python 3.12+, uv, Node.js 24+ e npm, instale as dependências. Se ainda não houver banco, crie explicitamente o schema vazio. Para selecionar outro banco, coloque `--db CAMINHO` antes do subcomando, inclusive em `init-db`. O comando cria ou migra o schema, mas não importa a amostra. Para um banco existente, execute `init-db` antes de iniciar a API para migrar versões 1 e 2 para a versão 3. A API abre o banco em modo somente leitura e não migra nem cria arquivos. Veja o [procedimento de backup e migração](persistencia.md).

```sh
uv sync --frozen
uv run job-searcher --db data/jobs.sqlite init-db
uv run job-searcher --db data/jobs.sqlite api
```

Em outro terminal:

```sh
cd frontend
npm ci
npm test
npm run build
npm run dev -- --host 127.0.0.1
```

Abra a URL exibida pelo Vite. O proxy encaminha `/api/` para `127.0.0.1:8000`. A API roda separada do agendador e não exige Firecrawl, Hermes ou credenciais. O banco padrão é `data/jobs.sqlite`. Para outro caminho, passe `--db CAMINHO` antes do subcomando em ambos os comandos Python. Os dados persistem no arquivo SQLite entre reinícios. Um banco vazio retorna lista vazia. Banco ausente ou indisponível retorna erro 503, sem criar arquivo automaticamente. Para ver a amostra, acrescente `?demo=1` à URL. Para conferir o build, execute `npm run preview -- --host 127.0.0.1` com a API ativa.

## Importar relatórios locais

A ingestão offline importa relatórios JSON já coletados, sem acesso à rede ou envio de alertas. A [coleta estruturada](ingestao.md) é uma alternativa separada. Os arquivos abaixo são locais, ignorados pelo Git e não são distribuídos com o projeto. O comando cria ou atualiza o banco indicado. `--dry-run` processa em memória sem gravar no arquivo indicado.

```sh
uv run job-searcher --db data/validacao-ingestao.sqlite ingest --file data/firecrawl-poa.json --file data/sesc-poa.json --file data/vaga-poa-cp-871.json
uv run job-searcher --db data/validacao-ingestao.sqlite api
```

Acrescente `--dry-run` ao comando de ingestão para simular em memória sem gravar no banco. Acrescente `--all-roles` para incluir cargos sem correspondência no perfil. Nos arquivos de validação, o perfil padrão de odontologia aceita três vagas e ignora a do Sesc. Com `--all-roles`, entram quatro, sendo três a conferir e uma encerrada. A situação é calculada no momento da consulta e pode mudar com o tempo. Use o mesmo `--db` na ingestão e na API. Reinicie a API após alterar a configuração da Gupy para relê-la.

Os relatórios aceitos seguem o formato das três amostras de abertura indicadas acima. No YAML atual, a Gupy permite apenas o domínio `oralsin.gupy.io`. A correspondência usa palavras-chave e exclusões dos perfis ativos para a fonte. Ela não aplica todas as regras de decisão do coletor. Reimportações preservam a identidade e ignoram dados mais antigos. Uma edição com o mesmo instante de coleta e conteúdo diferente causa erro. Gere um novo instante para uma nova coleta. Registros arquivados manualmente e registros vindos de outro fluxo ficam protegidos contra sobrescrita. Registros aprovados são atualizados conforme as regras de [persistência](persistencia.md). A reconciliação de uma entrega pode continuar. O perfil associado não integra o conteúdo da publicação. O histórico guarda versões anteriores dos campos normalizados quando mudam, e não o relatório bruto completo.

Uma mudança entre dois prazos conhecidos, quando o novo prazo está vigente, fica a conferir até uma coleta posterior confirmar a mesma data sem conflito. Repetir o mesmo arquivo não confirma a mudança. Um prazo antes ausente e agora válido pode ser aceito. Prazo ausente ou contraditório continua a conferir. Encerramento explícito sem conflito aparece como encerrado. A ingestão offline abre revisão quando o prazo precisa de conferência, mas não envia alertas.

## Fluxo da tela

1. A lista mostra cargo, instituição, cidade, fonte e situação. Os filtros de situação exibem a contagem após a busca e a escolha da fonte. Os números representam oportunidades únicas.
2. Buscar por cargo, instituição ou cidade, ignorando caixa e acentos. Todos os termos precisam aparecer no registro. Combinar com uma fonte específica e selecionar uma situação.
3. Selecionar uma oportunidade. No computador o detalhe fica à direita. No celular a tela dedicada inclui retorno à lista com os filtros preservados. O detalhe mostra local, modalidade, contrato, remuneração, prazo e observação.
4. Abrir a publicação em nova aba. Se o endereço não for HTTP(S) válido ou contiver credenciais, desabilitar a navegação. O botão de voltar e os filtros devem funcionar pelo teclado.
5. Se não houver correspondências, oferecer a limpeza dos filtros. Diferenciar lista vazia de erro de carregamento, coleta com falha, fonte ainda não consultada e indisponibilidade da API.
6. A tela mostra a última coleta separada do horário da consulta e nomeia fontes com problema. Ela se atualiza a cada cinco minutos enquanto visível e ao voltar à aba, sem perder filtros ou seleção.

### Como interpretar a amostra

| Situação | Registros | Motivo |
|---|---:|---|
| Abertas | 0 | Não há abertura com prazo futuro confirmado na amostra. |
| A conferir | 3 | Duas vagas da Gupy têm prazos divergentes. O anúncio administrativo do Sesc não informou o prazo na coleta e foi incluído para testar o portal. |
| Encerradas | 1 | O cronograma do concurso 871 da Prefeitura indicou encerramento em 23/06/2026. |

A amostra contém dados reduzidos das provas de coleta. A tela não depende dos arquivos ignorados em `data/`. A amostra não representa o conteúdo do banco.

## Organização do frontend

| Caminho em `frontend/` | Responsabilidade |
|---|---|
| `src/main.tsx` | Carregar a API ou amostra explícita, CSS do Radix Themes, estilos da aplicação e o componente `Theme`. Injetar dados na tela. |
| `src/Dashboard.tsx` | Exibir lista, contagens, filtros, detalhe e mensagem de resultado vazio. |
| `src/jobs.ts` | Definir o modelo de leitura, a busca e os formatos de URL e prazo. |
| `src/sources.ts` | Resumir a situação das fontes e as mensagens de lista vazia. |
| `src/refresh.ts` | Atualização periódica sem consultas simultâneas. |
| `src/sample.ts` | Dados fixos da prévia. Nunca usar como substituição silenciosa de uma falha de rede. |
| `src/style.css` | Layout responsivo, tipografia Inter e estados de foco e seleção. |
| `tests/jobs.test.mjs` | Conferir pesquisa, links e datas com o executor de testes do Node. |

Usar os componentes de [Radix Themes](https://www.radix-ui.com/themes/docs/overview/getting-started) para campos, seleção, avisos e ações. A seleção é indicada por cor, posição e estado acessível. A situação sempre inclui texto. Em telas de até 760 px, priorizar uma tarefa por vez.

## Contrato da API Python

O navegador consulta `GET /api/v1/jobs` na mesma origem. Busca e contagens são locais. A API retorna o conjunto completo. Paginação ainda não foi implementada.

Exemplo de resposta `200 application/json` com dados fictícios.

```json
{
  "as_of": "2026-12-19T10:00:00-03:00",
  "jobs": [
    {
      "id": "42",
      "role": "Cirurgião-dentista",
      "employer": "Prefeitura Exemplo",
      "city": "Porto Alegre",
      "state": "RS",
      "source": "Prefeitura Exemplo",
      "source_url": "https://example.org/edital-42.pdf",
      "status": "open",
      "deadline": "2027-01-15",
      "salary_brl": null,
      "modality": "Presencial",
      "contract": null,
      "note": "Inscrições abertas."
    }
  ],
  "hidden": 0,
  "sources": [
    {
      "id": "prefeitura_exemplo",
      "name": "Prefeitura Exemplo",
      "last_success": "2026-12-19T09:00:00-03:00",
      "last_attempt": "2026-12-19T09:00:00-03:00",
      "status": "ok"
    }
  ]
}
```

- O Python produz uma linha por `jobs.id` estável, representado como texto. `source_url` é a URL pública validada da vaga, publicação ou edital, e `source` é o nome da fonte. O link preserva somente identificadores públicos conhecidos com até 9 dígitos ou UUID. A rota de vaga da Gupy aceita IDs de até 16 dígitos. Associações a múltiplos perfis, evidências e versões não multiplicam linhas. Preservar cargos diferentes publicados no mesmo PDF.
- `sources` lista as fontes ativas, sem o texto do erro. `status` vale `ok`, `partial` (coletou com falhas em itens), `failing` (última tentativa falhou), `stale` (sem sucesso há mais de três intervalos) ou `never`. `hidden` conta registros omitidos por dados inválidos ou filtro de privacidade.
- `as_of` indica o instante da consulta com fuso. Não representa a data da última coleta. `deadline` aceita data civil inclusiva ou instante ISO 8601 com fuso. Interpretar prazos em `America/Sao_Paulo`. Valores ausentes usam `null`, incluindo remuneração, modalidade e contrato. O salário é um número em reais.
- O backend resolve `status` no momento da consulta, independentemente do estado dos alertas. Antes do início publicado, a inscrição fica em `review` com a data de abertura na observação. Entre o início e o prazo final vigente, fica `open`. Após o encerramento explícito ou o vencimento do prazo, fica `closed`. Prazo contraditório, versão substituída sem análise ou revisão pendente resultam em `review`, com prioridade sobre encerramento. Ausência de prazo ou decisão de revisão também resulta em `review`. Uma vaga sem prazo aprovada pelo operador fica `open`, com aviso na observação, depois das abertas com prazo. O arquivamento manual exclui a vaga da consulta. Uma vaga aceita e reprocessada com inscrições encerradas pode permanecer visível como `closed`. Tipos de publicação fora do recorte são excluídos.
- O recorte inclui vagas estruturadas do fluxo de análise e relatórios locais das fontes suportadas pela ingestão offline. A importação não ocorre automaticamente. Uma referência de PDF, um erro de OCR ou uma tarefa pendente de análise não contam como vaga. Não deduzir situação apenas da decisão de retenção nem da presença do link na listagem.
- `note` contém uma observação curta gerada pelo servidor. Projetar explicitamente os campos públicos. Não expor dados de candidatos, páginas brutas, segredos, comandos do agente ou detalhes da fila.
- Ordenar por prazo confirmado mais próximo entre as abertas, depois por registros a conferir e encerrados, com desempate por ID. Lista vazia retorna `200` com `jobs: []`. Banco indisponível retorna `503` com código de erro estável e diagnóstico privado. A interface deve permitir tentar novamente.

## Implantação prevista

O Python abre a base existente em modo somente leitura, separado do processo agendador. O navegador acessará arquivos estáticos de `frontend/dist/` e o caminho `/api/` por um proxy privado. Não publicar SQLite, Firecrawl ou credenciais no bundle. Validar autenticação e o limite de acesso da rede antes de disponibilizar o painel no homelab.
