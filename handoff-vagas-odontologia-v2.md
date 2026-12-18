# Descoberta de vagas em odontologia

**Handoff técnico · 18 de dezembro de 2026 · Arquitetura proposta para o MVP**

**Decisão de coleta** — O [Firecrawl](docs/architecture/adr/002-firecrawl.md) é o único motor de acesso do Job Searcher aos portais. O [guia operacional](docs/firecrawl.md) descreve a configuração e as provas realizadas.

O objetivo é encontrar vagas de dentista e odontopediatra que aparecem em editais, páginas de hospitais, clínicas e notícias locais. O usuário acompanha as oportunidades no JobOps e recebe alertas prioritários no Discord.

**Primeira entrega verificável** — Uma publicação de prefeitura entra no JobOps com link e prazo. Ao executar a coleta novamente, o painel continua com uma única vaga e o Discord não recebe outro alerta. Começar com uma fonte pública e um edital de teste antes de ampliar a cobertura.

## 1. Implantação no homelab

O Proxmox já hospeda a VM Docker e o Hermes no CT 106. Adicionar o Firecrawl, o JobOps e o coletor à VM. O coletor controla a fila, aplica as regras e chama as integrações. O Hermes devolve dados estruturados. Apenas o coletor decide quando importar e notificar.

```mermaid
flowchart TD
    P["LinkedIn, Indeed e Glassdoor"] --> J
    L["Prefeituras, hospitais, clínicas e notícias"] --> F
    subgraph VM["Proxmox · VM Docker"]
        F["Firecrawl"] -->|Conteúdo| C
        C["Coletor e agendador"] --> Q[("SQLite persistente")]
        Q --> W["Processador de tarefas"]
        W --> O["Tesseract local"]
        O -->|Texto| W
        W -->|Grava resultado| Q
        W -->|Importa vaga| J["JobOps"]
        J --> B[("Volume do JobOps")]
    end
    subgraph CT["Proxmox · LXC 106"]
        H["Hermes Agent"]
    end
    W -->|Trechos e perfil| H
    H -->|Classificação| W
    W -->|Alerta prioritário| D["Discord"]
    J --> U["Painel de vagas"]
```

Os dois caminhos de busca funcionam em paralelo. O JobOps consulta seus portais pelo JobSpy. As vagas locais entram por importação. A fila SQLite pertence exclusivamente ao coletor. Cada aplicação mantém seu próprio armazenamento. O painel é comum, mas a classificação e a deduplicação entre os dois caminhos ainda são independentes.

| Componente | Configuração inicial proposta |
|---|---|
| Firecrawl | API privada, renderização e acesso a páginas e anexos |
| Coletor | Python, seleção de links, PyMuPDF, Tesseract em português e SQLite no mesmo serviço Docker |
| JobOps | Instância auto-hospedada com versão fixada após teste de integração |
| Hermes | API interna autenticada no CT 106, perfil dedicado à classificação, sem ferramentas de execução |
| Discord | Webhook do coletor em um canal configurado, com envio desativado durante os testes |

**Orçamento de teste** — Começar com 2 vCPUs, 2 GB de RAM e 10 GB de disco para o coletor. Testar o JobOps separadamente com 2 vCPUs e 2–4 GB de RAM. São estimativas sem benchmark, considerando inferência externa. Medir o pico de memória com editais reais antes de aumentar a concorrência.

## 2. Descoberta e filtragem

Cadastrar as fontes em configuração versionada. Registrar identificador, URL da listagem, domínios permitidos, tipo de página, intervalo, seletor de links e última execução bem-sucedida. Começar pelas três instituições indicadas pelo usuário para as UPAs de Porto Alegre, inicialmente Vila Nova; as outras duas aguardam identificação. Em agregadores, procurar o edital original e guardar também a notícia de origem.

```mermaid
flowchart TD
    A["Consultar listagem e documentos via Firecrawl"] --> B{"Conteúdo novo ou alterado?"}
    B -->|Não| X["Registrar verificação"]
    B -->|Sim| C["Processar Markdown ou PDF por página"]
    C --> D{"Texto utilizável?"}
    D -->|Não| E["OCR da página ou imagem"]
    D -->|Sim| F["Pesquisar termos e contexto"]
    E --> F
    F --> G{"Indício de vaga em perfil ativo?"}
    G -->|Não| I["Arquivar com motivo"]
    G -->|Sim| H["Separar cargos e consultar Hermes"]
    G -->|Leitura falhou| R["Revisão"]
    H --> V{"Dados confiáveis e inscrição aberta?"}
    V -->|Incerto| R
    V -->|Encerrada ou irrelevante| I
    V -->|Sim| S["Aplicar pontuação e decidir destino"]
```

1. **Detectar mudanças.** Calcular SHA-256 do arquivo ou do Markdown recebido do Firecrawl. Uma URL antiga pode passar a servir um novo edital. Uma mudança na listagem deve levar à inspeção dos anexos.
2. **Extrair texto.** Preservar o Markdown da página. Em PDFs mistos, avaliar cada página. Se houver só cabeçalho ou a tabela estiver em imagem, fazer OCR da região ou página. Guardar número da página e trecho para conferência. Processar uma página por vez e limitar tamanho, tempo e memória.
3. **Selecionar candidatos.** Normalizar acentos, hífens e caixa. Buscar dentista, cirurgião-dentista, odontólogo, odontopediatra e odontopediatria. Usar concurso, contratação, credenciamento e processo seletivo como contexto. Abrir anexos de editais genéricos mesmo que o título não mencione odontologia.
4. **Classificar.** Enviar ao Hermes trechos com cargo, cabeçalho da tabela, município, remuneração e cronograma, mesmo quando estiverem em páginas diferentes. Pedir um registro por cargo e local. Distinguir abertura, retificação, resultado, convocação e homologação.
5. **Validar localmente.** Checar tipos, evidências e datas em America/Sao_Paulo. Nunca inventar valores ausentes. Prazo incerto, conflito de informações ou baixa qualidade de OCR exigem revisão. Um resultado de concurso não deve gerar um alerta de vaga aberta.

### Política inicial ajustável

Exemplo de cálculo reproduzível pelo coletor. Somar até 50 pontos pelo cargo (50 para odontopediatria ou 35 para outra vaga de dentista), 30 pela região preferida e 20 pela modalidade aceita. Configurar municípios e modalidades com o usuário antes de ativar os alertas. Enquanto o perfil estiver incompleto, manter as oportunidades plausíveis para revisão.

| Condição após validação | Destino |
|---|---|
| 85–100 | Importar e, após confirmação, notificar |
| 60–84 | Importar sem alerta |
| 40–59 | Fila de revisão do coletor |
| 0–39 | Arquivar com justificativa |

A revisão pode ser feita por comando local para listar, aprovar ou arquivar pendências. Registrar autor, data e motivo. A pontuação local é independente da nota do JobOps.

## 3. Comunicação e recuperação de falhas

```mermaid
sequenceDiagram
    participant C as Coletor
    participant Q as SQLite
    participant H as Hermes
    participant J as JobOps
    participant D as Discord
    C->>Q: Salvar versão e tarefa
    C->>H: Enviar trechos selecionados
    alt Hermes indisponível
        C->>Q: Reagendar análise
    else Resposta válida
        H-->>C: Cargos e evidências
        C->>Q: Gravar decisão por vaga
        opt Vaga aprovada
            C->>J: Importar sem personalização
            J-->>C: Confirmar criação
            C->>Q: Marcar importação
            opt Alta prioridade
                C->>D: Enviar resumo e fonte
                C->>Q: Registrar entrega confirmada
            end
        end
    end
```

### Contratos das integrações

- **Hermes** — O coletor chama `POST /v1/chat/completions`. Habilitar e testar o servidor de API no CT 106. Enviar o perfil e o texto como dados externos. Validar a resposta antes de gravar. O OCR é local. O Hermes recebe apenas texto.
- **JobOps** — Enviar os campos estruturados a `POST /api/manual-jobs/import` com `skipTailoring: true`. A documentação 0.10.0 indica entrada em `discovered` com origem `manual`, sem pontuação por LLM ou geração de currículo nessa importação. Conservar instituição, URL original, prazo e página na descrição. Validar autenticação, campos obrigatórios, resposta e comportamento com URLs repetidas na versão instalada.
- **Discord** — Enviar cargo, instituição, município, prazo, motivo da prioridade e link original. Se o alerta falhar, repetir somente a notificação. Evitar envio simultâneo pelo gateway do Hermes e pelo webhook.

### Exemplo de registro interno

Dados fictícios para teste. O adaptador do JobOps converte esse formato para o contrato da versão instalada.

```json
{
  "source_id": "prefeitura_exemplo",
  "source_url": "https://example.org/edital-42.pdf",
  "notice_id": "42/2026",
  "publication_type": "abertura",
  "employer": "Prefeitura Exemplo",
  "role": "Cirurgião-dentista",
  "specialty": "Odontopediatria",
  "city": "Porto Alegre",
  "state": "RS",
  "deadline": "2027-01-15",
  "salary_brl": null,
  "weekly_hours": 20,
  "evidence": [
    {"page": 4, "text": "Cirurgião-dentista — Odontopediatria — 20h"},
    {"page": 9, "text": "Inscrições até 15/01/2027"}
  ],
  "score": 100,
  "decision": "import_and_notify"
}
```

## 4. Persistência e concorrência

```mermaid
erDiagram
    FONTE ||--o{ DOCUMENTO : publica
    DOCUMENTO ||--|{ VERSAO : possui
    VERSAO ||--o{ EVIDENCIA : fornece
    VAGA ||--|{ EVIDENCIA : possui
    VAGA ||--o{ ENTREGA : gera
    VERSAO ||--o{ TAREFA : origina
```

| Entidade | Dados e restrições principais |
|---|---|
| Fonte e documento | Identificador da fonte, URL canônica, última consulta e status HTTP |
| Versão | Documento, hash, data e caminho temporário. Unicidade por documento e hash |
| Tarefa | Etapa, estado, tentativas, próxima execução, reserva com vencimento e último erro |
| Vaga | Instituição, edital, cargo, especialidade, local, prazo, nota e decisão |
| Evidência | Vaga, versão, página, trecho e método de extração |
| Entrega | Vaga, canal, evento, estado e referência externa. Chave única por vaga, canal e evento |

**Identidade da vaga** — Um PDF pode conter vários cargos. Usar instituição, número e ano do edital, código do cargo ou especialidade e município para distinguir oportunidades. Sem identificador confiável, sinalizar possíveis duplicatas para revisão. Uma retificação atualiza o histórico da vaga. Até validar a edição no JobOps, encaminhar mudanças de prazo para revisão e evitar criar outra vaga.

**Execução** — Consultar prefeituras a cada 2 horas, hospitais a cada 3 horas e clínicas e portais a cada 6 horas como ponto de partida. Configurar a agenda do JobOps separadamente. Limitar concorrência por domínio. Manter um único processamento de OCR ativo e permitir que a coleta continue durante a análise.

**Falhas** — Reservar tarefas em transações curtas. Reaproveitar reservas vencidas após reinício. Repetir falhas temporárias com espera crescente e limite de tentativas. Se o JobOps puder ter criado a vaga antes de um timeout, marcar a entrega como incerta e reconciliar antes de reenviar. A chave local sozinha não garante entrega única no sistema remoto.

## 5. Organização do projeto

Proposta de um repositório para o coletor e sua implantação. O JobOps e o Hermes permanecem serviços externos ao código do coletor.

| Caminho sugerido | Responsabilidade |
|---|---|
| `config/sources.yaml` | Fontes, seletores, intervalos e limites |
| `config/profiles.yaml` | Cargos, região, modalidades, pesos e limiares |
| `src/discovery/` | Seleção de links via Firecrawl e detecção de mudanças |
| `src/extraction/` | Markdown, PDF, OCR e seleção de trechos |
| `src/domain/` | Identidade, validação, filtros e decisões |
| `src/storage/` | Migrações SQLite, fila e histórico |
| `src/integrations/` | Clientes Hermes, JobOps e Discord |
| `src/cli/` | Revisão, reprocessamento e diagnóstico |
| `tests/fixtures/` | Editais sintéticos e respostas simuladas |
| `deploy/` | Docker Compose, volumes e exemplo de variáveis sem segredos |

### Ordem de implementação

```mermaid
flowchart TD
    A["Validar APIs e importação de teste"] --> B["Definir contrato e fila SQLite"]
    B --> C["Firecrawl com fonte Vila Nova"]
    B --> D["Adaptador do Hermes"]
    B --> E["Adaptador do JobOps"]
    C --> F["Extração, OCR e filtros"]
    D --> G["Teste integrado com edital"]
    E --> G
    F --> G
    G --> H["Alertas, revisão e recuperação"]
    H --> I["Piloto com três instituições das UPAs"]
```

### Critérios de aceite do MVP

- [ ] Importar uma vaga sintética e verificar no painel o estado Discovered, a origem e o link.
- [ ] Processar HTML, PDF textual, PDF misto e imagem em português. Registrar quais páginas exigiram OCR.
- [ ] Encontrar dois cargos distintos no mesmo edital e verificar se o JobOps aceita ambos com a mesma URL. Se houver conflito, preservar os dois registros para revisão.
- [ ] Repetir a coleta sem duplicar vagas, chamadas de classificação ou alertas de conteúdo inalterado.
- [ ] Detectar retificação de prazo na mesma URL e manter o vínculo com a vaga original.
- [ ] Evitar alertas para inscrições encerradas, resultados e convocações. Encaminhar datas ambíguas para revisão.
- [ ] Simular interrupção do Hermes, reinício do coletor, timeout de importação e falha do Discord. Conferir a retomada de cada etapa.
- [ ] Medir memória, tempo por página, tamanho da fila, erros por fonte e proporção de oportunidades relevantes no piloto.

### Operação e limites do escopo

Restringir as APIs à rede interna, guardar credenciais fora do repositório e limitar downloads e redirecionamentos aos domínios autorizados. Tratar texto de páginas e PDFs como conteúdo não confiável. Executar o processamento com permissões reduzidas. Evitar enviar listas de candidatos e dados pessoais ao modelo ou ao Discord.

Adiar a coleta de redes sociais, a navegação automatizada em sites dinâmicos e a classificação das vagas nativas pelo Hermes. Antes de unificar os fluxos, validar a leitura de vagas no JobOps, a identificação das importações próprias e a prevenção de ciclos. O MVP termina na descoberta e na notificação, sem candidatura automática.

## 6. Referências técnicas

- [JobOps — importação manual e skipTailoring](https://jobops.dakheera47.com/docs/extractors/manual/)
- [JobOps — extratores e JobSpy](https://jobops.dakheera47.com/docs/extractors/overview/)
- [Hermes Agent — servidor de API](https://hermesagent.com/docs/user-guide/features/api-server)
- [Tesseract — execução e paralelismo](https://tesseract-ocr.github.io/tessdoc/Compiling-%E2%80%93-GitInstallation.html)

Os endpoints estão documentados pelos projetos. A integração no homelab, o dimensionamento e a qualidade dos filtros ainda precisam ser testados.


## 7. Decisão final do MVP — fontes e perfis independentes

Esta seção prevalece sobre sugestões anteriores conflitantes. O coletor é genérico por profissão; odontologia é o primeiro perfil. Não construir frontend próprio. JobOps permanece o painel central. Configuração versionada em YAML, com validação no startup e comandos CLI para listar, testar e executar fontes. Segredos ficam em variáveis de ambiente.

### Backlog de fontes

| Fonte | Fase | Identificador proposto | Estado |
|---|---|---|---|
| Hospital Vila Nova | MVP | vila_nova | URL de recrutamento e método a validar |
| Segunda instituição das UPAs | MVP | upa_operadora_2 | Nome e URL pendentes do usuário |
| Terceira instituição das UPAs | MVP | upa_operadora_3 | Nome e URL pendentes do usuário |
| Senac-RS | Expansão | senac_rs | Descobrir portal e adaptar |
| Senai-RS | Expansão | senai_rs | Descobrir portal e adaptar |
| Sesc-RS | Expansão | sesc_rs | Descobrir portal e adaptar |
| SESI-RS | Expansão | sesi_rs | Fonte complementar sugerida |
| Fecomércio-RS | Expansão | fecomercio_rs | Descobrir portal e adaptar |
| FIERGS | Expansão | fiergs | Descobrir portal e adaptar |
| Prefeituras, hospitais, clínicas e notícias | Expansão | por instituição | Cadastro progressivo |

Não presumir que instituições possuem portais separados: compartilhar adaptador quando utilizarem a mesma plataforma, preservando a identificação da instituição. Nenhum conector foi implementado ou testado neste handoff.

### Contrato dos adaptadores

Cada adaptador implementa `discover(source, checkpoint) -> DiscoveryBatch`, retornando referências normalizadas (URL, identificador externo opcional, título, data, anexos e metadados) e checkpoint opcional. `fetch(reference) -> RawDocument` obtém o conteúdo quando necessário. Paginação, seletores, endpoints públicos e peculiaridades de navegação ficam encapsulados. O pipeline central controla retries, persistência, OCR, filtros e entregas. Falhas de uma fonte não interrompem as demais.

Usar `adapter: firecrawl` para cada fonte configurada. Identificar links por seletores, ajustar a espera para páginas dinâmicas e validar os domínios. Se o motor não conseguir ler uma fonte, registrar a limitação e mantê-la desativada. Respeitar limites de acesso e termos dos portais. Não contornar autenticação ou bloqueios.

```mermaid
flowchart TD
    Y[Cadastro YAML de fontes] --> R[Job Searcher]
    R --> A[Firecrawl]
    A --> N[Markdown e PDFs originais]
    N --> X[Extracao e OCR uma vez por versao]
    X --> F[Filtros por perfil]
    P[Cadastro YAML de perfis] --> F
    F --> H[Hermes]
    H --> V[Validacao e deduplicacao]
    V --> J[JobOps]
    V --> D[Discord prioritario]
```

### Configuração inicial ilustrativa

```yaml
# config/sources.yaml
sources:
  - id: vila_nova
    name: Hospital Vila Nova
    enabled: false
    listing_url: null
    adapter: null
    allowed_domains: []
    interval_minutes: 180
    ocr: auto
```

As demais fontes do backlog devem entrar desativadas até identificação da URL e teste do adaptador. Configuração ativa sem URL, domínio permitido ou adaptador válido deve falhar na validação.

```yaml
# config/profiles.yaml
profiles:
  - id: odontologia
    enabled: true
    keywords: [dentista, cirurgião-dentista, odontólogo, odontopediatra, odontopediatria]
    priority_keywords: [odontopediatra, odontopediatria]
    preferred_cities: [Porto Alegre]
    excluded_terms: []
    source_ids: [] # vazio significa todas as fontes ativas
    import_threshold: 60
    notify_threshold: 85
```

A região e os limiares são valores iniciais ajustáveis. Não descartar vagas por localização ausente ou ambígua; encaminhar para revisão. Exclusões não devem eliminar um edital inteiro que contenha múltiplos cargos.

### Persistência e organização complementar

Manter a seleção de referências em `src/discovery/` e as chamadas de coleta em `src/integrations/firecrawl.py`. Manter fixtures por fonte e testes de paginação, anexos, mudança de layout e ausência de resultados. Adicionar entidades PERFIL e MATCH (chave única vaga + perfil + versão de configuração), separando classificação semântica da decisão por perfil. Uma nova configuração deve permitir reavaliar texto persistido sem baixar ou executar OCR novamente. Importar uma única vaga no JobOps mesmo que corresponda a vários perfis; consolidar alertas e registrar perfis correspondentes.

### Aceite adicional e sequência de entrega

1. Validar importação JobOps e comunicação Hermes antes de ampliar fontes.
2. Validar o adaptador Firecrawl, a configuração YAML e os testes sintéticos.
3. Validar URL real do Vila Nova e configurar os seletores para demonstrar a coleta até o painel.
4. Cadastrar as outras duas instituições quando informadas e testar individualmente.
5. Demonstrar inclusão de um segundo perfil sem alterar código, sem repetir OCR e sem duplicar vaga.
6. Demonstrar que uma fonte desativada não é consultada e que uma fonte com erro não bloqueia as outras.
7. Expandir para Sistema S e entidades associadas conforme backlog, inspecionando cada portal e reutilizando conectores quando possível.

O MVP funcional começa com uma fonte real validada; o piloto completo abrange as três instituições. Redes sociais, descoberta autônoma de fontes e interface administrativa permanecem fora do escopo inicial.
