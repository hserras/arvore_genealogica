# CONTEXT – Árvore Genealógica

## Objectivo
Aplicação web de árvore genealógica, com visualização e edição, autenticação e perfis (visualizador / editor / admin).

## Requisitos do utilizador
1. Árvore genealógica (modelo de dados inspirado em GEDCOM).
2. Deploy em Docker na NAS Ugreen DXP2800 (UGOS, x86_64), acesso via web (Internet via reverse proxy/HTTPS).
3. Repositório: https://github.com/hserras/arvore_genealogica.git (commit/push/pull).
4. Autenticação; permissões diferentes para editor e visualizador.
- 2 editores + vários visualizadores (raramente em simultâneo). Interface PT + EN. Média (fotos/docs) desde a 1.ª versão.
- Pessoas vivas NÃO são ocultadas aos visualizadores. Sem dados para importar (GEDCOM fica para o futuro).

## Ambiente
- Pasta do projecto: `Z:\Projectos\arvore_genealogica` (Z: = `\\192.168.1.2\Geral`). Usar sempre o caminho Z: (as ferramentas rejeitam UNC). A ferramenta `create` exige que a pasta já exista (criar com PowerShell).
- Pasta docker da NAS mapeada em `W:`.
- Git: repo inicializado na partilha; foi preciso `git config --global --add safe.directory '%(prefix)///192.168.1.2/Geral/Projectos/arvore_genealogica'` (dubious ownership em SMB).
- PC de desenvolvimento: Python 3.15 apenas, SEM Node e SEM Docker. Por isso o frontend é Jinja2 + JS simples (sem build).
- venv local FORA da partilha: `%LOCALAPPDATA%\venvs\arvore`. Executar testes com:
  `$env:DISABLE_SQLALCHEMY_CEXT_RUNTIME="1"; & $env:LOCALAPPDATA\venvs\arvore\Scripts\python.exe -m pytest -q -p no:cacheprovider`
- O Windows tem Application Control que bloqueia extensões C do SQLAlchemy 2.1 → fixado `sqlalchemy>=2.0,<2.1` (+ variável acima). No Docker/CI não é problema.

## Stack e arquitectura
- FastAPI + SQLAlchemy 2.0 + SQLite (WAL) + Jinja2 + CSS/JS simples (sem build). Imagem única `python:3.12-slim`.
- `app/main.py` (create_app, factory; headers de segurança, sessões), `app/config.py` (env), `app/models.py` (User; roles viewer<editor<admin), `app/security.py` (argon2, limiter), `app/web.py` (render, CSRF, flash, helpers), `app/deps.py` (get_db, require_role), `app/routes/{auth,pages,admin}.py`, `app/i18n.py` (dicionários pt/en), `app/templates`, `app/static`.
- Auth: cookie de sessão assinado (`arvore_session`), CSRF por formulário, bloqueio 5 falhas/15 min, limiter por IP, sessões invalidadas ao mudar palavra-passe. Primeiro admin criado por `ADMIN_USERNAME`/`ADMIN_PASSWORD` se não houver utilizadores. `SECRET_KEY` opcional (senão gerada em `data/secret_key`).
- Deploy: `.github/workflows/ci.yml` (testes + imagem em `ghcr.io/hserras/arvore_genealogica`), `docker-compose.yml` + `.env.example`; dados em `./data` montado em `/data`.

## Estado
- [2026-12-09] Fase 1 feita: login/logout, perfis, gestão de utilizadores (admin), alterar palavra-passe, i18n PT/EN, Docker, CI, README. 12 testes a passar.
- [2026-12-09] CI falhava com `No module named 'app'` (pytest sem a raiz no sys.path) → `pythonpath = .` em `pytest.ini`. CI #2 passou (testes + imagem GHCR). `pytest.exe` está bloqueado localmente; usar `python -m pytest`.
- [2026-12-09] Fase 2 feita: modelo (Person, Family, FamilyChild, Event, Place), migrações Alembic (`migrations/`, aplicadas no arranque por `Database.upgrade()`), CRUD de pessoas/eventos/famílias (só editor/admin escrevem; visualizador só lê), datas parciais/aproximadas (`app/dates.py`), pesquisa por nome, prevenção de ciclos de antepassados. 52 testes.
- ATENÇÃO: o `.env.example` NUNCA deve ter palavras-passe reais (o utilizador já tinha posto uma e foi reposto o valor de exemplo).
- Próximo: nada obrigatório pendente. Ideias futuras: hierarquia de locais, retrato principal por pessoa, zoom/impressão da árvore, verificação de consistência das fotos. GEDCOM: dispensado pelo utilizador.
- [2026-12-09] Fase 6 feita (deploy): `docs/DEPLOY.md` (guia UGOS: pasta+.env, projeto Docker, DuckDNS + Nginx Proxy Manager com HTTPS, reencaminhamento só de 80/443, lista de verificação, atualizações, problemas frequentes). Decisão do utilizador: reencaminhamento de portas já, domínio mais tarde → recomendado DuckDNS+NPM (NUNCA reencaminhar a 8081 nem o painel do NPM; HTTP simples exporia palavras-passe e o login exige HTTPS). Endurecimento: HSTS com `COOKIE_SECURE=true`; a app RECUSA arrancar com `ADMIN_PASSWORD` de exemplo (`mude-esta-palavra-passe-1`) ou fraca (só quando cria o 1.º admin); aviso no login se HTTP + COOKIE_SECURE=true; `FORWARDED_ALLOW_IPS` por defeito `127.0.0.1` (usar `*` só atrás do proxy com 8081 não exposta). CI agora arranca a imagem (healthz, login, base de dados criada) antes de a publicar — única verificação possível da imagem, pois este PC não tem Docker. 104 testes.
- Porta da aplicação na NAS: 8081 (`HOST_PORT`, pedido do utilizador; a 8080 deixou de ser usada). Porta alternativa do HTTP do NPM no guia: 8082.
- Permissões (14:40): na NAS deu `unable to open database file` (pasta `data` criada como root pelo Docker, app a correr como 1000). A pedido do utilizador o compose passa a usar `user: "${PUID:-0}:${PGID:-0}"` (root por defeito; mais simples numa NAS, menos isolamento) e `.env.example` tem `PUID=0 PGID=0`. A app tem `ensure_writable()` (erro claro). O `.env` local do utilizador foi posto a `PUID=0 PGID=0` e `COOKIE_SECURE=false` (teste em HTTP na rede local — voltar a `true` quando houver HTTPS!). `docker-compose.yaml` (cópia da UGOS) está no .gitignore e mantido igual ao `.yml`.
- [2026-12-09] Árvore completa (pedido do utilizador, 15:07): botão "Árvore"/"Tree" no menu de topo → `/tree` (todos os perfis). `build_forest()` em `app/tree.py`: carrega tudo em memória (queries constantes), escolhe como raízes as pessoas sem pais com mais descendentes, desenha descendentes à direita; cada pessoa é caixa no máximo uma vez; cônjuges de fora aparecem junto do cônjuge (⚭) e só têm caixa própria se tiverem filhos ainda não desenhados; linhagens separadas em blocos; limite `MAX_FOREST_NODES`=3000 com aviso. Clicar numa caixa abre a ficha (`/people/{id}`). 114 testes. Verificado no browser.
- [2026-12-09] Árvores VERTICAIS (pedido do utilizador, 15:19): `_draw()` em `app/tree.py` posiciona as folhas em colunas e as gerações em linhas (pai centrado sobre os filhos; ligações em cotovelo). Descendentes e árvore completa: mais antigos em cima; antepassados (`flip=True`): a pessoa fica em baixo e os antepassados sobem. Caixa 180×58 com nome, anos e cônjuge (⚭) em linhas separadas. Testes verificam as coordenadas (y cresce com a geração; irmãos na mesma linha; pais centrados; linhagens lado a lado). 117 testes.
- Repositório e pacote GHCR são PÚBLICOS (código visível; dados e `.env` nunca vão para o git).
- [2026-12-09] Fase 5 feita: cópias de segurança (`app/backup.py`, `app/routes/backup.py`, página `/admin/backup` só admin). Zip = instantâneo consistente do SQLite (API `sqlite3.backup`) + `media/` + `backup.json`; SEM `secret_key`. Automático diário (`BACKUP_HOUR`=3, fuso `TIMEZONE`, `BACKUP_KEEP`=7, `BACKUP_ENABLED`, `BACKUP_DIR` opcional; por defeito `data/backups`), agendador asyncio no lifespan com cópia de recuperação 60 s após o arranque se a última tiver > 26 h. Manual: criar/descarregar/eliminar na página. Restauro documentado no README (manual, container parado). 98 testes (inclui restaurar um zip e abrir a app com ele). Verificado no browser.
- Decisões do utilizador na fase 5: fazer backup automático E botão no site; GEDCOM não é preciso.
- `app/timeutil.py` tem `zone()` e `format_datetime()` (reexportado por `app.web`).
- [2026-12-09] Fase 4 feita: fotos (só JPEG/WebP; validadas com Pillow pelo conteúdo, não pela extensão; ficheiros em `data/media/<uuid>.<ext>` + miniaturas 480px em `data/media/thumbs/`; servidas só a utilizadores autenticados em `/media/{id}/file|thumb`; ligadas a várias pessoas; limite `MAX_UPLOAD_MB`=20 e 413 se Content-Length > limite+1MB), fontes (`/sources`, citadas por eventos com campo de detalhe; URL só http/https), registo de alterações (`app/audit.py`: listener `after_flush` regista create/update/delete de Person, Family, FamilyChild, Event, Media, Source com utilizador e hora em `change_log`; páginas `/changes` e `/people/{id}/history` só para editor/admin; sem valores anteriores, por decisão do utilizador), horas mostradas em `TIMEZONE` (Europe/Lisbon). Migração 0003. 86 testes. Verificado também no browser.
- Decisões do utilizador na fase 4: fotos só JPEG/WebP; histórico só "quem e quando".
- Deploy: o reverse proxy tem de permitir uploads (Nginx: `client_max_body_size 25m;`) — está no README.
- [2026-12-09] Fase 3 feita: vista da árvore em SVG gerado no servidor (`app/tree.py`, rota `/people/{id}/tree?mode=ancestors|descendants&gen=N`; raiz à esquerda, clicar numa pessoa recentra; limites de gerações 8/6 e 300 nós), pesquisa sem acentos (coluna `people.search_text` mantida por evento do modelo; migração 0002 com preenchimento), seletor de pessoas com pesquisa (JS em `app/static/js/app.js`, melhoria progressiva sobre `<select class="js-picker">`), troca PT/EN mantém a query string. 64 testes. Verificado também num browser com dados de demonstração.
- Escolhas de design da fase 3 (alteráveis): árvore horizontal sem biblioteca JS; pais = família biológica preferida (pai M antes de mãe F); descendentes mostram parceiros na caixa (⚭).
- Para ver a aplicação localmente com dados de exemplo: script em `files/demo_server.py` da sessão (não está no repo) — cria 9 pessoas e arranca na porta 8777.

## Modelo de dados (fase 2)
- `people` (nomes, apelido de nascimento, alcunha, sexo, notas), `families` (partner1/partner2 opcionais, tipo de união), `family_children` (família+pessoa, relação biológico/adotivo/acolhimento), `events` (de pessoa OU de família, CHECK de um só dono; data guardada como `date_qual`+`date1`+`date2` ISO parciais + `sort_key`), `places` (nome em texto livre, get-or-create). Auditoria: `created_at/updated_at/updated_by_id`.
- Datas aceites: `1920`, `05/1920`, `13/05/1920`, `c. 1920`, `antes de`/`depois de`, `entre X e Y` (também em inglês).
- Apagar pessoa: elimina eventos e ligações de filho; as famílias ficam com o parceiro a NULL.
- Migrações: gerar com `alembic revision --autogenerate -m "..."` (usa `DATA_DIR`/arvore.db, que tem de estar no `head`). O teste `test_schema.py` garante que migrações == modelos. Em SQLite, alterar tabelas usa batch mode (já ativo); migrações destrutivas devem ser revistas à mão.
- Ainda por fazer: hierarquia de locais, retrato principal por pessoa, zoom/impressão da árvore, verificação de consistência das fotos.

## Fases planeadas
1. Base (feito) 2. Modelo + CRUD pessoas/famílias/eventos (feito) 3. Visualização da árvore e pesquisa (feito) 4. Média, fontes, histórico de alterações (feito) 5. Backups (feito; GEDCOM dispensado) 6. Deploy NAS (feito, documentado; falta o utilizador instalar e testar na NAS).
