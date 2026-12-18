# 07 · Operar uma fonte real e ampliar para o piloto

[Ordem de execução](../../README.md) · [Cadastro de fontes e perfis](../fontes-e-perfis.md)

**Entrada** — prova controlada do plano 06 e validações externas dos planos 01 e 03. Tratar cada marco separadamente.

## Marco A — MVP funcional com uma fonte

- [ ] **7.1** Preparar `deploy/` na VM Docker. Iniciar o [Firecrawl](../firecrawl.md) antes do coletor e validar isolamento de saída, incluindo redirecionamentos e subrecursos do navegador. Fixar as versões testadas, usar permissões reduzidas, volumes independentes, rede interna para APIs e segredos pelo ambiente. Manter a agenda do JobOps separada. Validar persistência com reinício e restauração em ambiente isolado.
- [ ] **7.2** Configurar limites de download, páginas, tempo, memória e retenção de temporários. Medir cada contêiner do Firecrawl e simular indisponibilidade da API. Começar com um OCR simultâneo. Os valores do handoff são estimativas para teste — 2 vCPUs, 2 GB de RAM e 10 GB de disco para o coletor, 2 vCPUs e 2–4 GB de RAM para o JobOps, com inferência externa.
- [ ] **7.3** Testar a configuração real do Hospital Vila Nova, conferir manualmente referências e anexos e habilitar só essa fonte. Começar com um ciclo manual e depois acompanhar a agenda. Conferir a extração e a decisão com o original.
- [ ] **7.4** Confirmar com o usuário os municípios, modalidades, limiares e canal. Liberar avisos somente com perfil completo, webhook configurado e confirmação do JobOps. Verificar que o gateway do Hermes não repete a publicação.
- [ ] **7.5** Conferir uma oportunidade elegível no painel, validar o aviso prioritário no canal autorizado e repetir o ciclo. Se não houver vaga aberta, registrar a cobertura observada e manter pendente a demonstração real correspondente. Não anunciar vaga fictícia como real.

**Aceite A** — uma fonte pública funcional e evidência da cadeia até o painel e o canal, sem duplicatas na repetição. Identificar separadamente resultados reais e simulados.

## Marco B — reutilização e três instituições

- [ ] **7.6** Em ambiente isolado, usar o edital fictício do plano 06 e acrescentar o segundo perfil de teste apenas por YAML. Reprocessar o texto salvo. Verificar dois registros de correspondência, uma vaga, nenhum download ou OCR adicional e nenhum alerta duplicado.
- [ ] **7.7** Após identificar as outras duas operadoras, validar separadamente domínio, portal, acesso, amostras, cadastro e agenda. Repetir os testes de descoberta para cada uma. Confirmar que uma fonte em erro não interrompe as demais.
- [ ] **7.8** Medir por fonte e período o total de documentos, falhas, tamanho e idade da fila, tempo por página, pico de memória, vagas importadas, revisões e alertas. Para estimar relevância, registrar quantas vagas foram consideradas pertinentes entre as avaliadas manualmente. Informar o tamanho da amostra e deixar a taxa em aberto se a amostra for vazia.

**Aceite B** — as três instituições têm evidência individual de consulta, o segundo perfil reaproveita conteúdo e o relatório permite decidir se há capacidade para expansão.

## Interromper e retomar

Em caso de ruído, desligar o envio de avisos e revisar os pendentes antes de reativar. Se o layout mudar, desativar a fonte afetada e preservar o checkpoint. Para reverter uma atualização, suspender os processadores, preservar os volumes, conferir compatibilidade das migrações e usar a revisão anterior testada. Após restauração, reconciliar entregas externas antes de liberar a fila.

[Próximo · 08 — Expansão](08-expansao.md)
