# Fontes, conectores e perfis

[Índice](../README.md) · [Plano 02](planos/02-base.md) · [Plano 03](planos/03-descoberta.md)

**Para cadastrar um site**, identificar a instituição e a plataforma, verificar o acesso público, escolher um adaptador e testar uma amostra antes de ativar a agenda. **Para mudar a busca**, editar o perfil e reavaliar o texto salvo. A lista de sites continua a mesma.

Os campos adicionais de seleção, modalidade e pesos abaixo são uma proposta de implementação. Os valores de teste não expressam preferências confirmadas.

## Entrada em `config/sources.yaml`

```yaml
sources:
  - id: vila_nova
    name: Hospital Vila Nova
    enabled: false
    listing_url: null
    adapter: null
    allowed_domains: []
    interval_minutes: 180
    ocr: auto

  # Usar apenas em teste com HTTP simulado.
  - id: prefeitura_exemplo
    name: Prefeitura Exemplo
    enabled: true
    listing_url: https://example.org/concursos
    adapter: html
    allowed_domains: [example.org]
    link_selector: "article a.edital"
    interval_minutes: 120
    ocr: auto
```

- Validar na inicialização IDs únicos, tipos e intervalos positivos. Fonte ativa exige URL HTTP(S) pública, host permitido, adaptador registrado e os parâmetros exigidos por ele. O HTML configurável requer um seletor válido.
- Manter fontes pendentes desativadas. A agenda e a execução manual ignoram ou recusam fontes desativadas. Permitir teste explícito apenas com configuração completa, sem avançar a agenda nem publicar.
- Guardar última tentativa, último sucesso, validadores HTTP e posição de leitura no SQLite. O YAML representa a configuração desejada.
- Começar com prefeituras a cada 120 minutos, hospitais a cada 180 e clínicas e portais a cada 360. Limitar simultaneidade por domínio, inclusive quando instituições compartilham o portal.

## Contrato de um conector

| Operação | Responsabilidade | Saída mínima |
|---|---|---|
| `discover(source, checkpoint) -> DiscoveryBatch` | Ler listagem e paginação, resolver links relativos e reconhecer lista vazia | Referências com URL, título, ID externo e data quando disponíveis, anexos, metadados e próximo checkpoint opcional do lote |
| `fetch(reference) -> RawDocument` | Obter uma página ou anexo pelo cliente HTTP comum, no contexto da fonte | URL final, tipo, conteúdo e validadores HTTP, ou indicação de conteúdo inalterado |

O adaptador interpreta o portal. O núcleo controla limites, novas tentativas, histórico, extração e entregas. Preferir HTML configurável, depois RSS ou API pública se o portal oferecer. Criar código específico apenas quando os formatos existentes não expressarem a navegação. Uma lista vazia exige evidência de que a página esperada carregou. Se a estrutura sumiu, registrar falha de layout e preservar a posição anterior.

**Exemplo de mudança.** A notícia aponta para um edital e duas tabelas. Guardar a notícia como origem e o edital como fonte primária. Validar os domínios de cada destino antes de seguir links. Registrar a relação entre anexos e edital. Revalidar também os anexos conhecidos em ciclos posteriores, pois a listagem pode ficar igual enquanto o PDF é substituído. Detalhes em [persistência](persistencia.md).

## Entrada em `config/profiles.yaml`

```yaml
profiles:
  - id: odontologia
    enabled: true
    keywords: [dentista, cirurgião-dentista, odontólogo, odontopediatra, odontopediatria]
    priority_keywords: [odontopediatra, odontopediatria]
    preferred_cities: [Porto Alegre]
    accepted_modalities: []
    excluded_terms: []
    source_ids: []
    weights: {priority_role: 50, role: 35, city: 30, modality: 20}
    review_threshold: 40
    import_threshold: 60
    notify_threshold: 85
```

- `source_ids: []` abrange todas as fontes ativas. Uma lista preenchida restringe o perfil aos IDs conhecidos e ativos nela. Um perfil desativado não participa da decisão.
- `accepted_modalities: []` sinaliza preferência pendente. Confirmar o significado de modalidade e os valores aceitos com o usuário. Enquanto faltar região ou modalidade, reter oportunidades plausíveis para revisão. Para o teste fictício, usar `preferred_cities: [Porto Alegre]` e `accepted_modalities: [presencial]`.
- Exigir ID único, termos de busca, pesos não negativos com máximo total de 100 e `0 <= review_threshold < import_threshold <= notify_threshold <= 100`. A pontuação de cargo usa apenas um dos dois pesos. Versionar a configuração efetiva por perfil.
- Para incluir outro perfil, copiar a estrutura com novo ID e critérios, validar e reavaliar as versões persistidas. Exemplo de teste de sobreposição — um segundo perfil com `keywords: [odontopediatra, odontopediatria]` também encontra a oportunidade do edital 42/2026.

## CLI proposta

| Comando futuro | Efeito |
|---|---|
| `job-searcher config validate` | Informar erros por arquivo, ID e campo, sem imprimir segredos |
| `job-searcher sources list` | Exibir estado, agenda, último sucesso e erro por fonte |
| `job-searcher sources test vila_nova` | Mostrar amostra de referências e anexos sem publicar ou alterar checkpoint |
| `job-searcher sources run vila_nova` | Executar um ciclo de uma fonte ativa pelo fluxo normal |
| `job-searcher profiles reprocess odontologia` | Reavaliar o texto salvo sob as regras vigentes, respeitando entregas anteriores |

## Cadastro progressivo

| Fase | Identificadores | Situação inicial |
|---|---|---|
| MVP funcional | `vila_nova` | Hospital Vila Nova. Confirmar página oficial, domínios e método de acesso. |
| Piloto | `upa_operadora_2`, `upa_operadora_3` | Aguardar nomes e URLs das outras instituições das UPAs de Porto Alegre. |
| Expansão | `senac_rs`, `senai_rs`, `sesc_rs` | Identificar os portais e verificar se compartilham plataforma. |
| Expansão complementar | `sesi_rs`, `fecomercio_rs`, `fiergs` | Avaliar da mesma forma e documentar cobertura. |
| Expansão contínua | Um ID por instituição | Prefeituras, hospitais, clínicas e notícias locais. |

Todos os registros reais começam desativados. A prefeitura fictícia pertence somente aos testes.
