# 09 · Dashboard de consulta em React

[Índice](../../README.md) · [ADR 003](../architecture/adr/003-dashboard-react.md) · [Contrato e experiência](../dashboard.md)

Este trabalho pode avançar com a amostra local enquanto o piloto de coleta está pendente. Executar os marcos em ordem. Manter a interface separada da instalação Python.

## 9.1 · Prévia local

- [x] Iniciar React, TypeScript e Vite em `frontend/`, com Radix Themes e dependências travadas no npm.
- [x] Montar consulta por texto, fonte e situação. Exibir a publicação original e diferenças de prazo. Preservar os filtros ao voltar dos detalhes no celular.
- [x] Verificar build, busca por “cirurgiao”, retorno da lista vazia e os links das quatro oportunidades de exemplo.

**Aceite** — a amostra abre sem backend e identifica claramente sua data. Conferir tela larga, larguras de 390 e 320 px, navegação e abertura do anúncio em nova aba.

## 9.2 · Consolidar o acervo para leitura

- [ ] Mapear os resultados das fontes para o contrato de oportunidade. Documentar o tratamento de anúncios sem número de edital. Uma amostra JSON não deve entrar no banco automaticamente.
- [ ] Definir a projeção em Python sobre as oportunidades, revisões e versões existentes. Preservar a origem de cada registro e a associação com múltiplos perfis. Calcular a situação atual pelo relógio do servidor.
- [ ] Testar perfis sobrepostos, dois cargos no mesmo edital, ausência de prazo, retificação, encerramento e virada do dia em Porto Alegre.

**Aceite** — duas leituras idênticas produzem o mesmo conjunto de IDs. Consultar não cria tarefa, altera revisão ou envia mensagem.

## 9.3 · Disponibilizar a API Python

- [ ] Implementar `GET /api/v1/jobs` em processo de consulta, com conexão SQLite somente leitura, seleção explícita de campos e montagem do contrato. Usar banco temporário nos testes.
- [ ] Testar resposta normal, lista vazia, banco ausente, filtros de privacidade e resposta sem segredos. Conferir que o endpoint funciona com coleta e webhook desligados.

**Aceite** — validar o [exemplo de resposta](../dashboard.md#contrato-proposto-da-api-python) e cobrir indisponibilidade com HTTP 503. Nenhum processo web inicia outro agendador.

## 9.4 · Conectar o React

- [ ] Substituir a amostra na entrada da aplicação por um cliente que valide a resposta. Reservar a amostra a um modo de demonstração explícito. Exibir a hora da consulta, carregamento, acervo vazio e erros recuperáveis.
- [ ] Testar integração com dados controlados, navegação por teclado, leitor de tela, rotação do celular e detalhes de uma vaga após alteração do filtro.

**Aceite** — as contagens coincidem com as oportunidades da API. Erros não aparecem como zero vagas. Links abrem a publicação original e prazos não mudam com o fuso do dispositivo.

## 9.5 · Publicar na rede privada

- [ ] Servir o build estático e encaminhar apenas `/api/` ao serviço Python. Definir autenticação e testar ausência de acesso público ou de segredos nos arquivos gerados.
- [ ] Conferir reinício dos serviços, consulta simultânea à coleta e recuperação do volume. Registrar o procedimento em [retomada](../retomada.md).

**Aceite** — a indisponibilidade do dashboard não interrompe a coleta e uma leitura continua possível durante falha de acesso aos portais.
