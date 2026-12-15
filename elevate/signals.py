"""Local checks that turn the mock API's data into signals.

Code does all the counting here. Claude never sees a name, an email address or a
phone number: people appear by their reference (SU-0009, V0083), and free text is
redacted on this machine first. Names stay in a local lookup the page uses.
"""
import json
import re
import urllib.error
import urllib.request
from datetime import date, datetime

MOCK_API = "http://127.0.0.1:8787"

CRISIS_PATTERNS = re.compile(
    r"\b(suicid\w*|kill (myself|me)|end (it|my life)|self[- ]harm|hurt(ing)? myself|"
    r"don'?t want to (live|be here)|no reason to live|want to die|overdos\w*|not safe at home)\b",
    re.I,
)
CRISIS_RESOURCES = (
    "988 Suicide & Crisis Lifeline (call or text 988), The Trevor Project 1-866-488-7386 "
    "or text START to 678-678, Trans Lifeline 877-565-8860, and 911 in immediate danger."
)
SPANISH_WORDS = {"hola", "quiero", "puedo", "ayudar", "tiempo", "semana", "gracias", "para", "con", "trabajo", "también", "comunidad"}
ACCESS_PATTERNS = re.compile(r"wheelchair|step-free|no stairs|seated|mobility|accessible", re.I)
REMOTE_ONLY = re.compile(r"(only|just)\s+(do\s+)?(remote|online)|remote only|online only|from home only", re.I)


def get(path):
    with urllib.request.urlopen(MOCK_API + path, timeout=10) as r:
        return json.load(r)


def post(path, body):
    req = urllib.request.Request(MOCK_API + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _d(value):
    return date.fromisoformat(value[:10]) if value else None


def redact(text, names=()):
    """Remove contact details and known names from free text before Claude sees it."""
    if not text:
        return text
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[EMAIL]", text)
    text = re.sub(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b", "[PHONE]", text)
    text = re.sub(r"\b\d{2,5}\s+\w+\s+(St|Street|Ave|Avenue|Rd|Road|Blvd|Ln|Dr)\b\.?", "[ADDRESS]", text)
    text = re.sub(r"@\w{3,}", "[HANDLE]", text)
    for n in sorted({n for n in names if n and len(n) > 1}, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(n)}\b", "[NAME]", text)
    return text


def lookup_preferences(email):
    try:
        data = get("/contact-preferences?email=" + urllib.request.quote(email))
    except urllib.error.HTTPError:
        return {"do_not_contact": False, "purposes": {}}
    ents = data.get("entities") or []
    out = {"do_not_contact": any(e.get("do_not_contact") for e in ents), "purposes": {}}
    for e in ents:
        for p in e.get("preferences", []):
            out["purposes"][p["purpose"]] = {"status": p["status"], "since": (p.get("updated_at") or "")[:10],
                                             "note": p.get("note")}
    return out


def collect():
    """Read everything the checks need from the mock API, as of its scenario clock."""
    clock = get("/clock")
    today = _d(clock["now"])
    signups = get("/org/signups")
    activation = get("/org/activation")
    onboarding = get("/org/onboarding/status")
    opps = get("/org/opportunities?status=open")
    inbox = get("/test-inbox")["messages"]
    story = get("/story/alex")["events"]
    try:
        g04 = get("/dashboard/goals/G04")["goal"]
    except Exception:
        g04 = None
    return dict(clock=clock, today=today, signups=signups, activation=activation,
                onboarding=onboarding, opps=opps, inbox=inbox, story=story, g04=g04)


def build(raw, handled=None):
    """Return (signals, people, tiles, handoffs). `handled` holds message ids answered in this app."""
    handled = handled or set()
    today = raw["today"]
    people = {}           # person_ref -> local-only contact details for the page
    by_email = {}
    for s in raw["signups"]:
        ref = s["signup_id"]
        people[ref] = {"first_name": s["first_name"], "last_name": s["last_name"], "email": s["email"],
                       "preferred_contact": s["preferred_contact"], "volunteer_id": s.get("volunteer_id")}
        by_email.setdefault(s["email"].lower(), []).append(s)
    names = [p["first_name"] for p in people.values()] + [p["last_name"] for p in people.values()]
    onb = {o["person_ref"]: o for o in raw["onboarding"]}
    act = {a["person_ref"]: a for a in raw["activation"]["items"]}
    signals, handoffs = [], []

    def add(sid, detector, severity, floor, title, problem, fix, owner, refs, values, source, purpose=None, extra=None):
        sig = {"signal_id": sid, "detector": detector, "default_severity": severity, "floor": floor,
               "title": title, "problem": problem, "fix": fix, "owner_role": owner,
               "person_refs": refs, "values": values, "source": source,
               "as_of": today.isoformat(), "message_purpose": purpose}
        if extra:
            sig.update(extra)
        signals.append(sig)

    # D01: possible crisis. Never sent to Claude; a person takes it.
    for m in raw["inbox"]:
        if CRISIS_PATTERNS.search(m.get("body", "")):
            handoffs.append({"message_id": m["message_id"], "received": m["received_at"][:10],
                             "resources": CRISIS_RESOURCES})
    for s in raw["signups"]:
        text = " ".join(filter(None, [s.get("skills_free_text"), s.get("availability_free_text"),
                                       s.get("interests_free_text"), s.get("notes")]))
        if CRISIS_PATTERNS.search(text):
            handoffs.append({"message_id": s["signup_id"], "received": s["submitted_at"][:10],
                             "resources": CRISIS_RESOURCES})

    # D02: emails from people that nobody has answered.
    # A message counts as answered when QWELL wrote later in the same thread.
    events = {e["event_id"]: e for e in raw["story"]}

    def root(eid):
        seen = set()
        while events.get(eid, {}).get("in_reply_to") and eid not in seen:
            seen.add(eid)
            eid = events[eid]["in_reply_to"]
        return eid

    qwell_by_thread = {}
    for e in raw["story"]:
        if e.get("from") == "qwell":
            qwell_by_thread.setdefault(root(e["event_id"]), []).append(e["at"])
    answered = set(handled)
    for e in raw["story"]:
        if any(t > e["at"] for t in qwell_by_thread.get(root(e["event_id"]), [])):
            answered.add(e["event_id"])
    alex_ref = "SU-ALEX"
    unanswered = [m for m in raw["inbox"] if m["channel"] == "email" and m["message_id"] not in answered
                  and not CRISIS_PATTERNS.search(m.get("body", ""))]
    for m in unanswered:
        days = (today - _d(m["received_at"])).days
        ref = next((s["signup_id"] for s in raw["signups"] if s["email"].lower() == m["from_email"].lower()), alex_ref)
        sev = "HIGH" if days >= 5 else "MEDIUM"
        add(f"S-REPLY-{m['message_id']}", "unanswered_email", sev, None,
            f"Email from {ref} unanswered for {days} days",
            f"{ref} wrote on {m['received_at'][:10]} (subject: \"{m['subject']}\"). No reply is on file after {days} days.",
            "Read it, change the plan if it asks for a change, and send a short reply.",
            "CEO", [ref], {"days_waiting": days, "received_on": m["received_at"][:10]},
            f"/test-inbox {m['message_id']}", "direct_reply",
            {"message_id": m["message_id"], "message_subject": m["subject"],
             "message_text_redacted": redact(m["body"], names)})

    # D03: signups that never got a first reply.
    waiting = []
    for s in raw["signups"]:
        if s["status"] == "new" and not s.get("first_reply_on"):
            waiting.append((s["signup_id"], (today - _d(s["submitted_at"])).days))
    old = sorted([w for w in waiting if w[1] > 21], key=lambda w: -w[1])
    recent = sorted([w for w in waiting if 2 < w[1] <= 21], key=lambda w: -w[1])
    if old:
        add("S-NOREPLY-OLD", "no_first_reply", "HIGH", "MEDIUM",
            f"{len(old)} signups waited over 3 weeks with no reply",
            f"{len(old)} people who signed up have had no reply for 22 to {old[0][1]} days.",
            "Send each a short, personal welcome with one first task that fits, today.",
            "CEO", [w[0] for w in old], {"count": len(old), "longest_wait_days": old[0][1]},
            "/org/signups status=new", "volunteer_asks")
    if recent:
        add("S-NOREPLY-NEW", "no_first_reply", "MEDIUM", None,
            f"{len(recent)} newer signups still need a first reply",
            f"{len(recent)} people signed up 3 to 21 days ago and have not heard back.",
            "Reply within 2 days of signup so the 7-day first-task goal is reachable.",
            "CEO", [w[0] for w in recent], {"count": len(recent), "longest_wait_days": recent[0][1]},
            "/org/signups status=new", "volunteer_asks")

    # D04: the same person signed up twice.
    keyed = {}
    for s in raw["signups"]:
        keyed.setdefault((s["first_name"].lower(), s["last_name"].lower(), (s.get("phone") or s["email"]).lower()), []).append(s)
    for group in [g for g in keyed.values() if len(g) > 1] + [g for g in by_email.values() if len(g) > 1]:
        refs = sorted({s["signup_id"] for s in group})
        sid = "S-DUP-" + "-".join(refs)
        if len(refs) > 1 and not any(x["signal_id"] == sid for x in signals):
            add(sid, "duplicate_signup", "MEDIUM", None, f"Same person signed up twice ({', '.join(refs)})",
                f"{' and '.join(refs)} share a name and contact details. Two records means two replies, or none.",
                "Merge the records, keep the earliest signup date, and send one reply that apologizes for the wait.",
                "CEO", refs, {"records": len(refs)}, "/org/signups")

    # D05: a business owner in the volunteer queue.
    for s in raw["signups"]:
        if "Partner my business" in (s.get("how_to_help") or ""):
            add(f"S-BIZ-{s['signup_id']}", "wrong_queue", "MEDIUM", None,
                f"{s['signup_id']} is a business partner lead, not a volunteer",
                f"{s['signup_id']} ticked \"Partner my business\" on the volunteer form. It sits in the volunteer queue.",
                "Hand it to the CRO for a partner conversation and tell the person who will contact them.",
                "CRO", [s["signup_id"]], {}, "/org/signups", "direct_reply",
                {"their_words_redacted": redact(s.get("interests_free_text") or s.get("notes") or "", names)})

    # D06: needs that the offered work doesn't meet (access, remote only, language).
    for s in raw["signups"]:
        o = onb.get(s["signup_id"], {})
        text = " ".join(filter(None, [s.get("skills_free_text"), s.get("availability_free_text"), s.get("interests_free_text")]))
        done = bool(o.get("first_task_done_on"))
        words = set(re.findall(r"[a-záéíóúñ]+", text.lower()))
        if len(words & SPANISH_WORDS) >= 3 and not done:
            add(f"S-LANG-{s['signup_id']}", "language", "MEDIUM", None,
                f"{s['signup_id']} wrote in Spanish",
                f"{s['signup_id']} filled in the form in Spanish. Onboarding step: {o.get('stuck_at') or 'not started'}.",
                "Reply in Spanish (a bilingual volunteer or lead checks it) and resend the agreement.",
                "CEO", [s["signup_id"]], {"stuck_for_days": o.get("stuck_for_days")}, "/org/signups", "volunteer_asks",
                {"their_words_redacted": redact(text, names)})
        if ACCESS_PATTERNS.search(text) and not done:
            add(f"S-ACCESS-{s['signup_id']}", "access_need", "MEDIUM", None,
                f"{s['signup_id']} needs step-free or remote work",
                f"{s['signup_id']} asked for an accessible site or remote work and has no first task done. "
                f"Waiting {o.get('stuck_for_days')} days at step {o.get('stuck_at')}.",
                "Offer one remote task that fits today.",
                "CEO", [s["signup_id"]], {"stuck_for_days": o.get("stuck_for_days")}, "/org/onboarding/status", "volunteer_asks",
                {"their_words_redacted": redact(text, names)})
        if REMOTE_ONLY.search(text) and not done and not ACCESS_PATTERNS.search(text):
            add(f"S-REMOTE-{s['signup_id']}", "remote_only", "LOW", None,
                f"{s['signup_id']} can only help online",
                f"{s['signup_id']} can only do short online tasks. Check that the offer they got is remote.",
                "Offer a remote task of 15 to 30 minutes.",
                "CEO", [s["signup_id"]], {}, "/org/signups", "volunteer_asks",
                {"their_words_redacted": redact(text, names)})

    # D07: onboarding stalls.
    no_followup, unsigned, no_invite = [], [], []
    for ref, o in onb.items():
        offered, done = _d(o.get("first_task_offered_on")), o.get("first_task_done_on")
        if offered and not done and (today - offered).days > 14 and act.get(ref, {}).get("status") not in ("paused", "withdrawn"):
            no_followup.append((ref, (today - offered).days))
        sent, signed = _d(o.get("agreement_sent_on")), o.get("agreement_signed_on")
        if sent and not signed and (today - sent).days >= 12:
            unsigned.append((ref, (today - sent).days))
        if signed and not o.get("workspace_invite_on"):
            no_invite.append((ref, (today - _d(signed)).days))
    if no_followup:
        no_followup.sort(key=lambda w: -w[1])
        add("S-NOFOLLOWUP", "placed_no_followup", "MEDIUM", None,
            f"{len(no_followup)} people offered a task with no follow-up",
            f"{len(no_followup)} people were offered a first task more than 14 days ago, haven't done it, and nobody has checked in.",
            "Check in with each: keep the task, swap it for one that fits, or release it.",
            "CEO", [w[0] for w in no_followup], {"count": len(no_followup), "longest_days": no_followup[0][1]},
            "/org/onboarding/status", "volunteer_asks")
    if unsigned:
        unsigned.sort(key=lambda w: -w[1])
        add("S-UNSIGNED", "agreement_unsigned", "MEDIUM", None,
            f"{len(unsigned)} volunteer agreements unsigned 12+ days",
            f"{len(unsigned)} people got the volunteer agreement 12 to {unsigned[0][1]} days ago and haven't signed it.",
            "Send one friendly reminder with the link, and offer help if the form is the problem.",
            "CEO", [w[0] for w in unsigned], {"count": len(unsigned), "longest_days": unsigned[0][1]},
            "/org/onboarding/status", "volunteer_asks")
    if no_invite:
        add("S-NOINVITE", "missed_automation", "HIGH", None,
            f"Workspace invite never sent to {len(no_invite)} signed volunteer(s)",
            f"{', '.join(r for r, _ in no_invite)} signed the agreement but the automatic workspace invite never went out.",
            "Send the invite by hand today and check why the automation skipped it.",
            "CTO", [r for r, _ in no_invite], {"count": len(no_invite), "days_since_signed": max(d for _, d in no_invite)},
            "/org/onboarding/status", "volunteer_asks")

    # D08: contact preferences that changed in the last 14 days (they change what we may send).
    for ref in [alex_ref] + [s["signup_id"] for s in raw["signups"] if s["status"] == "paused"]:
        if ref not in people:
            continue
        prefs = lookup_preferences(people[ref]["email"])
        people[ref]["preferences"] = prefs
        for purpose, p in prefs["purposes"].items():
            if p["status"] in ("paused", "opted_out") and p["since"] and (today - _d(p["since"])).days <= 30:
                keep = [k for k, v in prefs["purposes"].items() if v["status"] == "opted_in"]
                add(f"S-PREF-{ref}-{purpose}", "preference_change", "MEDIUM", "MEDIUM",
                    f"{ref} paused {purpose.replace('_', ' ')}",
                    f"{ref} paused {purpose.replace('_', ' ')} on {p['since']}. Still wanted: {', '.join(keep) or 'nothing'}.",
                    "Hold every message of that kind to them. Other purposes still go.",
                    "CRO" if purpose == "fundraising_appeals" else "CEO", [ref],
                    {"since": p["since"]}, "/contact-preferences")

    # D09: the goal for first shifts within a week.
    g = raw.get("g04")
    if g and g["status"] in ("off_track", "at_risk"):
        add("S-GOAL-G04", "goal", "HIGH" if g["status"] == "off_track" else "MEDIUM", "MEDIUM",
            "New volunteers aren't starting within a week",
            f"Goal G04 is {g['status'].replace('_', ' ')}: {g['current']}% against a target of {g['target']}%. {g['status_rule'].split('.')[0]}.",
            "Make first-task offers within 2 days of signup; the stalls in this briefing are where to start.",
            g["owner_role"], [], {"current_pct": g["current"], "target_pct": g["target"]},
            f"/dashboard/goals/G04 as of {g['as_of']}")

    # D10: open opportunities that close within 3 days.
    soon = [o for o in raw["opps"] if o.get("due") and 0 <= (_d(o["due"]) - today).days <= 3]
    if soon:
        add("S-OPPS-SOON", "opportunity_due", "LOW", None,
            f"{len(soon)} volunteer openings close within 3 days",
            f"{len(soon)} open tasks are due by {max(o['due'] for o in soon)}: " + "; ".join(f"{o['opp_id']} {o['title']}" for o in soon[:4]) + ".",
            "Offer them to people waiting for a first task, matching time and remote needs.",
            "CEO", [], {"count": len(soon)}, "/org/opportunities", None,
            {"opportunities": [{k: o[k] for k in ("opp_id", "title", "minutes_needed", "remote_ok", "due", "skills")} for o in soon]})

    counts = raw["activation"]["counts"]
    tiles = {"as_of": raw["activation"]["as_of"], "counts": counts, "rule": raw["activation"]["rule"],
             "total": sum(counts.values()), "goal": g, "waiting_first_reply": len(waiting)}
    return signals, people, tiles, handoffs


def fingerprint(signals):
    return json.dumps([{k: v for k, v in s.items()} for s in signals], sort_keys=True)
