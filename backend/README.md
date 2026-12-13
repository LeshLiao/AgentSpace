# AgentSpace backend (temporary first version)

FastAPI + PostgreSQL 16. Stores what each MiniBot reports (hosts, agents, status changes).
Details: `../../miniBot/docs/index.html`, section "agent-status".

```bash
cp .env.example .env      # fill in both values: openssl rand -hex 24
docker compose up -d --build
curl -s localhost:8790/health
curl -s localhost:8790/api/v1/tree
```

API docs: <http://127.0.0.1:8790/docs>. The schema is `schema.sql`, applied at every start.

## Dashboard

`../frontend` is a single static page (`public/index.html`) served by the `agentspace` nginx container of this
compose file, which also forwards `/api/` to the backend. Open <http://127.0.0.1:8791>. Edit the page and reload;
no build step.

## Public addresses

Both are published by the Caddy that already serves this host (the `caddy` container of the `english-tutor`
project, the same way it serves `test.palettex.ca`). The site blocks are at the end of
`english-tutor/deploy/Caddyfile`.

| Address | For | Protection |
| --- | --- | --- |
| <https://agent-status.palettex.ca> | MiniBots on other servers. Only `POST /api/v1/report` is forwarded; every other path answers 404 | `AGENT_SPACE_TOKEN` (checked by the backend) |
| <https://agent-space.palettex.ca> | The dashboard, and the `GET` API it reads | sign-in page at `/login` (user name is filled in as `admin`), then a 30-day session cookie that nginx checks with `auth_request`; the login is in `.dashboard-login`, and is set by `DASHBOARD_USER` / `DASHBOARD_PASSWORD` in `.env` |

How it is wired:

1. Cloudflare (palettex.ca → DNS → Records): two `A` records, `agent-status` and `agent-space`, both to
   `35.79.82.165`, proxy status "DNS only" so Caddy can get its own certificates.
2. The `agentspace` nginx container joins Caddy's network (`english-tutor_default`) under its service name `agentspace`
   (see `docker-compose.yml`). Its nginx forwards `/api/` to the backend, so Caddy only needs to reach this one container.
3. Caddy forwards both names to `agentspace:80`.

On each other server, in `miniBot/.env`:

```ini
AGENT_SPACE_URL=https://agent-status.palettex.ca
AGENT_SPACE_TOKEN=<the same value as in this folder's .env>
```

To change the dashboard password: set `DASHBOARD_PASSWORD` in `.env` (and `.dashboard-login`), then
`docker compose up -d backend`. Everyone who is signed in has to sign in again.
After a change to the Caddyfile: `docker exec english-tutor-caddy-1 caddy reload --config /etc/caddy/Caddyfile`.
When you edit the Caddyfile, edit it in place: the container mounts that single file, and an editor that
replaces the file (instead of writing into it) leaves Caddy reading the old one until the container restarts.
