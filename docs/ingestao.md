# Ingestão e recomendações

Todas as fontes reais estão desativadas na configuração distribuída. O Firecrawl é o único motor web, enquanto Hermes e Discord são integrações separadas. A validação de integrações reais Hermes e Discord continua pendente.

## Relatórios locais

A ingestão offline lê JSONs já coletados e grava oportunidades no SQLite sem acesso à rede nem criação de alertas. O [guia do dashboard](dashboard.md#importar-relatórios-locais) apresenta comandos, formatos, simulação e limites de atualização. Use um banco separado para experimentar.

## Coleta direta

Gupy e Sesc usam `structured: true` na configuração distribuída. A Gupy combina mapa e até 20 buscas por termos e cidades, com até dez detalhes no total. Apenas URLs em domínios permitidos são aceitas. A lista atual permite `oralsin.gupy.io`, portanto não representa toda a Gupy. O Sesc restringe a coleta a anúncios do Sesc em Porto Alegre. Ambas dependem da estrutura atual dos portais e dos perfis ativos.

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

Para execução contínua, use `uv run --frozen job-searcher --config "$CONFIG_PILOTO" --db data/piloto.sqlite serve`. Mantenha apenas uma instância do agendador por banco. Cada fonte respeita seu `interval_minutes` na agenda. O comando manual não espera o intervalo.

Falhas de coleta estruturada registram a tentativa e o tipo de erro, sem importar parcialmente o lote. Corrija configuração, acesso ou mudança de layout e execute outro ciclo. Consulte `sources list` e `status` com o mesmo banco e configuração. O SQLite preserva os dados ao fechar e reabrir o processo. As filas do fluxo documental têm tentativas e revisão próprias, descritas em [operação](retomada.md). Uma entrega incerta exige reconciliação antes de repetir o envio.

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

A opção `--queue-discord` permite enfileirar recomendações elegíveis, mas não envia diretamente. Exige cidades e modalidades preferidas no perfil, dados ainda atuais e decisão prioritária válida. O worker entrega apenas com webhook configurado e fonte ativa. Repetições são controladas pela fila e pelas entregas. O fluxo documental legado pode gerar alertas prioritários automaticamente após análise, independentemente da consulta `recommend`. A coleta estruturada e a ingestão offline não criam alertas por si só.

Para desligar novas coletas, marque a fonte como desativada e reinicie o processo que lê a configuração. Para interromper entregas, pare o worker e retire o webhook do ambiente antes de reiniciá-lo. Tarefas pendentes podem ser retomadas quando a fonte e o webhook forem novamente habilitados. Confira o estado antes de reativar.
