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
- ATENÇÃO: o `.env.example` local tem uma palavra-passe real não commitada (alteração do utilizador). NÃO fazer commit dessa alteração; o `.env.example` no git deve ter só valores de exemplo.
- Próximo: fase 2 – modelo de dados (Pessoa, Família, Evento, Local, Fonte, Média) + CRUD (editor) + migrações (Alembic) antes de haver dados reais.

## Fases planeadas
1. Base (feito) 2. Modelo + CRUD pessoas/famílias/eventos 3. Visualização da árvore e pesquisa 4. Média, fontes, histórico de alterações 5. Backups / import-export GEDCOM 6. Afinar deploy NAS.
