# Job Searcher

**O Firecrawl é o único motor de coleta web do Job Searcher.** O Job Searcher escolhe as fontes e os links, organiza evidências, aplica os perfis e evita duplicatas. O Hermes interpreta os trechos selecionados. As vagas ficam no SQLite. O Discord recebe os avisos prioritários.

**MVP em implementação.** O coletor já roda localmente. A prova com edital fictício usa SQLite e simula o Hermes e o Discord. As fontes reais estão desativadas. Comece pelo [registro de retomada](docs/retomada.md) para ver os testes, as pendências e o próximo passo. O [handoff original](handoff-vagas-odontologia-v2.md) continua como referência de escopo, com prioridade para a seção 7.

## Dashboard de consulta

Veja [publicação e instalação no homelab](docs/deploy.md) para o fluxo de release privada e instalação.

A ingestão offline de relatórios locais alimenta o SQLite sem coleta ou alertas. Veja os comandos e limites no [guia do dashboard](docs/dashboard.md).

O [dashboard React](docs/dashboard.md) consulta o SQLite existente por uma API local de leitura. Para iniciar um banco vazio e abrir a interface, siga as instruções no guia. Não são necessários Hermes ou credenciais. A amostra está disponível apenas com `?demo=1`. A publicação na rede privada segue pendente no [plano 09](docs/planos/09-dashboard.md).

## Executar o backend localmente

Para consultar os portais, siga o [guia de ingestão e recomendações](docs/ingestao.md) e [inicie o Firecrawl](docs/firecrawl.md). O guia inclui as amostras em JSON da Gupy e do Sesc, independentes do Hermes e do Discord. Os testes unitários e a validação do YAML funcionam sem o serviço.

Na raiz do repositório, com Python 3.12 ou superior e uv, execute os comandos abaixo. O OCR local requer o executável Tesseract com o idioma português. A imagem Docker já inclui os dois.

```sh
uv sync --frozen
uv run job-searcher config validate
uv run job-searcher sources list
uv run job-searcher status
uv run pytest -q
```

Com o Firecrawl disponível, teste as listagens com `uv run job-searcher sources test prefeitura_poa` e `uv run job-searcher sources test sesc_rs`. Esses comandos não alteram o banco nem publicam vagas. Veja [operação e recuperação](docs/retomada.md) antes de habilitar integrações.

## Onde procurar

| Pergunta | Documento |
|---|---|
| Como iniciar o motor de coleta e migrar uma fonte? | [Firecrawl e operação local](docs/firecrawl.md) |
| Quem faz o quê e onde fica o código? | [Arquitetura e escopo](docs/arquitetura.md) |
| Onde ficam as vagas e quando sai um alerta? | [Acervo local e avisos diretos](docs/architecture/adr/001-oportunidades-locais.md) |
| Como cadastrar um site ou procurar outra profissão? | [Fontes, conectores e perfis](docs/fontes-e-perfis.md) |
| Como um edital vira uma ou mais vagas? | [Extração, evidências e decisão](docs/processamento.md) |
| Como reprocessar sem duplicar trabalho ou entregas? | [Persistência e recuperação](docs/persistencia.md) |
| Que dados circulam entre Job Searcher, Firecrawl, Hermes e Discord? | [Contratos de integração](docs/integracoes.md) |

## Ordem de implementação

A sequência abaixo acompanha o aceite completo de cada plano. Há partes implementadas nas etapas ainda abertas. Cada plano indica as tarefas, o teste de saída e a evidência para concluir a etapa. Registrar os resultados no respectivo plano ou vincular um relatório sanitizado. Marcar uma etapa somente depois de verificar a saída.

- [ ] **01 · [Validar contratos](docs/planos/01-contratos.md)** — confirmar o isolamento do Hermes com dados fictícios.
- [x] **02 · [Montar a base do coletor](docs/planos/02-base.md)** — carregar configuração, persistir trabalho e recuperar tarefas interrompidas.
- [ ] **03 · [Descobrir documentos](docs/planos/03-descoberta.md)** — validar as fontes via Firecrawl e identificar o acesso público do Vila Nova.
- [ ] **04 · [Extrair e classificar](docs/planos/04-classificacao.md)** — demonstrar a decisão por cargo, com evidências, sem efeitos externos de publicação.
- [x] **05 · [Consolidar e revisar](docs/planos/05-oportunidades.md)** — guardar as oportunidades e as evidências no SQLite.
- [ ] **06 · [Notificar e testar a retomada](docs/planos/06-alertas.md)** — executar o mesmo edital duas vezes e provar a entrega única no cenário controlado.
- [ ] **07 · [Operar o MVP e o piloto](docs/planos/07-piloto.md)** — validar uma fonte real, um segundo perfil e depois as três instituições.
- [ ] **08 · [Ampliar a cobertura](docs/planos/08-expansao.md)** — após o piloto, avaliar cada portal do Sistema S e entidades associadas.
- [ ] **09 · [Dashboard React](docs/planos/09-dashboard.md)** — consulta local validada. Faltam leitor de tela, rotação física e rede privada.

**Primeiro teste de ponta a ponta.** Uma prefeitura fictícia publica o edital 42/2026. Duas coletas devem resultar em uma vaga com prazo e link no SQLite, uma classificação e um alerta prioritário no destino de teste. O [exemplo completo](docs/processamento.md) fixa a data do teste para que o resultado seja reproduzível.

**Pendências para uso real.** Localizar uma listagem pública de vagas do Hospital Vila Nova, identificar as outras duas operadoras das UPAs de Porto Alegre e confirmar municípios, modalidades e canal de avisos. É possível desenvolver com exemplos locais enquanto esses dados estiverem pendentes.
