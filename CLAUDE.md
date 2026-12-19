# AgentSpace

A dashboard that shows what runs on each server. Every server runs a MiniBot (`../miniBot`, a separate git
repository) that reports to the backend here. See `README.md` and `backend/README.md`.

## Rules

- **Always update the version when AgentSpace changes.** Every change to the backend or the dashboard
  (`backend/`, `frontend/`) raises `VERSION` in `backend/app/main.py`, in the same change:
  - a fix or small adjustment: the last number (0.2.0 → 0.2.1)
  - a new ability: the middle number (0.2.0 → 0.3.0)

  This is the only place the version is written. The dashboard reads it from `GET /api/v1/version` and shows
  it in small text at the bottom of the page, so it only changes there after the backend is rebuilt.
  Changes to documents alone do not need a new version.
- **Always update MiniBot's version when MiniBot changes.** A task here often changes `../miniBot` too. Every
  change to its code raises `VERSION` in `../miniBot/src/core.py`. Read `../miniBot/CLAUDE.md` first: it has
  the full rule, and it is not loaded by itself when the session starts in this folder.
- When a change needs both sides, update and deploy the backend before MiniBot: an older backend rejects a
  report it does not understand, and then the whole report of that server is lost.

## Deploy on this server

```bash
cd backend && docker compose up -d --build backend   # after a change in backend/
sudo systemctl restart mini-bot                      # after a change in ../miniBot
```

`frontend/public/index.html` is mounted into nginx: a change is live after a reload of the page, no build.
