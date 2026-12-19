"""FastAPI app: serves the dashboard, receives numeric features over a WebSocket,
pushes state once a second, and exposes history/settings over REST.

Bound to 127.0.0.1 only, with Host and Origin checks so other sites in the
browser can't talk to it (DNS-rebinding / cross-site WebSocket protection).
"""

from __future__ import annotations

import asyncio
import contextlib
import csv
import datetime
import io
import json
import logging
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .devices.desk import DeskActivity
from .hub import Hub
from .storage import SAMPLE_COLS, Storage

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
MAX_FRAMES_PER_MSG = 400


def create_app(db_path: str | Path = ROOT / "data" / "tracker.db", port: int = 8765,
               tick_s: float = 1.0, clock=time.time) -> FastAPI:
    storage = Storage(db_path)
    storage.close_open_sessions()
    hub = Hub(storage, DeskActivity(), clock=clock)
    clients: set[WebSocket] = set()
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    async def broadcast(msg: dict) -> None:
        dead = []
        text = json.dumps(msg)
        for ws in list(clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            clients.discard(ws)

    async def ticker() -> None:
        while True:
            t0 = time.perf_counter()
            try:
                state = hub.tick()
                await broadcast(state)
                while hub.events:
                    await broadcast(hub.events.popleft())
            except Exception:  # keep ticking whatever happens
                log.exception("tick failed")
            await asyncio.sleep(max(0.05, tick_s - (time.perf_counter() - t0)))

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        if storage.get_settings().get("desk_enabled"):
            hub.desk.start()
        task = asyncio.create_task(ticker())
        try:
            yield
        finally:
            task.cancel()
            hub.end_session()
            hub.desk.stop()
            storage.close()

    app = FastAPI(title="Cognitive Emotions Tracker", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next):
        """Block cross-site writes (CSRF): a browser always sends Origin on POST/DELETE,
        so any state-changing request from another site's page is refused."""
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin is not None and origin not in allowed_origins:
                return JSONResponse({"error": "cross-origin request refused"}, status_code=403)
        return await call_next(request)

    # Content-Security-Policy: the page may only talk to this server. Even if some
    # library tried to phone home, the browser would refuse the connection.
    csp = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
           f"connect-src 'self' ws://127.0.0.1:{port} ws://localhost:{port}; "
           "img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; "
           "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = csp
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.state.hub = hub
    app.state.storage = storage
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.post("/mediapipe-telemetry-sink")
    async def telemetry_sink():
        """MediaPipe's usage logger is redirected here (see scripts/fetch_assets.sh); discarded."""
        return Response(status_code=204)

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    # ---------------------------------------------------------------- live
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        origin = ws.headers.get("origin")
        if origin is not None and origin not in allowed_origins:
            await ws.close(code=1008)
            return
        await ws.accept()
        clients.add(ws)
        try:
            if hub.latest:
                await ws.send_text(json.dumps(hub.latest))
            while True:
                text = await ws.receive_text()
                try:
                    handle(json.loads(text))
                except (ValueError, TypeError, AttributeError, IndexError) as e:
                    log.warning("ignored bad websocket message: %s", e)  # keep the connection
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            clients.discard(ws)
            if not clients:
                hub.set_lie_active(False)  # page closed while on the lie tab

    def handle(msg: dict) -> None:
        kind = msg.get("type")
        if kind == "face":
            hub.add_face(list(msg.get("frames", []))[:MAX_FRAMES_PER_MSG])
        elif kind == "audio":
            hub.add_audio(list(msg.get("frames", []))[:MAX_FRAMES_PER_MSG])
        elif kind == "lie":
            action = msg.get("action")
            if action == "start":
                hub.set_lie_active(True)
            elif action == "stop":
                hub.set_lie_active(False)
            elif action == "reset":
                hub.reset_lie()

    @app.get("/api/debug/recent")
    async def debug_recent(seconds: float = 60.0):
        """The last few seconds of per-frame numbers held in memory (never stored),
        for checking detectors and thresholds against a real camera and mic."""
        now = hub.clock()
        seconds = max(1.0, min(seconds, 300.0))
        face = hub.face.window(now - seconds, now)
        aud = hub.audio.window(now - seconds, now)
        pick = lambda ring, data, cols: {c: [None if x != x else round(float(x), 4) for x in ring.col(data, c)]
                                         for c in cols}
        return {"face": pick(hub.face, face, ["t", "f", "bl", "br", "jo", "yaw", "pit", "gh", "gv", "mo"]),
                "audio": pick(hub.audio, aud, ["t", "db", "f0", "cl"])}

    @app.get("/api/status")
    async def status():
        return {"latest": hub.latest, "desk": hub.desk.status(), "settings": storage.get_settings(),
                "db_bytes": storage.db_size_bytes(), "session_id": hub.s.session_id}

    # ------------------------------------------------------------ settings
    @app.get("/api/settings")
    async def get_settings():
        return storage.get_settings()

    @app.post("/api/settings")
    async def set_settings(request: Request):
        values = await request.json()
        if not isinstance(values, dict):
            raise HTTPException(400, "expected an object")
        out = storage.set_settings(values)
        if "desk_enabled" in values:
            if values["desk_enabled"]:
                hub.desk.start()
            else:
                hub.desk.stop()
        return out

    @app.get("/api/desk")
    async def desk_status():
        return hub.desk.status()

    # --------------------------------------------------------- calibration
    @app.post("/api/calibration/calm/start")
    async def calm_start():
        return hub.start_calm_calibration()

    @app.post("/api/calibration/calm/cancel")
    async def calm_cancel():
        hub.cancel_calibration()
        return {"ok": True}

    @app.post("/api/reaction")
    async def reaction(request: Request):
        body = await request.json()
        try:
            return hub.add_reaction_test(list(body.get("rts", [])), int(body.get("false_starts", 0)))
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e))

    @app.get("/api/reaction")
    async def reaction_list():
        return storage.reaction_tests()

    @app.post("/api/baseline/reset")
    async def baseline_reset():
        hub.baseline.reset()
        storage.clear_baselines()
        return {"ok": True}

    # ------------------------------------------------------------- history
    @app.get("/api/sessions")
    async def sessions():
        return storage.sessions()

    @app.get("/api/sessions/{sid}")
    async def session_samples(sid: int):
        rows = storage.samples(sid)
        return {"id": sid, "summary": storage.session_summary(sid), "samples": rows}

    @app.delete("/api/sessions/{sid}")
    async def delete_session(sid: int):
        if hub.s.session_id == sid:
            hub.end_session()
        storage.delete_session(sid)
        return {"ok": True}

    @app.get("/api/sessions/{sid}/export.csv")
    async def export_csv(sid: int):
        rows = storage.samples(sid)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["t_iso", "t"] + SAMPLE_COLS)
        for r in rows:
            w.writerow([time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(r["t"])), r["t"]] + [r.get(c) for c in SAMPLE_COLS])
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=session-{sid}.csv"})

    @app.get("/api/days")
    async def days():
        return storage.days()

    @app.get("/api/days/{day}")
    async def day_samples(day: str):
        try:
            start = datetime.datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(400, "day must be YYYY-MM-DD")
        # Local midnight to local midnight (23 or 25 h on daylight-saving days).
        t0 = time.mktime(start.timetuple())
        t1 = time.mktime((start + datetime.timedelta(days=1)).timetuple())
        return {"day": day, "samples": storage.samples_between(t0, t1)}

    @app.delete("/api/data")
    async def delete_all():
        hub.end_session()
        storage.delete_all()
        hub.baseline.reset()
        return {"ok": True}

    @app.exception_handler(Exception)
    async def on_error(_request, exc):  # pragma: no cover
        log.exception("request failed")
        return JSONResponse({"error": str(exc)}, status_code=500)

    return app
