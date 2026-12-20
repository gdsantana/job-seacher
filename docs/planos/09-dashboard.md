# 09 · Dashboard de consulta em React

[Índice](../../README.md) · [ADR 003](../architecture/adr/003-dashboard-react.md) · [Contrato e experiência](../dashboard.md)

Este trabalho pode avançar com a amostra local enquanto o piloto de coleta está pendente. Executar os marcos em ordem. Manter a interface separada da instalação Python.

## 9.1 · Prévia local

- [x] Iniciar React, TypeScript e Vite em `frontend/`, com Radix Themes e dependências travadas no npm.
- [x] Montar consulta por texto, fonte e situação. Exibir a publicação original e diferenças de prazo. Preservar os filtros ao voltar dos detalhes no celular.
- [x] Verificar build, busca por “cirurgiao”, retorno da lista vazia e os links das quatro oportunidades de exemplo.

**Aceite** — a amostra abre sem backend e identifica claramente sua data. Conferir tela larga, larguras de 390 e 320 px, navegação e abertura do anúncio em nova aba.

## 9.2 · Consolidar o acervo para leitura

A projeção lê vagas estruturadas do fluxo de análise e da ingestão offline de relatórios suportados. Uma amostra JSON não entra no banco automaticamente. O procedimento está no [guia do dashboard](../dashboard.md).

- [x] Definir a projeção das oportunidades, revisões e versões existentes, com origem, perfis e situação calculada pelo relógio do servidor.
- [x] Testar perfis sobrepostos, dois cargos no mesmo edital, ausência de prazo, retificação, encerramento e virada do dia em Porto Alegre.
- [x] Conferir IDs estáveis e consulta sem criação de tarefas, alteração de revisão ou envio de mensagens.

## 9.3 · Disponibilizar a API Python

- [x] Implementar `GET /api/v1/jobs` em processo separado, com SQLite somente leitura e seleção explícita de campos.
- [x] Testar resposta normal, lista vazia, banco ausente com HTTP 503, privacidade e funcionamento com coleta e webhook desligados.

## 9.4 · Conectar o React

- [x] Consultar a API com validação da resposta e reservar a amostra para `?demo=1`. Exibir consulta, carregamento, lista vazia e erros recuperáveis.
- [x] Validar integração controlada, filtros, teclado e foco, recuperação de rede, larguras de 320, 390 e 844 px e fuso de Tóquio. Confirmar persistência após reinício e atualização externa do banco.
- [ ] Validar com leitor de tela e rotação física do celular.

**Aceite** — as contagens coincidem com as oportunidades da API. Erros não aparecem como zero vagas. Links abrem a publicação original e prazos não mudam com o fuso do dispositivo.

## 9.5 · Publicar na rede privada

- [x] Documentar o fluxo de Release Please, publicação de imagens e instalação inicial no homelab em [deploy](../deploy.md). A documentação não comprova implantação remota.
- [ ] Servir o build estático e encaminhar apenas `/api/` ao serviço Python. Definir autenticação e testar ausência de acesso público ou de segredos nos arquivos gerados.
- [ ] Conferir reinício dos serviços, consulta simultânea à coleta e recuperação do volume. Registrar o procedimento em [retomada](../retomada.md).

**Aceite** — a indisponibilidade do dashboard não interrompe a coleta e uma leitura continua possível durante falha de acesso aos portais.
