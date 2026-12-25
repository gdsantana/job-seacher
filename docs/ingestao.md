# Ingestão e recomendações

Todas as fontes reais estão desativadas na configuração distribuída. O Firecrawl é o único motor web, enquanto Hermes e Discord são integrações separadas. A validação de integrações reais Hermes e Discord continua pendente.

## Relatórios locais

A ingestão offline lê JSONs já coletados e grava oportunidades no SQLite sem acesso à rede nem criação de alertas. O [guia do dashboard](dashboard.md#importar-relatórios-locais) apresenta comandos, formatos, simulação e limites de atualização. Use um banco separado para experimentar.

## Coleta direta

Gupy e Sesc usam `structured: true` na configuração distribuída. A Gupy combina mapa e até 20 buscas por termos e cidades, com até 30 detalhes por ciclo: vagas abertas já conhecidas, resultados de busca e os anúncios mais novos do mapa. Apenas URLs em domínios permitidos são aceitas. A lista atual permite `oralsin.gupy.io`, portanto não representa toda a Gupy. Para incluir outros empregadores, declare `boards` com as URLs exatas `https://EMPRESA.gupy.io/`, inclua entre elas a `listing_url` e acrescente cada host a `allowed_domains`. O Sesc restringe a coleta a anúncios do Sesc em Porto Alegre. Ambas dependem da estrutura atual dos portais e dos perfis ativos.

A Prefeitura mantém por padrão a descoberta documental por listagem. Para usar o modo estruturado, configure `structured: true` e um par de URLs HTTPS distintas em `notice_url` e `schedule_url`, ambas PDFs explícitos em domínios permitidos. O parser é específico do layout de Odontologia suportado e pode falhar com outros editais. Com `structured: false` ou sem esse campo, permanece a descoberta documental padrão por listagem e seletor. Não confunda referências a PDFs com vagas.

Antes de ativar uma fonte, inicie o [Firecrawl](firecrawl.md) e teste-a ainda desativada. O teste acessa a rede, mas não grava vagas nem envia alertas. A Prefeitura distribuída testa a listagem documental, não o par de PDFs estruturado.

```sh
uv run job-searcher config validate
uv run job-searcher sources test gupy
uv run job-searcher sources test sesc_rs
uv run job-searcher sources test prefeitura_poa
```

Para um piloto autorizado, copie os arquivos de configuração e ajuste somente a cópia. Depois de revisar os domínios, o perfil e as condições de acesso, altere `enabled` para `true` apenas na fonte escolhida. Para a Prefeitura estruturada, inclua também as duas URLs e o modo descritos acima. Valide e teste a cópia antes do ciclo manual.

```sh
CONFIG_PILOTO="$(mktemp -d)"
cp config/sources.yaml config/profiles.yaml "$CONFIG_PILOTO/"
uv run --frozen job-searcher --config "$CONFIG_PILOTO" config validate
uv run --frozen job-searcher --config "$CONFIG_PILOTO" sources test gupy
```

Edite `"$CONFIG_PILOTO/sources.yaml"` para ativar a fonte escolhida somente após a revisão. Valide novamente e execute o ciclo manual. Substitua `gupy` pela fonte escolhida. `sources run` exige fonte ativa e grava no banco indicado.

```sh
uv run --frozen job-searcher --config "$CONFIG_PILOTO" config validate
uv run --frozen job-searcher --config "$CONFIG_PILOTO" --db data/piloto.sqlite sources run gupy
uv run --frozen job-searcher --config "$CONFIG_PILOTO" --db data/piloto.sqlite api
```

Para execução contínua, use `uv run --frozen job-searcher --config "$CONFIG_PILOTO" --db data/piloto.sqlite serve`. Mantenha apenas uma instância do agendador por banco. Para fontes estruturadas, a agenda só atualiza o relógio quando existe perfil ativo aplicável. A coleta respeita `interval_minutes`. O comando manual não espera o intervalo.

Um anúncio com erro não descarta o lote: as vagas válidas são importadas e a fonte registra “Coleta parcial” com o motivo. Se a listagem ou todos os itens falharem, nada é importado, o último sucesso é preservado e a nova tentativa ocorre em até 15 minutos. Um campo opcional inválido fica vazio. Remuneração em texto livre, como “A combinar”, mantém a vaga sem salário. A validação resolve destinos DNS e rejeita endereços não públicos, limita chamadas por domínio a uma por segundo e valida também a URL final retornada. Corrija configuração, acesso ou mudança de layout e execute outro ciclo. Consulte `sources list` e `status` com o mesmo banco e configuração. O SQLite preserva os dados ao fechar e reabrir o processo. As filas do fluxo documental têm tentativas e revisão próprias, descritas em [operação](retomada.md). Uma entrega incerta exige reconciliação antes de repetir o envio. A reconciliação não bloqueia uma nova ingestão da vaga.

Na Gupy, vale o prazo visível na página. O prazo do JSON-LD só é usado quando não há prazo visível. Só uma URL de vaga revisitada e rejeitada, inclusive com HTTP 404 ou 410, pode sinalizar ausência. A amostragem de busca não permite inferir que uma vaga sumiu. No Sesc, ausência sinaliza revisão apenas quando a listagem foi completa e não há indício de paginação. Vagas que reaparecem voltam a ser avaliadas. Mudanças que deixam de corresponder aos perfis ativos removem a correspondência atual, sem apagar o histórico. Para recomendações estruturadas, palavras-chave e exclusões do perfil filtram as vagas antes da consulta ao Hermes.

Para experimentar o par público CP 871, acrescente os campos abaixo à entrada existente `prefeitura_poa` na cópia. Mantenha `enabled: false` durante o teste e ative apenas após a revisão. O prazo desse concurso já está encerrado.

```yaml
    structured: true
    notice_url: "https://prefeitura.poa.br/sites/default/files/usu_doc/sites/smap/EDITAL%20DE%20ABERTURA%20044-2026.pdf"
    schedule_url: "https://prefeitura.poa.br/sites/default/files/usu_doc/sites/smap/ANEXO%20%C3%9ANICO%20DO%20EDITAL%20DE%20RETIFICA%C3%87%C3%83O%20048-2026%20%E2%80%93%20CRONOGRAMA%20ESTIMADO%20DE%20EXECU%C3%87%C3%83O.pdf"
```

Valide a configuração e use `sources test prefeitura_poa` com `--config "$CONFIG_PILOTO"` antes de ativar. A pasta temporária permanece disponível durante a sessão e pode ser removida após o uso.

## Recomendações e alertas

`recommend` é uma consulta opcional ao Hermes sobre até 20 oportunidades abertas e elegíveis no banco, de fontes e perfil ativos. Requer `HERMES_URL`, `HERMES_MODEL` e `HERMES_KEY`. Envia os campos públicos selecionados e preferências do perfil, sem URL da fonte ou nota. Verifique o isolamento e a política de privacidade do serviço antes de usar dados reais. A consulta sem opção de fila abre o banco em leitura e não agenda mensagens.

```sh
uv run --frozen job-searcher --config "$CONFIG_PILOTO" --db data/piloto.sqlite recommend --profile odontologia
```

`--queue-discord` pode enfileirar recomendações inéditas elegíveis. Também pode reativar um alerta suspenso somente antes de qualquer tentativa real de envio. Entregas confirmadas ou incertas não são duplicadas. A recomendação não envia diretamente. Exige cidades preferidas no perfil, dados ainda atuais e decisão prioritária válida. O worker revalida o perfil atual e o domínio da vaga no despacho, e entrega somente com webhook configurado e fonte ativa. Os fluxos documental e estruturado geram alertas prioritários por si sós, no máximo um por vaga, independentemente de `recommend`. A ingestão offline não cria alertas.

A coleta estruturada pontua cada vaga pelo perfil. Prazo ausente, divergente ou alterado e ausência na listagem abrem uma revisão, visível em `review list` e encerrada automaticamente quando uma coleta resolve a causa. Uma vaga aprovada volta à revisão se o prazo aprovado mudar ou desaparecer. O Sesc não publica prazo, portanto suas vagas dependem de conferência e não geram alerta automático. Na primeira coleta após atualizar uma instalação antiga, vagas abertas já salvas que atinjam o limiar podem ser notificadas.

Para desligar novas coletas, marque a fonte como desativada e reinicie o processo que lê a configuração. Para interromper entregas, pare o worker e retire o webhook do ambiente antes de reiniciá-lo. Tarefas pendentes podem ser retomadas quando a fonte e o webhook forem novamente habilitados. Confira o estado antes de reativar.
