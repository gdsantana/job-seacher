# Dashboard de oportunidades

[Índice](../README.md) · [Decisão de arquitetura](architecture/adr/003-dashboard-react.md) · [Plano de entrega](planos/09-dashboard.md)

A tela permite comparar vagas, consultar o prazo e abrir a publicação original. A primeira versão é uma **prévia local** com quatro registros públicos de 18/12/2026. Ela não atualiza os anúncios, consulta o SQLite ou envia alertas. A situação reflete aquela amostra.

## Executar a prévia

Na raiz, com Node.js 24 ou superior e npm, execute os comandos a seguir. O projeto foi verificado com Node.js 26.

```sh
cd frontend
npm ci
npm test
npm run build
npm run dev -- --host 127.0.0.1
```

Abra a URL exibida pelo Vite. Para testar o build estático, use `npm run preview -- --host 127.0.0.1` depois do build. A prévia funciona sem credenciais, backend ou contêineres.

## Fluxo da tela

1. A lista mostra cargo, instituição, cidade, fonte e situação. Os filtros de situação exibem a contagem após a busca e a escolha da fonte. Os números representam oportunidades únicas.
2. Buscar por cargo, instituição ou cidade, ignorando caixa e acentos. Todos os termos precisam aparecer no registro. Combinar com uma fonte específica e selecionar uma situação.
3. Selecionar uma oportunidade. No computador o detalhe fica à direita. No celular a tela dedicada inclui retorno à lista com os filtros preservados. O detalhe mostra local, modalidade, contrato, remuneração, prazo e observação.
4. Abrir a publicação em nova aba. Se o endereço não for HTTP(S) válido ou contiver credenciais, desabilitar a navegação. O botão de voltar e os filtros devem funcionar pelo teclado.
5. Se não houver correspondências, oferecer a limpeza dos filtros. Diferenciar lista vazia de erro de carregamento e indisponibilidade da API quando a conexão for implementada.

### Como interpretar a amostra

| Situação | Registros | Motivo |
|---|---:|---|
| Abertas | 0 | Não há abertura com prazo futuro confirmado na amostra. |
| A conferir | 3 | Duas vagas da Gupy têm prazos divergentes. O anúncio administrativo do Sesc não informou o prazo na coleta e foi incluído para testar o portal. |
| Encerradas | 1 | O cronograma do concurso 871 da Prefeitura indicou encerramento em 23/06/2026. |

A amostra contém dados reduzidos das provas de coleta. A tela não depende dos arquivos ignorados em `data/`. O código do backend ainda precisa normalizar as fontes antes de servir o acervo real.

## Organização do frontend

| Caminho em `frontend/` | Responsabilidade |
|---|---|
| `src/main.tsx` | Carregar a fonte local, CSS do Radix Themes, estilos da aplicação e o componente `Theme`. Injetar dados na tela. |
| `src/Dashboard.tsx` | Exibir lista, contagens, filtros, detalhe e mensagem de resultado vazio. |
| `src/jobs.ts` | Definir o modelo de leitura, a busca e os formatos de URL e prazo. |
| `src/sample.ts` | Dados fixos da prévia. Nunca usar como substituição silenciosa de uma falha de rede. |
| `src/style.css` | Layout responsivo, tipografia Inter e estados de foco e seleção. |
| `tests/jobs.test.mjs` | Conferir pesquisa, links e datas com o executor de testes do Node. |

Usar os componentes de [Radix Themes](https://www.radix-ui.com/themes/docs/overview/getting-started) para campos, seleção, avisos e ações. A seleção é indicada por cor, posição e estado acessível. A situação sempre inclui texto. Em telas de até 760 px, priorizar uma tarefa por vez.

## Contrato proposto da API Python

**Pendente de implementação.** O navegador consultará `GET /api/v1/jobs` na mesma origem. Começar com um único conjunto pequeno de registros para busca e detalhe locais. Não criar uma segunda base no frontend. Se o volume exigir paginação, mover busca e contagens para o servidor no mesmo marco.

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
      "note": "Edital 42/2026, cargo A1. Jornada de 20 horas por semana."
    }
  ]
}
```

- O Python produz uma linha por `jobs.id` estável, representado como texto. Usar a URL original validada e o nome da fonte. Associações a múltiplos perfis, evidências e versões não multiplicam linhas. Preservar cargos diferentes publicados no mesmo PDF.
- `as_of` indica o instante da consulta com fuso. Não representa a data da última coleta. `deadline` aceita data civil inclusiva ou instante ISO 8601 com fuso. Interpretar prazos em `America/Sao_Paulo`. Valores ausentes usam `null`, incluindo remuneração, modalidade e contrato. O salário é um número em reais.
- O backend resolve `status` no momento da consulta, independentemente do estado dos alertas. Prazo contraditório, ausência de data, versão substituída sem análise e revisão pendente resultam em `review`. Encerramento comprovado ou prazo vencido resulta em `closed`. Uma abertura vigente, confirmada e elegível resulta em `open`. Excluir registros descartados pelo operador, resultados, convocações e cargos sem relação com os perfis. Uma oportunidade previamente aceita cujo prazo venceu continua visível como encerrada.
- O primeiro recorte inclui somente vagas estruturadas e identificadas. Uma referência de PDF, um erro de OCR ou uma tarefa pendente de análise não contam como vaga. Não deduzir situação apenas da decisão de retenção nem da presença do link na listagem.
- `note` contém uma observação curta, sem HTML e sanitizada pelo servidor. Projetar explicitamente os campos públicos. Não expor dados de candidatos, páginas brutas, segredos, comandos do agente ou detalhes da fila.
- Ordenar por prazo confirmado mais próximo entre as abertas, depois por registros a conferir e encerrados, com desempate por ID. Lista vazia retorna `200` com `jobs: []`. Banco indisponível retorna `503` com código de erro estável e diagnóstico privado. A interface deve permitir tentar novamente.

## Implantação prevista

O Python abrirá a base existente para consulta em modo somente leitura, separado do processo agendador. O navegador acessará arquivos estáticos de `frontend/dist/` e o caminho `/api/` por um proxy privado. Não publicar SQLite, Firecrawl ou credenciais no bundle. Validar autenticação e o limite de acesso da rede antes de disponibilizar o painel no homelab.
