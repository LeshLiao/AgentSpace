"""AgentSpace backend (first, temporary version): stores what each MiniBot reports.

    POST /api/v1/report                 MiniBot -> one snapshot of a host and all its agents
    GET  /api/v1/hosts                  every host (office)
    GET  /api/v1/tree                   hosts -> departments -> agents, ready for a front end
    GET  /api/v1/agents/{id}/events     status history of one agent
    GET  /health

Dashboard sign-in (nginx asks /auth/check before it serves the page or a GET API):
    GET/POST /login                     sign-in page; sets the session cookie
    GET  /logout
    GET  /auth/check                    204 with a valid session cookie, else 401
"""
from __future__ import annotations

import hashlib
import hmac
import html
import os
import time
from urllib.parse import parse_qs
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

API_TOKEN = os.environ["AGENT_SPACE_TOKEN"]
DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "admin")
DASHBOARD_PASSWORD = os.environ["DASHBOARD_PASSWORD"]
# Changing the password also changes the key, so every old session ends.
SESSION_KEY = (os.environ["SESSION_SECRET"] + DASHBOARD_PASSWORD).encode()
SESSION_COOKIE = "agentspace_session"
SESSION_SECONDS = 30 * 24 * 3600
MAX_FAILURES, FAILURE_WINDOW = 10, 600   # wrong passwords allowed per address, per 10 minutes
SCHEMA = Path(__file__).resolve().parent.parent / "schema.sql"

pool = ConnectionPool(os.environ["DATABASE_URL"], kwargs={"row_factory": dict_row}, open=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open()
    pool.wait(timeout=60)
    with pool.connection() as conn:
        conn.execute(SCHEMA.read_text())
    yield
    pool.close()


VERSION = "0.5.8"   # version of AgentSpace as a whole (backend and dashboard); the dashboard shows it
app = FastAPI(title="AgentSpace backend", version=VERSION, lifespan=lifespan)


def require_token(authorization: str = Header(default="")) -> None:
    if not hmac.compare_digest(authorization.encode(), f"Bearer {API_TOKEN}".encode()):
        raise HTTPException(status_code=401, detail="invalid or missing token")


def _sign(expires: str) -> str:
    return hmac.new(SESSION_KEY, expires.encode(), hashlib.sha256).hexdigest()


def _session_valid(cookie: str) -> bool:
    expires, _, signature = cookie.partition(".")
    return (expires.isdigit() and int(expires) > time.time()
            and hmac.compare_digest(signature.encode(), _sign(expires).encode()))


_LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AgentSpace sign in</title>
<style>
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #10141c; color: #e6e9ef;
         font: 16px system-ui, sans-serif; }}
  form {{ width: min(320px, 86vw); display: grid; gap: 12px; padding: 28px; background: #1a2130; border-radius: 12px; }}
  h1 {{ margin: 0 0 4px; font-size: 20px; }}
  label {{ display: grid; gap: 4px; font-size: 13px; color: #9aa4b5; }}
  input {{ padding: 10px; border: 1px solid #34405a; border-radius: 8px; background: #10141c; color: inherit; font: inherit; }}
  button {{ padding: 10px; border: 0; border-radius: 8px; background: #4c8dff; color: #fff; font: inherit; cursor: pointer; }}
  .error {{ margin: 0; color: #ff8080; font-size: 14px; }}
</style></head><body>
<form method="post" action="/login">
  <h1>AgentSpace</h1>
  {error}
  <label>User name <input name="username" value="{user}" autocomplete="username" required></label>
  <label>Password <input name="password" type="password" autocomplete="current-password" required autofocus></label>
  <button>Sign in</button>
</form></body></html>"""

_failures: dict[str, list[float]] = {}   # client address -> times of its recent wrong passwords


def _login_page(error: str = "", status: int = 200) -> HTMLResponse:
    error_html = f'<p class="error">{html.escape(error)}</p>' if error else ""
    return HTMLResponse(_LOGIN_PAGE.format(error=error_html, user=html.escape(DASHBOARD_USER, quote=True)),
                        status_code=status, headers={"Cache-Control": "no-store"})


@app.get("/login")
def login_page() -> HTMLResponse:
    return _login_page()


@app.post("/login")
async def login(request: Request) -> Response:
    # Caddy sets X-Forwarded-For itself, so the first address is the real client.
    client = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or "local"
    now = time.time()
    recent = [t for t in _failures.get(client, []) if t > now - FAILURE_WINDOW]
    if len(recent) >= MAX_FAILURES:
        return _login_page("Too many wrong passwords. Try again in 10 minutes.", 429)
    form = parse_qs((await request.body())[:4096].decode("utf-8", "replace"), keep_blank_values=True)
    user, password = form.get("username", [""])[0], form.get("password", [""])[0]
    user_ok = hmac.compare_digest(user.encode(), DASHBOARD_USER.encode())
    password_ok = hmac.compare_digest(password.encode(), DASHBOARD_PASSWORD.encode())
    if not (user_ok and password_ok):
        if len(_failures) > 10000:
            _failures.clear()
        _failures[client] = recent + [now]
        return _login_page("Wrong user name or password.", 401)
    _failures.pop(client, None)
    expires = str(int(now) + SESSION_SECONDS)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(SESSION_COOKIE, f"{expires}.{_sign(expires)}", max_age=SESSION_SECONDS,
                        httponly=True, secure=True, samesite="lax")
    return response


@app.get("/logout")
def logout() -> Response:
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response


def require_session(request: Request) -> None:
    """For the API calls that change something: nginx already checks the session, this checks it again."""
    if not _session_valid(request.cookies.get(SESSION_COOKIE, "")):
        raise HTTPException(status_code=401, detail="not signed in")


@app.get("/auth/check")
def auth_check(request: Request) -> Response:
    if not _session_valid(request.cookies.get(SESSION_COOKIE, "")):
        raise HTTPException(status_code=401, detail="not signed in")
    return Response(status_code=204)


class AgentIn(BaseModel):
    # docker | process | claude today. A kind this version does not know is stored as well (the dashboard
    # lists it under "Programs"), so a newer MiniBot never loses its whole report here.
    kind: str = Field(pattern="^[a-z][a-z0-9_-]{0,30}$")
    key: str = Field(default="", max_length=200)   # identity; empty = the name is the identity
    name: str = Field(min_length=1, max_length=200)  # display name; with a key it may change
    department: str = Field(default="", max_length=200)
    status: str = Field(pattern="^(working|idle|error)$")
    state: str = Field(default="", max_length=500)
    detail: dict[str, Any] = {}


class ReportIn(BaseModel):
    device_id: str = Field(min_length=8, max_length=100)   # identity of the MiniBot installation
    host: str = Field(min_length=1, max_length=200)        # display name, may change
    info: dict[str, Any] = {}
    cpu_percent: float | None = None
    mem_percent: float | None = None
    load1: float | None = None
    report_interval: int = Field(default=30, ge=1, le=86400)
    agents: list[AgentIn] = Field(max_length=2000)


REPORT_INTERVALS = (5, 10, 15, 20, 60)   # seconds; the choices of the dashboard
HISTORY = "1 hour"                       # how long host_metrics rows are kept


class IntervalIn(BaseModel):
    seconds: int


@app.get("/health")
def health() -> dict:
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/api/v1/version")
def version() -> dict:
    return {"version": VERSION}


@app.post("/api/v1/report", dependencies=[Depends(require_token)])
def report(body: ReportIn) -> dict:
    """Store one snapshot. Agents the host no longer reports are deleted."""
    changed = 0
    with pool.connection() as conn:  # one transaction
        # A host stored before device ids existed is adopted by the first report that uses its name.
        conn.execute("""UPDATE hosts SET device_id = %s WHERE name = %s AND device_id IS NULL
                        AND NOT EXISTS (SELECT 1 FROM hosts WHERE device_id = %s)""",
                     (body.device_id, body.host, body.device_id))
        host = conn.execute(
            """INSERT INTO hosts (device_id, name, info, cpu_percent, mem_percent, load1, report_interval)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (device_id) DO UPDATE SET name = EXCLUDED.name, info = EXCLUDED.info,
                   cpu_percent = EXCLUDED.cpu_percent, mem_percent = EXCLUDED.mem_percent, load1 = EXCLUDED.load1,
                   report_interval = EXCLUDED.report_interval, last_seen_at = now()
               RETURNING id, desired_interval""",
            (body.device_id, body.host, Jsonb(body.info), body.cpu_percent, body.mem_percent, body.load1,
             body.report_interval),
        ).fetchone()
        host_id = host["id"]

        # History for the trend chart: one row in, the rows older than an hour out (found through the index on at).
        conn.execute("""INSERT INTO host_metrics (host_id, cpu_percent, mem_percent, load1) VALUES (%s, %s, %s, %s)
                        ON CONFLICT DO NOTHING""", (host_id, body.cpu_percent, body.mem_percent, body.load1))
        conn.execute(f"DELETE FROM host_metrics WHERE at < now() - interval '{HISTORY}'")

        known = {(r["kind"], r["agent_key"]): r for r in conn.execute(
            "SELECT id, kind, agent_key, status FROM agents WHERE host_id = %s FOR UPDATE", (host_id,))}

        seen = set()
        for a in body.agents:
            identity = (a.kind, a.key or a.name)
            if identity in seen:    # sent twice in one report: the first one counts
                continue
            seen.add(identity)
            old = known.pop(identity, None)
            if old is None:
                agent_id = conn.execute(
                    """INSERT INTO agents (host_id, kind, agent_key, name, department, status, state, detail)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                    (host_id, a.kind, identity[1], a.name, a.department, a.status, a.state, Jsonb(a.detail)),
                ).fetchone()["id"]
            else:
                agent_id = old["id"]
                conn.execute(
                    """UPDATE agents SET name = %s, department = %s, status = %s, state = %s, detail = %s, last_seen_at = now(),
                           status_changed_at = CASE WHEN status = %s THEN status_changed_at ELSE now() END
                       WHERE id = %s""",
                    (a.name, a.department, a.status, a.state, Jsonb(a.detail), a.status, agent_id),
                )
            if old is None or old["status"] != a.status:
                changed += 1
                conn.execute("INSERT INTO agent_events (agent_id, old_status, new_status) VALUES (%s, %s, %s)",
                             (agent_id, old and old["status"], a.status))

        for old in known.values():  # was reported before, not any more: it no longer exists, forget it
            changed += 1
            conn.execute("DELETE FROM agents WHERE id = %s", (old["id"],))   # its events go with it
    # report_interval: what the dashboard asks of this device (None = keep your own); MiniBot follows it.
    return {"ok": True, "agents": len(body.agents), "changed": changed, "report_interval": host["desired_interval"]}


# A host is online while its last report is younger than 3 report intervals.
_HOSTS_SQL = """SELECT id, device_id, name, info, cpu_percent, mem_percent, load1, report_interval, desired_interval,
                       first_seen_at, last_seen_at,
                       last_seen_at > now() - report_interval * interval '3 seconds' AS online
                FROM hosts ORDER BY name, id"""


@app.get("/api/v1/hosts")
def hosts() -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(_HOSTS_SQL).fetchall()


@app.put("/api/v1/hosts/{host_id}/interval", dependencies=[Depends(require_session)])
def set_interval(host_id: int, body: IntervalIn) -> dict:
    """Choose how often one device reports. Its MiniBot learns it from the answer to its next report."""
    if body.seconds not in REPORT_INTERVALS:
        raise HTTPException(status_code=422, detail=f"seconds must be one of {list(REPORT_INTERVALS)}")
    with pool.connection() as conn:
        updated = conn.execute("UPDATE hosts SET desired_interval = %s WHERE id = %s", (body.seconds, host_id)).rowcount
    if not updated:
        raise HTTPException(status_code=404, detail="no such device")
    return {"ok": True, "seconds": body.seconds}


@app.get("/api/v1/metrics")
def metrics() -> dict:
    """CPU and memory of the last hour, one point per minute (at most 60 per device), oldest first:
    {host id: [[unix seconds of the start of the minute, cpu percent, memory percent], ...]}.
    A point is the average of the reports of that minute, so it does not depend on the report interval."""
    with pool.connection() as conn:
        rows = conn.execute("""SELECT host_id, extract(epoch FROM date_trunc('minute', at))::bigint AS t,
                                      avg(cpu_percent) AS cpu_percent, avg(mem_percent) AS mem_percent
                               FROM host_metrics WHERE at >= date_trunc('minute', now()) - interval '59 minutes'
                               GROUP BY host_id, date_trunc('minute', at) ORDER BY host_id, t""").fetchall()
    result: dict[str, list] = {}
    for row in rows:
        result.setdefault(str(row["host_id"]), []).append([row["t"]] + [
            None if value is None else round(value, 1) for value in (row["cpu_percent"], row["mem_percent"])])
    return result


@app.get("/api/v1/tree")
def tree() -> list[dict]:
    """hosts (offices) -> departments -> agents (employees)."""
    with pool.connection() as conn:
        host_rows = conn.execute(_HOSTS_SQL).fetchall()
        agent_rows = conn.execute(
            """SELECT id, host_id, kind, name, department, status, state, detail, last_seen_at, status_changed_at
               FROM agents ORDER BY department, name""").fetchall()
    result = []
    for host in host_rows:
        departments: dict[str, list[dict]] = {}
        for agent in agent_rows:
            if agent["host_id"] == host["id"]:
                departments.setdefault(agent["department"], []).append(agent)
        result.append({**host, "departments": [{"name": n, "agents": a} for n, a in departments.items()]})
    return result


@app.get("/api/v1/agents/{agent_id}/events")
def agent_events(agent_id: int, limit: int = 50) -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(
            "SELECT old_status, new_status, at FROM agent_events WHERE agent_id = %s ORDER BY at DESC LIMIT %s",
            (agent_id, min(max(limit, 1), 500))).fetchall()
