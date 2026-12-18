# Arquitetura e escopo

[Índice e planos](../README.md) · [Handoff](../handoff-vagas-odontologia-v2.md)

Uma fonte descreve **onde buscar**. Um perfil descreve **o que interessa**. O operador cadastra ambos em YAML, testa a fonte pela CLI e a habilita para consultas periódicas. O resultado útil é uma vaga que se pode conferir no documento original.

## Onde cada parte roda

```mermaid
flowchart LR
    S["Sites públicos e anexos"] --> F
    P["Fontes e perfis YAML"] --> C
    subgraph VM["VM Docker"]
        F["Firecrawl · API v2"] -->|"HTML, Markdown ou PDF"| C
        C -->|"URLs autorizadas"| F
        C["Job Searcher · Python, agenda, fila e OCR local"] <--> Q[("SQLite e arquivos do coletor")]
        C -->|"Importação manual"| J["JobOps"]
        J -->|"Confirmação"| C
        J <--> B[("Volume do JobOps")]
    end
    subgraph CT["CT 106"]
        H["Hermes · classificador isolado"]
    end
    C -->|"Perfil e trechos"| H
    H -->|"Cargos e evidências"| C
    C -->|"Prioridade após confirmação"| D["Canal no Discord"]
    A["Portais via JobSpy"] --> J
    J --> U["Painel"]
```

O JobOps continua com a própria busca e agenda via [JobSpy](https://github.com/DaKheera47/job-ops/blob/main/docs-site/docs/extractors/jobspy.md). As vagas locais entram pela importação manual. A pontuação local e a deduplicação valem dentro do coletor. Uma vaga encontrada pelos dois caminhos ainda pode aparecer duas vezes no painel.

## Decisões do handoff

| Decisão | Consequência para a implementação |
|---|---|
| Um coletor em Python na VM, com fila SQLite persistente | Coleta e análise avançam separadamente. Manter uma execução de OCR por vez e transações curtas. |
| [Firecrawl como único motor web](architecture/adr/002-firecrawl.md) | CLI e agenda usam a mesma API. Cada fonte define domínios, seletores e espera. A seleção de profissões fica no perfil. |
| Texto e evidências reutilizáveis | Mudanças de preferência reavaliam o conteúdo salvo. Uma alteração no edital cria histórico. |
| Hermes interpreta, coletor valida e decide | O modelo não controla URLs, pontuação, importações ou mensagens. Uma dúvida relevante fica disponível para revisão local. |
| JobOps como painel e CLI para operação | Clonar o JobOps separadamente. Integrar pela API, mantendo os bancos e ciclos de atualização independentes. [Justificativa e limites](architecture/adr/001-coletor-independente.md). |
| Apenas o coletor envia avisos pelo webhook | O alerta aparece no canal configurado no Discord. Conversar com o Hermes sobre o acervo ou sincronizar a memória do bot exigiria outra integração. |

## Estrutura proposta para o repositório

```text
config/
  sources.yaml         # sites, intervalos, limites e seletores
  profiles.yaml        # termos, preferências e limiares
src/
  discovery/           # adaptador Firecrawl, seleção de links e controle de versões
  extraction/          # Markdown, PDFs por página e OCR local
  domain/              # identidade, validação, pontuação e consolidação
  storage/             # migrações SQLite, fila, decisões e entregas
  integrations/        # clientes Firecrawl, Hermes, JobOps e Discord
  cli/                 # execução, diagnóstico, revisão e reconciliação
tests/
  fixtures/            # listagens por fonte, documentos sintéticos e respostas simuladas
deploy/                # Docker Compose, volumes e exemplo de ambiente sem valores secretos
docs/                  # especificação, decisões e planos
```

O agendador e a CLI iniciam o mesmo fluxo. O processador lê a próxima tarefa, usa o módulo da etapa e grava o resultado e o próximo trabalho juntos. O domínio recebe dados e o instante de avaliação como entrada, de modo que os testes de datas e pontuação dispensam rede e relógio real. Os clientes externos traduzem formatos e erros de protocolo.

## Limites da primeira entrega

- **Prova controlada** com edital sintético, destinos isolados e repetição sem duplicatas.
- **MVP funcional** com uma fonte pública validada. O primeiro alvo é o Hospital Vila Nova.
- **Piloto completo** com as três instituições das UPAs e evidência de reutilização com outro perfil.
- **Depois do piloto** avaliar a expansão de fontes. Para classificar vagas nativas, primeiro provar leitura, reconhecimento das importações próprias e prevenção de ciclos.

Ficam fora do MVP o frontend próprio, a candidatura automática, redes sociais, descoberta automática de portais na agenda e automação própria de navegador. A renderização JavaScript fica no Firecrawl. Uma página que exija login ou bloqueie a coleta permanece desativada.
