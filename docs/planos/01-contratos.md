# 01 · Validar os contratos externos

[Ordem de execução](../../README.md) · [Contratos esperados](../integracoes.md)

**Entrada** — [edital fictício](../processamento.md), ambiente isolado para o JobOps e acesso interno ao perfil de teste do Hermes. Manter o webhook desligado. O objetivo é identificar incompatibilidades antes de desenvolver os clientes.

## Execução

- [ ] **1.1** Clonar [DaKheera47/job-ops](https://github.com/DaKheera47/job-ops) ao lado deste repositório. Selecionar uma revisão, conferir o esquema da rota manual no clone e subir a versão correspondente com volume de teste. Registrar tag, commit e identificação da imagem.
- [ ] **1.2** Identificar autenticação, campos obrigatórios, resposta de sucesso e formas de consultar uma importação. Enviar A1 com `skipTailoring: true`. Conferir no painel origem, estado, cargo, instituição, prazo, páginas e link. Verificar ausência de geração de currículo e pontuação automática nessa importação.
- [ ] **1.3** Reenviar A1 e depois enviar B2 com a mesma URL. Anotar respostas, IDs e contagem no painel após cada tentativa. Verificar se a versão permite consultar e editar o prazo sem recriar a vaga. Manter revisão manual como regra inicial.
- [ ] **1.4** No CT 106, validar isolamento de ferramentas e sessões do classificador. Da rede do coletor, testar rejeição sem credencial e chamada autenticada com trechos sintéticos. Conferir o envelope, a resposta por cargo e as evidências. Confirmar que o teste não publica no Discord.
- [ ] **1.5** Salvar exemplos sanitizados em `tests/fixtures/integrations/` para construir os clientes sem serviços ativos. Fixar a versão que passou e vincular a documentação do contrato ao commit testado.

## Evidência a preencher

| Verificação | Resultado observado |
|---|---|
| Revisão, imagem, autenticação e campos JobOps | Pendente |
| A1, A1 repetido e B2 com a mesma URL | Pendente |
| Consulta, edição e reconciliação disponíveis | Pendente |
| Versão, isolamento, autenticação e resposta Hermes | Pendente |

**Saída** — demonstrar uma importação no painel e uma classificação válida e isolada. Para limitações de URL ou edição, documentar o caminho de revisão. Se faltar infraestrutura, avançar nos testes locais com simulações identificadas e manter a validação real em aberto.

[Próximo · 02 — Base do coletor](02-base.md)
