# Árvore Genealógica

Aplicação web (FastAPI + SQLite) para uma árvore genealógica familiar, com autenticação e perfis
**visualizador**, **editor** e **administrador**. Interface em português e inglês.

> Estado: fase 5 (árvore completa com fotos, fontes, histórico e cópias de segurança). Falta afinar o deploy na NAS (fase 6) — ver [CONTEXT.md](CONTEXT.md).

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

## Backup e restauro

- **Automático:** todos os dias à hora `BACKUP_HOUR` (fuso `TIMEZONE`) é criado `data/backups/arvore-AAAAMMDD-HHMMSS.zip`, e só as últimas `BACKUP_KEEP` ficam guardadas. Se a NAS estiver desligada a essa hora, é criada uma cópia ao arrancar (um minuto depois) quando a última tiver mais de 26 horas.
- **Manual:** o administrador tem a página **Cópias de segurança** para criar, descarregar e eliminar cópias.
- Cada cópia contém um instantâneo consistente da base de dados (`arvore.db`), as fotos (`media/`) e `backup.json`. **Não inclui** a chave de sessão (`secret_key`), mas inclui os dados de todos os utilizadores: guarde as cópias em local seguro.
- As cópias ficam na própria NAS, por isso não protegem contra a falha do disco. Copie a pasta `data/backups` para outro disco ou serviço (por exemplo, com a aplicação de backup da UGOS), ou aponte `BACKUP_DIR` para outra pasta montada no container.
- Se preferir copiar a pasta `data/` inteira, copie-a de uma só vez (base de dados e fotos andam juntas) e, de preferência, com o container parado.

**Restaurar** (o container tem de estar parado):

1. `docker compose down`
2. Em `data/`, apague `arvore.db`, `arvore.db-wal`, `arvore.db-shm` e a pasta `media/`.
3. Extraia o `.zip` para `data/`: ficam `arvore.db` e `media/` (pode ignorar `backup.json`).
4. `docker compose up -d`. As migrações da base de dados são aplicadas no arranque, mesmo que a cópia seja de uma versão anterior.
