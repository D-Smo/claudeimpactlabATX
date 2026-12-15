"""QWELL Ops Desk: a local demo app for Track 1 (Modern Organization Operations).

Standard library only (Python 3.9+). Serves one page on http://127.0.0.1:8790 and
talks to the mock GREATER API on http://127.0.0.1:8787. Every number on screen comes
from the pack's data files or the mock API. Nothing is ever sent: approved messages
go to the mock API's POST /outbox, which records them and delivers nothing.

No model is called. Parsing, matching and drafting are rules and templates, so a run
costs 0 tokens and $0.00. The UI shows that per run.
"""
import csv
import io
import json
import os
import re
import statistics
import urllib.error
import urllib.request
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "app", "static")
MOCK = os.environ.get("MOCK_API", "http://127.0.0.1:8787")
VJ = os.path.join(ROOT, "data", "org-ops", "volunteer-journey")
ACTBLUE = os.path.join(ROOT, "data", "fundraising", "track2", "platform-exports", "actblue_charities_export.csv")

OPT_OUT_LINE = ("You're getting this because you gave to QWELL. If you'd rather not hear from us "
                "this way, reply STOP or \"opt out\" and we'll update your preferences.")

LOCK = Lock()
STATE = {"gifts": [], "seq": 0}


# --------------------------------------------------------------------------- mock API

def mock(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(MOCK + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"null")
        except ValueError:
            return e.code, {"error": str(e)}


# --------------------------------------------------------------------------- gifts

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DATE_RE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),\s*(\d{4})", re.I)
AMOUNT_RE = re.compile(r"\$\s?([\d,]+(?:\.\d{1,2})?)")
REF_RE = re.compile(r"\breference(?:\s+code)?\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9-]{2,})", re.I)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
PHONE_RE = re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b")


def redact(text):
    """Hide contact details before anything is shown on screen."""
    text = EMAIL_RE.sub("[email hidden]", text)
    return PHONE_RE.sub("[phone hidden]", text)


def parse_date(text):
    m = DATE_RE.search(text)
    if not m:
        return ""
    mon = MONTHS[m.group(1)[:3].lower()]
    return date(int(m.group(3)), mon, int(m.group(2))).isoformat()


def parse_notice(text, source="pasted", source_id=""):
    """Pull date, donor label, amount, stated purpose and reference out of a notice.

    Handles the one-line style ("Dec 10, 2026. Juniper Circle gave $250 for volunteer
    training. Gift reference DEMO-017.") and the platform style (Donor: / Amount: / ...).
    Anything not found is left blank for the volunteer to fill in.
    """
    t = text.strip()
    row = {"date": parse_date(t), "donor_label": "", "amount": "", "recurring": "",
           "stated_purpose": "", "source_ref": "", "source": source, "source_id": source_id,
           "original_text": redact(t), "missing": []}
    m = re.search(r"^\s*Donor:\s*(.+)$", t, re.M)
    if m:
        row["donor_label"] = m.group(1).strip()
    else:
        m = re.search(r"(?:\d{4}\.\s*|^)([A-Z][^.$]*?)\s+(?:gave|donated|contributed|sent)\s+\$", t)
        if m:
            row["donor_label"] = m.group(1).strip()
    m = AMOUNT_RE.search(t)
    if m:
        row["amount"] = "%.2f" % float(m.group(1).replace(",", ""))
    if re.search(r"\bmonthly\b", t, re.I):
        row["recurring"] = "monthly"
    m = re.search(r"\$[\d,.]+(?:\s*\([^)]*\))?\s+(?:for|to support|towards|toward)\s+([^.]+)\.", t, re.I)
    if m:
        row["stated_purpose"] = m.group(1).strip()
    m = REF_RE.search(t)
    if m:
        row["source_ref"] = m.group(1).rstrip(".")
    for k in ("date", "donor_label", "amount", "source_ref"):
        if not row[k]:
            row["missing"].append(k)
    if not row["stated_purpose"]:
        row["stated_purpose"] = "Not stated"
    return row


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def find_duplicate(row, rows):
    for other in rows:
        if other["id"] == row.get("id") or other["status"] in ("duplicate", "dismissed"):
            continue
        if row["source_ref"] and norm(row["source_ref"]) == norm(other["source_ref"]):
            return other, "same source reference %s" % other["source_ref"]
        if (row["date"] and row["date"] == other["date"] and norm(row["donor_label"]) == norm(other["donor_label"])
                and row["amount"] and float(row["amount"]) == float(other["amount"] or 0)):
            return other, "same date, donor and amount"
    return None, ""


def money(a):
    a = float(a)
    return ("$%d" % a) if a == int(a) else ("$%.2f" % a)


def thank_you(row, prefs=None):
    donor = row["donor_label"] or "friend"
    # Use a first name only when the platform gave us a person's name; otherwise the full label.
    first = donor.split()[0] if row.get("is_person") and donor.split() else donor
    gift = "%s monthly gift" % money(row["amount"]) if row.get("recurring") == "monthly" else "gift of %s" % money(row["amount"])
    purpose = row["stated_purpose"]
    lines = ["Hi %s," % first, ""]
    if purpose and purpose.lower() not in ("not stated", "general support"):
        lines.append("Thank you for your %s to QWELL for %s. We'll put it right where you asked." % (gift, purpose))
    else:
        lines.append("Thank you for your %s to QWELL. It goes straight into the work of helping "
                     "LGBTQIA+ Austinites find where they're welcome." % gift)
    if row.get("recurring") == "monthly":
        lines.append("Giving every month means we can plan ahead, and that matters a lot to a small team.")
    lines += ["", "With thanks,", "The QWELL Community Foundation team", "", OPT_OUT_LINE]
    return "\n".join(lines)


def new_gift(row):
    with LOCK:
        STATE["seq"] += 1
        row["id"] = "G%03d" % STATE["seq"]
        dup, why = find_duplicate(row, STATE["gifts"])
        if dup:
            row["status"] = "duplicate"
            row["duplicate_of"] = dup["id"]
            row["duplicate_reason"] = why
        else:
            row["status"] = "needs_review"
        row["thank_you"] = ""
        STATE["gifts"].append(row)
        return row


def gift_summary():
    approved = [g for g in STATE["gifts"] if g["status"] == "approved"]
    return {
        "gifts": STATE["gifts"],
        "approved_count": len(approved),
        "approved_total": round(sum(float(g["amount"]) for g in approved), 2),
        "thank_you_drafts": sum(1 for g in approved if g["thank_you"]),
        "duplicates_flagged": sum(1 for g in STATE["gifts"] if g["status"] == "duplicate"),
    }


def export_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["gift_id", "gift_date", "donor_label", "amount", "recurring", "stated_purpose",
                "source_ref", "source", "approved_at", "thank_you_draft"])
    for g in STATE["gifts"]:
        if g["status"] == "approved":
            w.writerow([g["id"], g["date"], g["donor_label"], "%.2f" % float(g["amount"]), g["recurring"],
                        g["stated_purpose"], g["source_ref"], g["source"], g.get("approved_at", ""), g["thank_you"]])
    return out.getvalue()


def actblue_rows_for(ref):
    with open(ACTBLUE, newline="") as f:
        return [r for r in csv.DictReader(f) if r["reference_code"].lower() == ref.lower()]


def import_test_inbox():
    """Step 2: read platform gift notices from GET /test-inbox and cross-check the export."""
    st, inbox = mock("GET", "/test-inbox")
    if st != 200:
        return {"error": "mock API /test-inbox answered %s" % st}
    added = []
    for m in inbox["messages"]:
        if m.get("channel") != "platform":
            continue
        if any(g.get("source_id") == m["message_id"] for g in STATE["gifts"]):
            continue
        row = parse_notice(m["body"], source="GREATER test inbox", source_id=m["message_id"])
        row["is_person"] = True
        row["donor_email_for_checks"] = EMAIL_RE.search(m["body"]).group(0) if EMAIL_RE.search(m["body"]) else ""
        added.append(new_gift(row))
        # Cross-check against the platform's export. The first matching line confirms the
        # notice; any further line with the same reference is a repeat and is held for review.
        lines = actblue_rows_for(row["source_ref"]) if row["source_ref"] else []
        if lines:
            r0 = lines[0]
            row["export_match"] = "ActBlue export receipt %s, $%s, %s" % (r0["receipt_id"], r0["amount"], r0["designation"])
            if row["stated_purpose"] == "Not stated" and r0["designation"]:
                row["stated_purpose"] = r0["designation"]
        for r in lines[1:]:
            ex = {"date": r["date"][:10], "donor_label": "%s %s" % (r["donor_first_name"], r["donor_last_name"]),
                  "amount": "%.2f" % float(r["amount"]), "recurring": r["recurring"] if r["recurring"] != "one-time" else "",
                  "stated_purpose": r["designation"] or "Not stated", "source_ref": r["reference_code"],
                  "source": "ActBlue export line", "source_id": r["receipt_id"],
                  "original_text": "ActBlue for Charities export line: receipt %s, %s, $%s %s, %s, ref %s, payout %s" % (
                      r["receipt_id"], r["date"], r["amount"], r["recurring"], r["designation"],
                      r["reference_code"], r["payout_date"] or "(blank)"),
                  "missing": [], "is_person": True, "donor_email_for_checks": r["donor_email"]}
            added.append(new_gift(ex))
    # Preference check per donor (for the thank-you vs appeal decision).
    for g in added:
        g["prefs"] = donor_prefs(g.pop("donor_email_for_checks", ""))
    return {"added": [a["id"] for a in added], **gift_summary()}


def donor_prefs(email):
    if not email:
        return None
    st, p = mock("GET", "/contact-preferences?email=" + urllib.request.quote(email))
    if st != 200 or not p.get("entities"):
        return None
    e = p["entities"][0]
    return {"entity_id": e["entity_id"], "do_not_contact": e["do_not_contact"],
            "by_purpose": {x["purpose"]: {"status": x["status"], "since": x["updated_at"], "note": x.get("note")}
                           for x in e["preferences"]}}


def approve_gift(gid, fields):
    with LOCK:
        g = next((x for x in STATE["gifts"] if x["id"] == gid), None)
        if not g:
            return 404, {"error": "unknown gift"}
        for k in ("date", "donor_label", "amount", "stated_purpose", "source_ref", "recurring"):
            if k in fields:
                g[k] = str(fields[k]).strip()
        try:
            float(g["amount"])
        except ValueError:
            return 400, {"error": "Amount must be a number before approving."}
        if g["status"] == "duplicate" and not fields.get("override_duplicate"):
            return 409, {"error": "Flagged as a duplicate of %s. A person must confirm it's a separate gift." % g["duplicate_of"]}
        if g["status"] != "duplicate":
            dup, why = find_duplicate(g, STATE["gifts"])
            if dup:
                g["status"], g["duplicate_of"], g["duplicate_reason"] = "duplicate", dup["id"], why
                return 409, {"error": "This now matches %s (%s)." % (dup["id"], why)}
        g["status"] = "approved"
        g["approved_at"] = datetime.now().isoformat(timespec="seconds")
        g["thank_you"] = thank_you(g)
        return 200, gift_summary()


def update_gift(gid, fields):
    with LOCK:
        g = next((x for x in STATE["gifts"] if x["id"] == gid), None)
        if not g:
            return 404, {"error": "unknown gift"}
        if "thank_you" in fields:
            g["thank_you"] = fields["thank_you"]
        if fields.get("dismiss"):
            g["status"] = "dismissed"
        return 200, gift_summary()


def paused():
    """Kill switch: create a file named PAUSED in the repo root to stop every approval."""
    return os.path.exists(os.path.join(ROOT, "PAUSED"))


# --------------------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, status, obj, ctype="application/json", extra=None):
        body = obj if isinstance(obj, (bytes, str)) else json.dumps(obj, default=str)
        body = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if p.startswith("/static/") and re.match(r"^/static/[\w.-]+$", p):
            fp = os.path.join(STATIC, p[len("/static/"):])
            if os.path.exists(fp):
                with open(fp, "rb") as f:
                    return self.send(200, f.read(), "application/javascript; charset=utf-8")
            return self.send(200, b"", "application/javascript")
        if p == "/api/gifts":
            return self.send(200, gift_summary())
        if p == "/api/gifts/export.csv":
            return self.send(200, export_csv(), "text/csv; charset=utf-8",
                             {"Content-Disposition": "attachment; filename=qwell_gifts_approved.csv"})
        if p == "/api/clock":
            return self.send(*mock("GET", "/clock"))
        h = GET_ROUTES.get(p)
        if h:
            return self.send(*h(self.path))
        self.send(404, {"error": "not found"})

    def do_POST(self):
        p = self.path.split("?")[0]
        b = self.body()
        if paused() and (p.endswith("/approve")):
            return self.send(423, {"error": "The desk is paused (a file named PAUSED is in the repo root). "
                                            "Drafts stay as drafts; nothing is recorded until it's removed."})
        if p == "/api/gifts/parse":
            row = parse_notice(b.get("text", ""))
            return self.send(200, {"row": new_gift(row), **gift_summary()})
        if p == "/api/gifts/test-inbox":
            return self.send(200, import_test_inbox())
        m = re.match(r"^/api/gifts/(G\d+)/(approve|update)$", p)
        if m:
            f = approve_gift if m.group(2) == "approve" else update_gift
            return self.send(*f(m.group(1), b))
        if p == "/api/reset":
            with LOCK:
                STATE["gifts"].clear()
                STATE["seq"] = 0
            for h in RESET_HOOKS:
                h()
            if RESTART_MOCK[0]:
                RESTART_MOCK[0]()   # a fresh mock clears the clock, outbox and assignments
            mock("POST", "/outbox/reset")
            return self.send(*mock("POST", "/clock/reset"))
        if p == "/api/clock/advance":
            return self.send(*mock("POST", "/clock/advance", b))
        h = POST_ROUTES.get(p)
        if h:
            return self.send(*h(self.path, b))
        self.send(404, {"error": "not found"})


GET_ROUTES, POST_ROUTES, RESET_HOOKS = {}, {}, []
RESTART_MOCK = [None]  # set by run.py when it owns the mock API process


def serve(port=8790):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("QWELL Ops Desk on http://127.0.0.1:%d  (mock API %s)" % (port, MOCK))
    srv.serve_forever()


if __name__ == "__main__":
    serve()
