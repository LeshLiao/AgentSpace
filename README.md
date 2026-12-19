# AgentSpace

A dashboard that shows what is running on each of your servers.

Every server runs a MiniBot (a separate project, `../miniBot`). Each MiniBot reports the Docker containers,
background programs and Claude Code sessions of its server to the AgentSpace backend, and the dashboard shows them grouped as:

- **Device**: one server.
- **Department**: programs that belong together, such as the containers of one project.
- **Program**: one Docker container or background program, shown as Running, Stopped or Error; or one Claude Code
  session, shown with its model as Running (busy), Idle (waiting for the user) or Error.

When a device stops reporting it is marked offline, and its programs are shown as Unknown.

## Folders

| Folder | Contents |
| --- | --- |
| `backend/` | FastAPI + PostgreSQL 16. Receives the MiniBot reports and serves the API. Also holds `docker-compose.yml`, which starts everything. |
| `frontend/` | The dashboard: one static page (`public/index.html`) served by nginx. No build step. |

## Run

```bash
cd backend
cp .env.example .env      # fill in the empty values: openssl rand -hex 24
docker compose up -d --build
```

Then open the dashboard at <http://127.0.0.1:8791>. The API is at <http://127.0.0.1:8790> (docs at `/docs`).

The compose file joins an external Docker network named `english-tutor_default` (the Caddy that publishes the
site), so that network must exist on the host.

See [`backend/README.md`](backend/README.md) for the public addresses, the dashboard sign-in and how to connect
a MiniBot.
