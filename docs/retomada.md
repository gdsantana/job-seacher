# Retomada do MVP

O [índice](../README.md) descreve o escopo. Use `git log -8 --oneline` para localizar os marcos locais e `git status --short` para conferir trabalho pendente. Não há publicação automática dos commits.

## Plano 01 — contrato observado em ambiente isolado

Em 18/12/2026, clone separado [JobOps v0.14.0, revisão 7fac74f](https://github.com/DaKheera47/job-ops/blob/7fac74fc709aa64ba7b590042757101e39c5ec60/orchestrator/src/server/api/routes/manual-jobs.ts#L280). Imagem testada `ghcr.io/dakheera47/job-ops@sha256:4e94e734b03030a6299b4562d9d52b21185d7e3b797342bb30926039dfc92ab1`. Contêiner sem rede externa, armazenamento temporário, usuário sintético. Para repetir, use instância descartável vazia, configure a conta local e faça login via `POST /api/auth/login` com username e password. Use `data.token` como Bearer sem gravá-lo.

| Operação | Resultado real |
|---|---|
| POST anônimo de importação | HTTP 401 |
| [Requisição A1](../tests/fixtures/integrations/jobops-request.json) em `POST /api/manual-jobs/import` | HTTP 200. GET `/api/jobs/{id}` confirmou origem manual, estado discovered, prazo e URL. Pontuação, resumo personalizado e caminho de PDF nulos. |
| Repetição do mesmo A1 | HTTP 409, conflito |
| Trocar A1 por B2 mantendo a URL | HTTP 200, mesmo ID remoto. A leitura devolveu o sourceJobId de A1. Bloquear a confirmação de B2 e revisar a colisão. |

A verificação acima foi por API. Faltam inspeção visual do painel, edição de prazo, validação do perfil isolado do Hermes no CT 106 e piloto no homelab. Manter os envios desligados durante testes.
