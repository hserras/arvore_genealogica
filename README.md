# Árvore Genealógica

Aplicação web (FastAPI + SQLite) para uma árvore genealógica familiar, com autenticação e perfis
**visualizador**, **editor** e **administrador**. Interface em português e inglês.

> Estado: todas as funcionalidades previstas estão feitas; a fase 6 (deploy na NAS) está documentada em [docs/DEPLOY.md](docs/DEPLOY.md) — ver também [CONTEXT.md](CONTEXT.md).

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

Guia passo a passo (UGOS, HTTPS, reencaminhamento de portas, domínio, atualizações e resolução de problemas):
**[docs/DEPLOY.md](docs/DEPLOY.md)**.

Resumo:

1. A cada push para `main`, o GitHub Actions corre os testes e publica a imagem pública `ghcr.io/hserras/arvore_genealogica:latest`.
2. Na NAS: `docker-compose.yml` + `.env` (a partir de `.env.example`) + pasta `data/`, e `docker compose up -d`.
3. **Não reencaminhe a porta da aplicação para a internet.** Use um proxy com HTTPS (Nginx Proxy Manager) à frente; o início de sessão exige HTTPS (`COOKIE_SECURE=true`).
4. O proxy tem de permitir uploads de fotos: `client_max_body_size 25m;` (um pouco acima de `MAX_UPLOAD_MB`).

Atualizar: `docker compose pull && docker compose up -d` (faça antes uma cópia de segurança).

## Segurança

- Palavras-passe com argon2; mínimo de 10 caracteres com letras e números/símbolos.
- Cookie de sessão assinado, `HttpOnly`, `SameSite=Lax` e `Secure`; proteção CSRF em todos os formulários; HSTS com HTTPS.
- A aplicação recusa arrancar com a palavra-passe de administrador de exemplo ou com uma fraca.
- Bloqueio da conta (15 min) após 5 falhas e limite de falhas por IP.
- Alterar/repor a palavra-passe invalida as sessões existentes.
- Cabeçalhos de segurança (CSP, X-Frame-Options, etc.).

## Importar e exportar dados

Página **Import/Export** (só administradores):

- **Exportar** todos os dados em **GEDCOM 5.5.1** (`.ged`, UTF-8): pessoas, famílias, eventos, fontes, estado vivo/falecido e tipo de ligação dos filhos (biológico/adotivo/acolhimento). As fotos não vão no ficheiro (usam-se as cópias de segurança).
- **Importar** de GEDCOM (`.ged`), Excel (`.xlsx`) ou CSV. Há um **modelo de Excel** para descarregar (uma linha por pessoa; pais e cônjuge por ID ou por nome). A importação reconhece também cabeçalhos parecidos em português e inglês («Nome completo», «Data de nascimento», «Pai», «Mãe»…) e avisa do que não percebeu.
- Fluxo seguro: **pré-visualização** (nada é gravado) → confirmar → é criada uma **cópia de segurança** automática → a importação corre numa só transação (se falhar, nada muda). Opção para **saltar pessoas que já existem** (mesmo nome e ano de nascimento), o que permite repetir uma importação sem duplicar.
- Tudo o que é importado fica no histórico de alterações com o nome de quem importou.
- Limites conhecidos: GEDCOM em ANSEL não é suportado (exporte como UTF-8); fotos/multimédia referenciados no GEDCOM são ignorados (com aviso); numa fonte só se guarda a primeira citação de cada evento (as restantes ficam nas notas); numa folha de Excel o último nome é tomado como apelido quando só há «Nome completo».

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
