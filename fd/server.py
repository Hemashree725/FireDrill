"""The web app: take a drill, race the AI, see who is ready."""
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import drill as drills_module
from .agent import fingerprint, match_report, work_on
from .drill import Attempt, prove
from .store import Store
from .world import ROOT

TIME_LIMIT = 20 * 60
BOT_PAUSE = {"race": 8, "watch": 1.5}  # the rule bot needs no time to think, so a race would be unfair
LOCAL = {"127.0.0.1", "localhost", "testserver"}


class NewSession(BaseModel):
    drill: str
    player: str = Field(default="", max_length=40)
    mode: str = Field(pattern="^(solo|race|watch)$")
    report: int | None = None


class Line(BaseModel):
    line: str = Field(min_length=1, max_length=1000)


class Finish(BaseModel):
    outcome: str = Field(pattern="^(done|escalate|quit)$")
    reason: str = Field(default="", max_length=500)


class Report(BaseModel):
    title: str = Field(min_length=3, max_length=80)
    text: str = Field(min_length=20, max_length=20000)


class ExamRequest(BaseModel):
    repeats: int = Field(default=0, ge=0, le=10)


class Session:
    def __init__(self, drill, player, mode, alert):
        self.id, self.drill, self.player, self.mode, self.alert = uuid.uuid4().hex, drill, player, mode, alert
        self.human = self.ai = None
        self.ai_result, self.error = None, ""


def create_app(engineer, work=None, prove_on_start=True):
    work = Path(work or ROOT / "work")
    work.mkdir(exist_ok=True)
    drills, store, version = drills_module.load(), Store(work / "firedrill.db"), fingerprint(engineer)
    sessions, lock = {}, threading.Lock()
    exam = {"running": False, "done": 0, "total": 0, "last": "", "error": ""}
    app = FastAPI(title="FireDrill")
    app.state.sessions, app.state.store = sessions, store

    @app.middleware("http")
    async def only_this_page(request: Request, call_next):
        """Other websites open in the same browser must not be able to send commands here."""
        if request.url.hostname not in LOCAL:
            return JSONResponse({"detail": "open FireDrill on this computer"}, 403)
        if request.method == "POST" and request.headers.get("x-firedrill") != "1":
            return JSONResponse({"detail": "missing header"}, 403)
        return await call_next(request)

    def save(player, is_ai, attempt, result):
        store.add(player, is_ai, version if is_ai else "", attempt.drill, result, attempt.commands)

    def ai_turn(session):
        try:
            result = work_on(engineer, session.ai, BOT_PAUSE[session.mode] if engineer.deterministic else 0)
            if result["result"] != "error":
                save(engineer.name, 1, session.ai, result)
            session.ai_result = result
        except Exception as err:
            session.error = f"{err!r}"[:300]
        finally:
            session.ai.close()

    def prove_all():
        known = store.proofs(version)
        for item in drills.values():
            if item["id"] not in known:
                try:
                    problem = prove(item)
                except Exception as err:
                    problem = f"{err!r}"[:300]
                store.save_proof(item["id"], version, problem)

    def close_old(everything=False):
        for session in list(sessions.values()):
            for attempt in (session.human, session.ai):
                if attempt and not attempt.closed and (everything or attempt.seconds() > TIME_LIMIT):
                    attempt.close()

    def janitor():
        while True:
            time.sleep(30)
            close_old()

    threading.Thread(target=janitor, daemon=True).start()
    if prove_on_start:
        threading.Thread(target=prove_all, daemon=True).start()

    def find(session_id):
        if session_id not in sessions:
            raise HTTPException(404, "this drill is not open any more. Start it again")
        return sessions[session_id]

    def human_of(session_id):
        session = find(session_id)
        if not session.human:
            raise HTTPException(409, "you are only watching")
        return session

    def view(session):
        human, ai = session.human, session.ai
        over = human is None or human.closed
        finished = over and (ai is None or session.ai_result is not None or bool(session.error))
        data = {"id": session.id, "title": session.drill["title"], "alert": session.alert, "mode": session.mode,
                "player": session.player, "over": over, "finished": finished, "error": session.error,
                "hints": session.drill["hints"][:human.hints] if human else [], "hints_total": len(session.drill["hints"]),
                "seconds": human.seconds() if human and not human.closed else None,
                "result": human.result if human else None,
                "timed_out": bool(human and human.closed and not human.result)}
        if ai:
            # the AI's commands would give the answer away while the player is still working
            data["ai"] = {"name": engineer.name, "count": len(ai.commands), "result": session.ai_result if over else None,
                          "finished": session.ai_result is not None, "commands": ai.commands if over else []}
            if not over and session.ai_result:
                data["ai"]["seconds"] = session.ai_result["seconds"]
        if finished:
            data["debrief"] = {"cause": session.drill["cause"], "kind": session.drill["kind"],
                               "goal": session.drill["goal"], "solution": session.drill.get("solution", [])}
        return data

    @app.get("/")
    def page():
        return FileResponse(ROOT / "fd" / "static" / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/api/state")
    def state():
        proofs, best = store.proofs(version), store.best()
        return {"engineer": engineer.name, "bot_pause": BOT_PAUSE["race"] if engineer.deterministic else 0, "deterministic": engineer.deterministic, "exam": exam,
                "reports": store.reports(),
                "drills": [{"id": d["id"], "title": d["title"], "level": d["level"], "alert": d["alert"],
                            "proven": None if d["id"] not in proofs else proofs[d["id"]] == "",
                            "best": [b for b in best if b["drill"] == d["id"]][:3]} for d in drills.values()]}

    @app.post("/api/sessions", status_code=201)
    def start(new: NewSession):
        if new.drill not in drills:
            raise HTTPException(404, "unknown drill")
        if new.mode != "watch" and not new.player.strip():
            raise HTTPException(422, "type your name first")
        if exam["running"]:
            raise HTTPException(409, "the AI is taking its exam. Wait until it is finished")
        item, alert = drills[new.drill], ""
        if new.report:
            alert = next((r["alert"] for r in store.reports() if r["id"] == new.report and r["drill"] == new.drill), "")
        with lock:  # one drill at a time keeps the timing fair
            close_old(everything=True)
            sessions.clear()
            session = Session(item, new.player.strip(), new.mode, alert or item["alert"])
            if new.mode != "solo":
                session.ai = Attempt({**item, "alert": session.alert})
            if new.mode != "watch":
                session.human = Attempt(item)
            sessions[session.id] = session
        if session.ai:
            session.ai.started = time.time()
            threading.Thread(target=ai_turn, args=(session,), daemon=True).start()
        return view(session)

    @app.get("/api/sessions/{session_id}")
    def show(session_id: str):
        return view(find(session_id))

    @app.post("/api/sessions/{session_id}/command")
    def command(session_id: str, body: Line):
        session = human_of(session_id)
        return {"output": session.human.run(body.line)}

    @app.post("/api/sessions/{session_id}/hint")
    def hint(session_id: str):
        session = human_of(session_id)
        if not session.human.closed:
            session.human.hints = min(session.human.hints + 1, len(session.drill["hints"]))
        return view(session)

    @app.post("/api/sessions/{session_id}/finish")
    def finish(session_id: str, body: Finish):
        session = human_of(session_id)
        with session.human.lock:
            if session.human.closed:
                raise HTTPException(409, "this drill is already over")
            if session.ai:
                session.ai.hurry.set()  # nobody is racing any more
            if body.outcome == "quit":
                session.human.close()
            else:
                save(session.player, 0, session.human, session.human.finish(body.outcome, body.reason))
        return view(session)

    @app.post("/api/reports", status_code=201)
    def add_report(report: Report):
        try:
            drill_id, alert = match_report(engineer, report.text, drills)
        except Exception as err:
            raise HTTPException(502, f"the AI model did not answer: {err!r}"[:300])
        if not drill_id:
            raise HTTPException(422, "No drill has this kind of cause yet. Add one to drills.yaml")
        if store.proofs(version).get(drill_id):
            raise HTTPException(409, "the matching drill did not pass its own proof")
        new_id = store.add_report(drill_id, report.title.strip(), alert, report.text)
        return next(r for r in store.reports() if r["id"] == new_id)

    def take_exam(repeats):
        try:
            for _ in range(repeats):
                for item in drills.values():
                    attempt = Attempt(item)
                    try:
                        result = work_on(engineer, attempt)
                    finally:
                        attempt.close()
                    if result["result"] == "error":  # no network or no quota says nothing about the AI
                        raise RuntimeError(f"the AI model did not answer: {result['reason']}")
                    save(engineer.name, 1, attempt, result)
                    exam.update(done=exam["done"] + 1, last=f"{item['title']}: {result['result']}")
        except Exception as err:
            exam["error"] = str(err)[:300]
        finally:
            exam["running"] = False

    @app.post("/api/exam", status_code=202)
    def start_exam(body: ExamRequest):
        repeats = 1 if engineer.deterministic else body.repeats or 2
        with lock:
            if exam["running"]:
                raise HTTPException(409, "the exam is already running")
            if any(a and not a.closed for s in sessions.values() for a in (s.human, s.ai)):
                raise HTTPException(409, "finish your drill first")
            exam.update(running=True, done=0, total=repeats * len(drills), last="", error="")
        threading.Thread(target=take_exam, args=(repeats,), daemon=True).start()
        return exam

    @app.get("/api/ready")
    def ready():
        return {"cards": store.report_cards(engineer.name, version, engineer.deterministic), "version": version, "exam": exam}

    return app
