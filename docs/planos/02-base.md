# 02 · Montar a base do coletor

[Ordem de execução](../../README.md) · [Arquitetura](../arquitetura.md) · [Persistência](../persistencia.md)

**Entrada** — contratos internos do handoff, [exemplos YAML](../fontes-e-perfis.md) e resultados disponíveis do plano 01. Todo o aceite desta etapa roda localmente.

## Execução

- [ ] **2.1** Criar o projeto Python e o comando `job-searcher` conforme a estrutura proposta. Preparar testes com banco temporário, relógio controlado e HTTP simulado. Manter env local, bancos e documentos coletados fora do Git.
- [ ] **2.2** Implementar leitura e validação dos dois YAML, seleção de perfis, registro de adaptadores e comandos `config validate` e `sources list`. Usar um adaptador simulado nos testes. Cadastrar as fontes reais desativadas.
- [ ] **2.3** Criar migrações SQLite para fontes, documentos, versões, páginas, tarefas, análises, vagas, evidências, perfis, correspondências, histórico, revisões e entregas. Exercitar as chaves únicas descritas em persistência.
- [ ] **2.4** Implementar gravação atômica do trabalho seguinte, reserva com prazo, recuperação de reserva vencida, limite de tentativas e espera crescente. Separar processamento local de envio externo incerto.

## Testes de saída

- [ ] Iniciar com uma base vazia e reiniciar com a mesma base. Manter o histórico e a versão das migrações.
- [ ] Rejeitar ID duplicado, fonte ativa incompleta, domínio incompatível, adaptador desconhecido, perfil com fonte inexistente e limiares invertidos. Aceitar cadastro pendente desativado.
- [ ] Disputar a mesma tarefa com dois processadores. Apenas um obtém a reserva. Simular queda, avançar o relógio e provar que o titular antigo não sobrescreve a conclusão do novo.
- [ ] Interromper entre gravação de resultado e próxima tarefa. A transação deve preservar ambos ou nenhum. Repetir o lote sem duplicar versão ou entrega.

**Evidência** — registrar comando e resultado dos testes, versão da migração e saída sanitizada de `sources list`.

[Próximo · 03 — Descoberta](03-descoberta.md)
