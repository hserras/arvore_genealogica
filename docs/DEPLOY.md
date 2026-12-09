# Guia de instalação na NAS (Ugreen UGOS + Docker)

Este guia leva a aplicação do GitHub até ao acesso seguro pela internet. Está escrito para uma
**Ugreen DXP2800** com a app **Docker** da UGOS (que suporta *Projetos* Docker Compose), mas os passos servem
para qualquer máquina com Docker.

> **Importante – não reencaminhe a porta da aplicação diretamente para a internet.**
> A aplicação fala HTTP simples: tudo o que passasse (incluindo as palavras-passe) iria em claro, e o início de
> sessão nem funciona sem HTTPS (os cookies são `Secure`). O que se reencaminha no router é o **proxy com HTTPS**
> (portas 80/443 → Nginx Proxy Manager), e é o proxy que fala com a aplicação. Isto também funciona **sem
> domínio próprio**, com um nome gratuito (DuckDNS); quando tiver um domínio, só muda o nome no proxy.

## Visão geral

```
Internet ──443──► Router ──► NAS: Nginx Proxy Manager (HTTPS) ──► NAS: aplicação (:8081, só rede local)
```

Fases: **1.** instalar e testar na rede local → **2.** HTTPS + nome → **3.** abrir o router → **4.** verificar.

---

## 1. Instalar e testar na rede local

### 1.1 Pasta e ficheiros

1. Na NAS, crie uma pasta para o projeto na partilha `docker`, por exemplo `docker/arvore` (no Windows:
   `W:\arvore`). Dentro dela crie a pasta `data`.
2. Copie para `arvore/` os ficheiros [docker-compose.yml](../docker-compose.yml) e
   [.env.example](../.env.example) (renomeie este último para `.env`).
3. Edite o `.env` (a UGOS pode não ler o `.env` automaticamente; se não ler, defina as mesmas variáveis no ecrã do projeto):
   - `ADMIN_USERNAME` / `ADMIN_PASSWORD`: o primeiro administrador. **A aplicação recusa arrancar** com a
     palavra-passe de exemplo ou com uma fraca (mínimo 10 caracteres, com letras e números ou símbolos).
   - `COOKIE_SECURE=false` **só para este teste na rede local** (será `true` no passo 2.4).
   - `PUID` / `PGID`: utilizador dono da pasta `data`. Em SSH, `id <utilizador>` mostra os valores. Se tiver
     problemas de permissões, `PUID=0` e `PGID=0` (root) resolvem, com menos isolamento.
4. A pasta `data` tem de ser gravável por esse `PUID:PGID`. Se a pasta `data` não existir quando o projeto
   arranca, **o Docker cria-a como `root`** e a aplicação (utilizador 1000 por defeito) não consegue escrever
   nela. Resolva de uma destas formas:
   - em SSH: `sudo chown -R 1000:1000 data` (ajuste os números ao `PUID:PGID`); ou
   - no `.env`: `PUID=0` e `PGID=0` (a aplicação corre como root dentro do contentor; é o mais simples numa
     NAS, com menos isolamento); ou
   - se a UGOS **não ler o `.env`**, o `PUID`/`PGID` do `.env` não conta e o compose usa 1000:1000: defina as
     variáveis no ecrã do projeto ou altere no `docker-compose.yml` a linha `user:` para `user: "0:0"`.

### 1.2 Criar o projeto

Na app **Docker** da UGOS: **Projeto → Criar**, escolha a pasta `arvore` e o ficheiro `docker-compose.yml`
e inicie. Em alternativa, por SSH, na pasta `arvore`:

```bash
docker compose pull
docker compose up -d
docker compose logs -f
```

A imagem (`ghcr.io/hserras/arvore_genealogica:latest`) é pública: não precisa de credenciais.

### 1.3 Testar

- `http://IP-DA-NAS:8081/healthz` deve responder `{"status":"ok"}`.
- `http://IP-DA-NAS:8081` mostra o login. Entre com o administrador do `.env`.
- Mude a palavra-passe em **A minha conta** e crie os utilizadores em **Utilizadores**.
- Depois de entrar, **apague `ADMIN_USERNAME` e `ADMIN_PASSWORD` do `.env`**.

Se a porta 8081 estiver ocupada, mude `HOST_PORT` no `.env`.

---

## 2. HTTPS e um nome para a NAS

### 2.1 Reserve um IP fixo para a NAS

No router, reserve (DHCP) um IP fixo para a NAS. Os reencaminhamentos dependem disto.

### 2.2 Verifique se tem IP público

No router veja o **IP da ligação WAN** e compare-o com o que sites como *whatismyip* mostram. Se forem diferentes
(ou o WAN começar por `100.64`–`100.127`, `10.` ou `192.168.`), o operador usa **CGNAT** e o reencaminhamento de
portas **não vai funcionar**. Peça ao operador um IP público ou use uma alternativa sem portas abertas
(Tailscale/WireGuard, Cloudflare Tunnel).

### 2.3 Nome gratuito (DuckDNS)

1. Em <https://www.duckdns.org> entre e crie um subdomínio (por exemplo `familiaserras.duckdns.org`). Guarde o *token*.
2. Mantenha o IP atualizado: o próprio router pode ter DDNS, ou corra este contentor na NAS
   (projeto separado):

```yaml
services:
  duckdns:
    image: lscr.io/linuxserver/duckdns:latest
    restart: unless-stopped
    environment:
      SUBDOMAINS: familiaserras
      TOKEN: o-seu-token
      TZ: Europe/Lisbon
```

### 2.4 Nginx Proxy Manager (NPM)

Crie outro projeto Docker (pasta `npm`):

```yaml
services:
  npm:
    image: jc21/nginx-proxy-manager:latest
    restart: unless-stopped
    ports:
      - "80:80"      # se a UGOS já usar a 80, use "8082:80"
      - "443:443"    # se a UGOS já usar a 443, use "8443:443"
      - "81:81"      # painel de administração: NUNCA o reencaminhe no router
    volumes:
      - ./data:/data
      - ./letsencrypt:/etc/letsencrypt
```

1. Abra `http://IP-DA-NAS:81`. O login inicial é `admin@example.com` / `changeme`: **mude-o logo**.
2. **Proxy Hosts → Add**:
   - *Domain Names*: `familiaserras.duckdns.org`
   - *Forward Hostname / IP*: o IP da NAS · *Forward Port*: `8081` · *Scheme*: `http`
   - Separador **SSL**: *Request a new SSL Certificate* → ative *Force SSL* e *HTTP/2*. Se a porta 80 não
     estiver acessível, use o *DNS Challenge* com o fornecedor DuckDNS e o seu token.
   - Separador **Advanced** (uploads de fotos; o Nginx só aceita 1 MB por defeito):
     ```
     client_max_body_size 25m;
     ```
3. No `.env` da aplicação, ponha:
   ```
   COOKIE_SECURE=true
   FORWARDED_ALLOW_IPS=*
   ```
   `FORWARDED_ALLOW_IPS=*` é seguro **desde que a porta 8081 não seja reencaminhada no router** (só o proxy a
   alcança). Serve para a aplicação ver o IP real dos visitantes (bloqueio de tentativas falhadas).
4. Reinicie o projeto da aplicação (na UGOS: parar e iniciar; por SSH: `docker compose up -d`).

---

## 3. Abrir o router

Reencaminhe **apenas** para o IP da NAS:

| Porta externa | Destino (NAS) | Para quê |
|---|---|---|
| TCP 443 | 443 (ou 8443 se mudou no NPM) | Acesso HTTPS |
| TCP 80 | 80 (ou 8082) | Só se usar o desafio HTTP do Let's Encrypt (pode fechar depois; a renovação também precisa dela com esse método) |

**Não reencaminhe** 8081 (aplicação), 81 (painel do NPM) nem o painel da UGOS.

Se a NAS tiver firewall ativa, permita estas portas.

---

## 4. Verificar (lista de controlo)

Teste de **fora da rede** (telemóvel com dados móveis):

- [ ] `https://familiaserras.duckdns.org` abre sem avisos de certificado e mostra o login.
- [ ] `http://…` redireciona para `https://…`.
- [ ] O login funciona; o cadeado do browser está fechado.
- [ ] Carregar uma foto funciona (se der erro 413, falta o `client_max_body_size`).
- [ ] Uma conta de *visualizador* não vê botões de edição nem as páginas Alterações/Utilizadores/Cópias.
- [ ] Em **Cópias de segurança**, criar uma cópia e descarregá-la funciona.
- [ ] `http://IP-DA-NAS:8081` **não** abre a partir da internet (teste com dados móveis).
- [ ] Depois de 5 palavras-passe erradas a conta fica bloqueada 15 minutos.

---

## Mais tarde: domínio próprio

Não muda nada na aplicação. No registo do domínio crie um registo `A` (ou `CNAME` para o nome DuckDNS) e, no
NPM, edite o *Proxy Host* para acrescentar o novo nome e pedir um novo certificado. Os utilizadores passam a
usar o novo endereço (as sessões no endereço antigo deixam de valer).

## Atualizar a aplicação

1. **Faça uma cópia de segurança** (página *Cópias de segurança*).
2. Na UGOS, no projeto: *Atualizar/recriar com a imagem mais recente*; ou por SSH:
   ```bash
   docker compose pull
   docker compose up -d
   ```
3. As migrações da base de dados correm sozinhas no arranque. Confirme em `docker compose logs`.

Para voltar atrás, use uma imagem concreta em vez de `latest`, por exemplo
`ghcr.io/hserras/arvore_genealogica:<sha-do-commit>` (as versões estão em GitHub → Packages), e restaure a cópia
de segurança se a base de dados já tiver sido migrada.

## Problemas frequentes

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| O login "não faz nada" / aviso de que a ligação não usa HTTPS | `COOKIE_SECURE=true` com acesso por `http://` | Aceda por HTTPS; para testes na LAN, `COOKIE_SECURE=false` |
| O contentor reinicia e o log fala de `ADMIN_PASSWORD` | Palavra-passe de exemplo ou fraca | Defina uma palavra-passe própria no `.env` |
| `unable to open database file`, `PermissionError` ou "A pasta de dados … não é gravável" | A pasta `data` não é gravável pelo `PUID:PGID` (ou foi criada como root pelo Docker) | Ver o ponto 4 da secção 1.1: `chown -R PUID:PGID data` ou `PUID=0 PGID=0` |
| Erro 413 ao carregar fotos | O proxy limita o tamanho dos pedidos | `client_max_body_size 25m;` no *Advanced* do NPM |
| Toda a gente é bloqueada ao mesmo tempo após falhas | A aplicação vê o IP do proxy e não o do visitante | `FORWARDED_ALLOW_IPS=*` (ou o IP do proxy) no `.env` |
| O certificado não é emitido | Porta 80 inacessível / CGNAT | Use o *DNS Challenge*; confirme o ponto 2.2 |
| Horas erradas | Fuso horário | `TIMEZONE=Europe/Lisbon` no `.env` |

## Segurança – resumo

- Só o HTTPS do proxy fica exposto; o painel do NPM e a aplicação ficam na rede local.
- Palavras-passe fortes para todas as contas; apague `ADMIN_*` do `.env` depois do primeiro arranque.
- Mantenha a aplicação, o NPM e a UGOS atualizados.
- Copie `data/backups` para outro disco ou serviço: as cópias ficam na própria NAS.
- O repositório é público: o código é visível, mas os dados (base de dados, fotos, `.env`) nunca vão para o git.
