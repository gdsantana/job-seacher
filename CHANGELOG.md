# Changelog

## [0.2.1](https://github.com/gdsantana/job-seacher/compare/v0.2.0...v0.2.1) (2026-12-25)


### Bug Fixes

* gera alertas das fontes estruturadas e recupera vagas retidas ([#3](https://github.com/gdsantana/job-seacher/issues/3)) ([3100c53](https://github.com/gdsantana/job-seacher/commit/3100c533bab5e0d5aa3d41a386ed3c5ba0da2859))

## [0.2.0](https://github.com/gdsantana/job-seacher/compare/v0.1.0...v0.2.0) (2026-12-22)


### Features

* instala serviços com curl e Docker Compose ([5a50093](https://github.com/gdsantana/job-seacher/commit/5a500939e3211370a673538c969a3d70f99367b7))

## 0.1.0 (2026-12-20)


### Features

* adiciona configuração, fila SQLite e descoberta HTML com controle de versões ([4b207b6](https://github.com/gdsantana/job-seacher/commit/4b207b6f003be3558239de8a012e4034b9acdb99))
* centraliza a coleta de sites e editais no Firecrawl ([3a33f39](https://github.com/gdsantana/job-seacher/commit/3a33f39595d42fac2eb4ea8d6bab281b197469ce))
* classifica vagas abertas com Hermes e protege o envio opcional ao Discord ([a2392b2](https://github.com/gdsantana/job-seacher/commit/a2392b276eb99ad71d73203e6593671ba92e1170))
* conecta o dashboard React à API e isola o modo de demonstração ([310e0aa](https://github.com/gdsantana/job-seacher/commit/310e0aacddc184e74997ed7429e660e02eb5488c))
* consulta vagas persistidas no SQLite por uma API local de leitura ([cf78e9e](https://github.com/gdsantana/job-seacher/commit/cf78e9e38e3e86fea625c4769ebdda84726989f5))
* controla entregas e revisões com histórico e reconciliação de envios ([2ada0f6](https://github.com/gdsantana/job-seacher/commit/2ada0f61a71b9e425b8b8532b1183d56464073ae))
* empacota dashboard, API e coletor para o homelab ([c88b93b](https://github.com/gdsantana/job-seacher/commit/c88b93b20453b5e7a0c00d4ad3605bee05af0e58))
* executa o fluxo de coleta e reprocessamento pela CLI e pelo agendador ([3ade119](https://github.com/gdsantana/job-seacher/commit/3ade119617806a239e678e8d3507cdee81157252))
* extrai texto e imagens com OCR e integra Hermes, JobOps e Discord ([bda928a](https://github.com/gdsantana/job-seacher/commit/bda928a03d8d724968943da9993b629c3fdb6370))
* extrai uma vaga do Sesc em Porto Alegre com Firecrawl local ([270d17c](https://github.com/gdsantana/job-seacher/commit/270d17c48c53e8d1c161412fc615e26a74960c63))
* extrai vagas da Gupy, do Sesc e de editais de Porto Alegre diretamente pelo Firecrawl ([cfafa92](https://github.com/gdsantana/job-seacher/commit/cfafa927a4adcf036f718d0beace9d5a009bf8f0))
* importa lotes de JSON pela CLI com simulação em memória e filtro de cargos ([93388ab](https://github.com/gdsantana/job-seacher/commit/93388abcbe89e673b7142724dfa18c77d464e2fc))
* inicia o dashboard React com Radix Themes e documenta a API de consulta ([d0b6950](https://github.com/gdsantana/job-seacher/commit/d0b69504fc08703602a3f1515dd8818eb1a1a9d6))
* instala e atualiza o homelab com backup verificado do SQLite ([f16ce21](https://github.com/gdsantana/job-seacher/commit/f16ce2113a2aa497165fdf4271b3ba9fe715314d))
* integra coleta direta à CLI e à agenda persistente por fonte ([8bb024b](https://github.com/gdsantana/job-seacher/commit/8bb024b25a2234d6eb9bff13760128c182cf8944))
* isola o OCR por região e adiciona prova Docker com JobOps descartável ([3e0052b](https://github.com/gdsantana/job-seacher/commit/3e0052b26c08fec7351ecd36599cd69fb741d9e3))
* normaliza vagas de três fontes e preserva histórico por identidade no SQLite ([ded24c0](https://github.com/gdsantana/job-seacher/commit/ded24c00ac7deeda29844560874e35d8e9f909c2))
* valida evidências e pontua oportunidades por perfil com fonte de teste de Porto Alegre ([e0bb9bc](https://github.com/gdsantana/job-seacher/commit/e0bb9bcb3b016ec65e56ce8c06fa1c4b9dd78eae))
* valida vagas de dentista na região de Porto Alegre com Firecrawl local ([05b0ef7](https://github.com/gdsantana/job-seacher/commit/05b0ef7c3b363c7a36819e9869257fd927c08087))


### Bug Fixes

* confere o domínio da vaga novamente antes do alerta recomendado ([de56c0f](https://github.com/gdsantana/job-seacher/commit/de56c0fe4e0b6438b88ef8fb80c39d80ff399027))
* migra decisões legadas do SQLite sem gerar entregas ([2e84714](https://github.com/gdsantana/job-seacher/commit/2e84714a792a310b1a3701b0dce553178e35dd6e))
* permite nova recomendação de alerta suspenso antes do envio ([a871a5b](https://github.com/gdsantana/job-seacher/commit/a871a5b0cf002f3f6682484af01fb157bd2f9e7e))
* preserva identificadores públicos de vagas e lê decisões legadas no painel ([7da01eb](https://github.com/gdsantana/job-seacher/commit/7da01eb52e6f83e530722b9836109f0b795e3cb7))
* reavalia vagas e perfis na ingestão e antes de consultar o Hermes ([23d3d9c](https://github.com/gdsantana/job-seacher/commit/23d3d9cf4f81c94a514ff7d185d86ef5089ea9d3))
* reconcilia vagas ausentes e preserva a agenda sem perfis aplicáveis ([4dad0cf](https://github.com/gdsantana/job-seacher/commit/4dad0cfa4947e51dbfab20fed942742b6f00737b))
* respeita o início das inscrições da Prefeitura na consulta e nos alertas ([1c3195e](https://github.com/gdsantana/job-seacher/commit/1c3195e9d14a96fd64d608e0660d33c6ed5a23ce))
* revalida perfis antes do envio e detalha a fila de revisão ([3630c5b](https://github.com/gdsantana/job-seacher/commit/3630c5b23edc5fd336395871bb6e5a2ecbfbd839))
* valida destinos e limita chamadas do Firecrawl por domínio ([f733361](https://github.com/gdsantana/job-seacher/commit/f7333611755e7a815c03384e22cef55b701e1fbd))


### Continuous Integration

* publica imagens e pacote de deploy com Release Please ([0efb39e](https://github.com/gdsantana/job-seacher/commit/0efb39e2cdaff216c18baa27b60d0a615db720a3))
