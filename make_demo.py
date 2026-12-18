"""Record real runs and write docs/demo.html, a page that replays them without a server.

python make_demo.py                  records the rule bot
python make_demo.py --engineer llm   records the model from .env
"""
import argparse
import json
import tempfile
import time

from fastapi.testclient import TestClient

from fd import drill, server
from fd.agent import get_engineer
from fd.world import ROOT
from main import load_env

REPLAY = """<script>
// Replays recorded answers of the real server. Nothing is calculated here.
(() => {
const REC = __DATA__;
const RUNS = {};
window.fetch = async (url, options) => {
  const path = url.replace("/api", ""), body = options && JSON.parse(options.body);
  const reply = (data, ok = true) => ({ ok, json: async () => JSON.parse(JSON.stringify(data)) });
  if (path === "/state") return reply(REC.state);
  if (path === "/ready") return reply(REC.ready);
  if (path === "/sessions") { const id = String(Date.now()); RUNS[id] = { drill:body.drill, start:Date.now() }; return reply(session(id)); }
  if (path.startsWith("/sessions/") && !body) return reply(session(path.split("/")[2]));
  return reply({ detail:"This page only replays recorded runs. Start FireDrill on your computer to do this." }, false);
};
function session(id) {
  const run = RUNS[id], end = REC.runs[run.drill], n = Math.floor((Date.now() - run.start) / 1300);
  if (n > end.ai.commands.length) return { ...end, id };
  const { debrief, ...rest } = end;
  return { ...rest, id, finished:false, ai:{ ...end.ai, finished:false, result:null, commands:end.ai.commands.slice(0, n) } };
}
})();
</script>
<style>#demo-note { background:#16243a; color:#fff; padding:10px 28px } #demo-note a { color:#fff } #who, #point details { display:none }</style>
"""
NOTE = """<p id="demo-note" style="margin:0">Recorded demo. These are real runs of __NAME__. To play against it yourself, get <a href="https://github.com/Hemashree725/FireDrill">FireDrill on GitHub</a>.</p>
"""
AFTER = """<script>document.querySelector("[value=watch]").checked = true; $("go-note").textContent = "Watch how the engineer works on it";</script>
"""


def record(engineer):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        server.BOT_PAUSE["watch"] = 0
        app = server.create_app(engineer, work, prove_on_start=False)
        client, runs = TestClient(app, headers={"X-FireDrill": "1"}), {}
        for item in drill.load().values():
            run = client.post("/api/sessions", json={"drill": item["id"], "mode": "watch"}).json()
            while not run["finished"]:
                time.sleep(0.3)
                run = client.get(f"/api/sessions/{run['id']}").json()
            if run["error"] or run["ai"]["result"]["result"] == "error":
                raise SystemExit(f"{item['id']} did not finish: {run['error'] or run['ai']['result']['reason']}")
            runs[item["id"]] = run
            print(f"{run['ai']['result']['result']:8} {item['id']} {item['title']}", flush=True)
        state, ready = client.get("/api/state").json(), client.get("/api/ready").json()
        for row in state["drills"]:
            row.update(proven=True, best=[])  # python main.py prove checks this
        app.state.store.db.close()
        return {"state": state, "ready": ready, "runs": runs}


if __name__ == "__main__":
    load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engineer", choices=["rules", "llm"], default="rules")
    engineer = get_engineer(parser.parse_args().engineer)
    data = json.dumps(record(engineer), ensure_ascii=False).replace("<", "\\u003c")
    name = "the rule bot, a baseline with fixed rules and no AI model" if engineer.deterministic else engineer.name
    page = (ROOT / "fd" / "static" / "index.html").read_text(encoding="utf-8")
    page = page.replace("<header>", NOTE.replace("__NAME__", name) + "<header>", 1)
    page = page.replace("<script>", REPLAY.replace("__DATA__", data) + "<script>", 1)
    page = page.replace("</html>", AFTER + "</html>", 1)
    (ROOT / "docs" / "demo.html").write_text(page, encoding="utf-8", newline="\n")
    print("Wrote docs/demo.html")
