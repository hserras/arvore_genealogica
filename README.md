# Árvore Genealógica

Aplicação web (FastAPI + SQLite) para uma árvore genealógica familiar, com autenticação e perfis
**visualizador**, **editor** e **administrador**. Interface em português e inglês.

> Estado: fase 4 (pessoas, famílias, eventos, árvore gráfica, fotos, fontes e histórico de alterações). Backups e GEDCOM vêm na fase 5 — ver [CONTEXT.md](CONTEXT.md).

## Desenvolvimento local

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
$env:COOKIE_SECURE="false"; $env:ADMIN_USERNAME="admin"; $env:ADMIN_PASSWORD="admin-pass-123"
.venv\Scripts\uvicorn app.main:create_app --factory --reload
.venv\Scripts\pytest
```

Os dados (SQLite e chave de sessão) ficam em `./data` (ou em `DATA_DIR`), fora do git.

## Deploy na NAS (Docker)

1. A cada push para `main`, o GitHub Actions corre os testes e publica a imagem `ghcr.io/hserras/arvore_genealogica:latest`.
   Se o pacote ficar privado, ou o torna público (GitHub → Packages → Package settings), ou faz `docker login ghcr.io` na NAS com um token com permissão `read:packages`.
2. Na NAS, numa pasta (ex.: `/volume1/docker/arvore`), copie `docker-compose.yml` e `.env.example` (renomeado para `.env`) e ajuste o `.env`.
   Crie a pasta `data` e dê-lhe como dono o `PUID:PGID` configurado.
3. `docker compose pull && docker compose up -d`
4. Reverse proxy com HTTPS (Nginx Proxy Manager, Traefik, etc.) a apontar para `http://<ip-nas>:8080`. Mantenha `COOKIE_SECURE=true`.
   **Upload de fotos:** o Nginx limita os pedidos a 1 MB por defeito. No Nginx Proxy Manager, na aba *Advanced* do proxy host, acrescente `client_max_body_size 25m;` (um pouco acima de `MAX_UPLOAD_MB`), senão os uploads falham com erro 413.
5. Entre com `ADMIN_USERNAME`/`ADMIN_PASSWORD`, mude a palavra-passe e crie os restantes utilizadores em **Utilizadores**.

Actualizar: `docker compose pull && docker compose up -d`.

## Segurança

- Palavras-passe com argon2; mínimo de 10 caracteres com letras e números/símbolos.
- Cookie de sessão assinado, `HttpOnly`, `SameSite=Lax` e `Secure`; proteção CSRF em todos os formulários.
- Bloqueio da conta (15 min) após 5 falhas e limite de falhas por IP.
- Alterar/repor a palavra-passe invalida as sessões existentes.
- Cabeçalhos de segurança (CSP, X-Frame-Options, etc.).

## Backup

Copie a pasta `data/` inteira: contém `arvore.db` (pessoas, famílias, eventos, fontes, histórico e utilizadores) e `media/` (fotos e miniaturas). A base de dados e as fotos têm de ser copiadas em conjunto.
