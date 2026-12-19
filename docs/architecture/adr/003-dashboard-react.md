# 003 · Dashboard React separado do backend Python

**Decisão aceita em 19/12/2026.** A primeira tela responde a três perguntas. Que vagas foram encontradas? Quais prazos merecem conferência? Onde está a publicação original?

## Fronteira

O projeto em `frontend/` tem dependências, testes e build próprios. React, TypeScript e Vite compõem a aplicação. [Radix Themes](https://www.radix-ui.com/themes/docs/overview/getting-started) fornece tema e controles. A folha de estilos da biblioteca entra uma vez, antes dos estilos locais, e `Theme` envolve a aplicação. Usar componentes nativos para links e formulários simples.

O Python controla a identidade e a situação de cada oportunidade, as regras de prazo e o acesso ao SQLite. A tela consome uma representação de leitura. Não roda coleta, calcula pontuação, recebe chaves de serviço ou abre o arquivo do banco. O acervo continua funcional se a interface estiver desligada.

## Entrega incremental

A prévia usa uma amostra pública e datada. A próxima entrega adiciona um endpoint de consulta no backend e substitui a amostra no ponto de entrada do React. A indisponibilidade do endpoint precisa ficar visível. Não carregar a amostra automaticamente quando uma consulta real falhar.

Em produção, servir o build estático e encaminhar `/api/` ao Python pela mesma origem privada. A separação dos projetos permite publicar a interface sem instalar Node na imagem do coletor. Definir controle de acesso no proxy antes de liberar o endereço fora da máquina local.

## Limites

O primeiro painel é de consulta. Edição de prazo, aprovação, arquivamento e reconciliação continuam fora da tela. Mudanças nas ações exigem contrato próprio de autenticação, autorização e auditoria. Ver [fluxos e contrato](../../dashboard.md) e [plano de implementação](../../planos/09-dashboard.md).
