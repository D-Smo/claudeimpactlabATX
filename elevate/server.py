#!/usr/bin/env python3
"""QWELL elevation dash: what Clayton must know and do today, refreshed with the data.

    python3 mock-api/server.py          # the mock GREATER API on :8787, in another terminal
    python3 elevate/server.py           # this dash on http://127.0.0.1:8791

Claude is optional: without credentials the dash shows the rule-based cards.
Set ANTHROPIC_API_KEY (or run `ant auth login`) to turn on the briefing, Ask Claude and drafts.
"""
import argparse
import hashlib
import json
import mimetypes
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import claude as C  # noqa: E402
import signals as S  # noqa: E402

ROOT = HERE.parent
STATE = {
    "clock": None, "today": None, "tiles": None, "signals": [], "people": {}, "handoffs": [],
    "briefing": None, "hash": None, "refreshing": False, "error": None, "refreshed_at": None,
    "last_cards": {}, "status": {}, "hidden": {}, "handled_messages": set(), "outbox": [],
}
LOCK = threading.Lock()


def card_id(card):
    return hashlib.sha1("|".join(sorted(card["signal_ids"])).encode()).hexdigest()[:10]


def refresh(force=False):
    with LOCK:
        if STATE["refreshing"]:
            return
        STATE["refreshing"] = True
        STATE["error"] = None
    try:
        raw = S.collect()
        sigs, people, tiles, handoffs = S.build(raw, STATE["handled_messages"])
        h = C.signals_hash(sigs)
        STATE.update(clock=raw["clock"], today=raw["today"].isoformat(), tiles=tiles, signals=sigs,
                     people=people, handoffs=handoffs)
        if h == STATE["hash"] and not force and STATE["briefing"]:
            return
        prev_ids = {s for c in (STATE["briefing"] or {}).get("cards", []) for s in c["signal_ids"]}
        changes = {"new": sorted(s["signal_id"] for s in sigs if s["signal_id"] not in prev_ids),
                   "resolved": sorted(prev_ids - {s["signal_id"] for s in sigs})}
        brief = None
        if C.available() and STATE["briefing"] is None:
            # Show the rule cards right away while Claude writes the briefing.
            quick = C.rules_brief(sigs)
            quick["mode"] = "rules"
            for c in quick["cards"]:
                c["id"], c["change"] = card_id(c), "First look"
            quick["resolved"] = []
            STATE["briefing"] = quick
        if C.available():
            try:
                brief = C.brief(sigs, people, STATE["today"], changes)
                brief["mode"] = "claude"
            except Exception as e:
                STATE["error"] = "Claude's briefing didn't come through this time, so these are the built-in cards. Press Refresh to try again. (" + str(e).splitlines()[0][:160] + ")"
                traceback.print_exc()
        if brief is None:
            brief = C.rules_brief(sigs)
            brief["mode"] = "rules"
        # New / Escalated / Unchanged against the last refresh.
        last = STATE["last_cards"]
        for c in brief["cards"]:
            c["id"] = card_id(c)
            before = last.get(c["id"])
            if before is None:
                c["change"] = "New" if last else "First look"
            elif C.SEVERITY.index(c["severity"]) > C.SEVERITY.index(before):
                c["change"] = "Escalated"
            else:
                c["change"] = "Unchanged"
        STATE["last_cards"] = {c["id"]: c["severity"] for c in brief["cards"]}
        brief["resolved"] = changes["resolved"]
        STATE.update(briefing=brief, hash=h, refreshed_at=time.strftime("%H:%M:%S"))
    except Exception as e:
        STATE["error"] = f"Couldn't read the mock API at {S.MOCK_API}: {e}. Start it with: python3 mock-api/server.py"
        traceback.print_exc()
    finally:
        STATE["refreshing"] = False


def watch_clock():
    """Refresh by itself whenever the scenario clock moves (a jump, an advance or a reset)."""
    last = None
    while True:
        try:
            now = S.get("/clock")["now"]
            if now != last:
                last = now
                threading.Thread(target=refresh, daemon=True).start()
        except Exception:
            pass
        time.sleep(5)


def public_state():
    b = STATE["briefing"]
    cards = []
    if b:
        for c in b["cards"]:
            hid = STATE["hidden"].get(c["id"])
            cards.append(dict(c, hidden=hid))
    refs = {r for s in STATE["signals"] for r in s["person_refs"]}
    people = {r: {"name": f"{p['first_name']} {p['last_name'][:1]}.", "contact": p["preferred_contact"]}
              for r, p in STATE["people"].items() if r in refs}
    return {
        "clock": STATE["clock"], "today": STATE["today"], "tiles": STATE["tiles"], "handoffs": STATE["handoffs"],
        "briefing": dict(b, cards=cards) if b else None, "refreshing": STATE["refreshing"], "error": STATE["error"],
        "refreshed_at": STATE["refreshed_at"], "people": people, "claude": C.available(), "models": C.MODELS,
        "ledger": C.LEDGER, "outbox": STATE["outbox"][-10:],
        "signals": {s["signal_id"]: {k: s[k] for k in ("detector", "default_severity", "floor", "source", "as_of", "values", "owner_role")} for s in STATE["signals"]},
    }


def find_card(cid):
    for c in (STATE["briefing"] or {}).get("cards", []):
        if c["id"] == cid:
            return c, [s for s in STATE["signals"] if s["signal_id"] in c["signal_ids"]]
    raise KeyError("That card is gone. Refresh and try again.")


def make_draft(body):
    card, sigs = find_card(body["card_id"])
    ref, purpose = body["person_ref"], body["purpose"]
    person = STATE["people"].get(ref)
    if not person:
        return {"state": "blocked", "reason": f"No contact record for {ref}."}
    prefs = S.lookup_preferences(person["email"])
    p = prefs["purposes"].get(purpose, {})
    allowed = [k for k, v in prefs["purposes"].items() if v["status"] == "opted_in"]
    if prefs["do_not_contact"]:
        return {"state": "blocked", "reason": f"{ref} is on the do-not-contact list.", "allowed": []}
    if p.get("status") in ("paused", "opted_out"):
        return {"state": "blocked", "reason": f"{person['first_name']} asked QWELL on {p['since']} to stop sending {S.PURPOSE_WORDS.get(purpose, purpose)} for now.",
                "allowed": [a for a in allowed + ["direct_reply"] if a != purpose]}
    their_words = " ".join(filter(None, [s.get("message_text_redacted") or s.get("their_words_redacted") for s in sigs])) or None
    if not their_words:
        su = next((s for s in S.get("/org/signups") if s["signup_id"] == ref), None)
        if su:
            names = [x["first_name"] for x in STATE["people"].values()]
            their_words = S.redact(" ".join(filter(None, [su.get("skills_free_text"), su.get("availability_free_text"), su.get("interests_free_text")])), names)
    tasks = None
    if purpose == "volunteer_asks" or "availability" in (their_words or "") or "minutes" in (their_words or ""):
        tasks = [{k: o[k] for k in ("opp_id", "title", "minutes_needed", "remote_ok", "skills")} for o in S.get("/org/opportunities?status=open")][:12]
    if C.available():
        d = C.draft(card, sigs, ref, purpose, {"their_words": their_words, "tasks": tasks, "ask_claude_said": body.get("context")})
        d["by"] = "claude"
    else:
        d = {"subject": "A quick note from QWELL", "body": "Hi {first_name},\n\n" + card["fix"] + "\n\nThe QWELL team",
             "reason": "Template text: connect Claude for a written draft.", "cost": None, "by": "template"}
    d["body"] = d["body"].replace("{first_name}", person["first_name"])
    d["subject"] = d["subject"].replace("{first_name}", person["first_name"])
    msg_id = next((s.get("message_id") for s in sigs if s.get("message_id")), None)
    d.update(state="draft", to=person["email"], person_ref=ref, purpose=purpose, channel="email",
             optout=C.OPT_OUT[purpose], in_reply_to=msg_id, card_id=card["id"])
    return d


def approve(body):
    msg = {"to": body["to"], "channel": "email", "purpose": body["purpose"], "subject": body["subject"],
           "body": body["body"].rstrip() + "\n\n" + body["optout"]}
    if body.get("in_reply_to") or body["purpose"] == "direct_reply":
        msg["related_id"] = body.get("in_reply_to") or body.get("person_ref")
    code, res = S.post("/outbox", msg)
    if code in (200, 201):
        if body.get("in_reply_to"):
            STATE["handled_messages"].add(body["in_reply_to"])
        STATE["outbox"].append({"to_ref": body.get("person_ref"), "purpose": body["purpose"], "subject": body["subject"],
                                "status": res.get("status", "recorded_not_sent"), "warnings": res.get("warnings", [])})
        threading.Thread(target=refresh, kwargs={"force": False}, daemon=True).start()
    return code, res


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send(self, code, obj=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else json.dumps(obj, default=list).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/state":
            return self.send(200, public_state())
        if path == "/":
            path = "/static/index.html"
        base = {"/static/": HERE / "static", "/design-system/": ROOT / "design-system"}
        for prefix, folder in base.items():
            if path.startswith(prefix):
                f = (folder / path[len(prefix):]).resolve()
                if folder.resolve() in f.parents and f.is_file():
                    return self.send(200, raw=f.read_bytes(), ctype=mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        self.send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        try:
            if self.path == "/api/refresh":
                threading.Thread(target=refresh, kwargs={"force": bool(body.get("force"))}, daemon=True).start()
                return self.send(202, {"ok": True})
            if self.path == "/api/clock":
                if body.get("reset"):
                    S.post("/clock/reset", {})
                    STATE.update(last_cards={}, hidden={}, handled_messages=set(), outbox=[], hash=None)
                else:
                    code, res = S.post("/clock/advance", {"to": body["to"]})
                    if code >= 400:
                        return self.send(code, res)
                return self.send(200, S.get("/clock"))
            if self.path == "/api/ask":
                if not C.available():
                    return self.send(409, {"error": "Claude isn't connected. Set ANTHROPIC_API_KEY and restart the dash."})
                card, sigs = find_card(body["card_id"])
                return self.send(200, C.ask(card, sigs, body["question"], body.get("history", []), STATE["people"]))
            if self.path == "/api/draft":
                return self.send(200, make_draft(body))
            if self.path == "/api/approve":
                code, res = approve(body)
                return self.send(code, res)
            if self.path == "/api/card":
                STATE["hidden"][body["card_id"]] = body["action"]  # "done" or "snoozed"
                return self.send(200, {"ok": True})
        except KeyError as e:
            return self.send(404, {"error": str(e).strip("'\"")})
        except Exception as e:
            traceback.print_exc()
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})
        self.send(404, {"error": "not found"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    threading.Thread(target=watch_clock, daemon=True).start()
    print(f"QWELL elevation dash on http://{args.host}:{args.port}  (Claude: {'on' if C.available() else 'off, rule cards only'})")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
