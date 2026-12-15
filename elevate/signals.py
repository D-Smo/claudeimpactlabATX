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


STEP_WORDS = {
    "welcome_reply": "getting a first hello from QWELL",
    "agreement_signed": "signing the volunteer agreement",
    "photo_permission": "saying yes or no to photos",
    "workspace_invite": "getting the invite to QWELL's online team space",
    "first_task_offered": "being offered a first task",
    "first_task_done": "doing their first task",
    "checkin": "a check-in after their first task",
    "paused": "a pause they asked for",
}
PURPOSE_WORDS = {
    "fundraising_appeals": "donation requests",
    "program_updates": "program news and the newsletter",
    "volunteer_asks": "volunteer requests",
    "event_invites": "event invitations",
    "direct_reply": "direct replies",
}
EXPLAIN = {
    "unanswered_email": "Someone emailed QWELL and nobody wrote back. People who wait too long often give up and drift away.",
    "no_first_reply": "When someone signs up to volunteer, QWELL should say hello within 2 days. These people never heard anything back.",
    "duplicate_signup": "The same person filled in the signup form twice, so they show up as two people. That can mean two replies, or none.",
    "wrong_queue": "This person used the volunteer form, but they really want their business to partner with QWELL. That's a job for the person who handles partners (the CRO), not volunteer placement.",
    "language": "This person wrote in Spanish but got replies in English, so they may not have understood what to do next.",
    "access_need": "This person told us they need a place without stairs, a seated task, or work from home. They're waiting for a task that fits.",
    "remote_only": "This person can only help online, in short bits. Any task offered should be done from home.",
    "placed_no_followup": "These people were offered a first task weeks ago but haven't done it, and nobody checked whether it still works for them.",
    "agreement_unsigned": "Every volunteer signs a short agreement before starting. These people got it almost 2 weeks ago or more and haven't signed, so they can't start.",
    "missed_automation": "After someone signs the agreement, QWELL's system should invite them to the online team space by itself. For this person it didn't, so they're stuck.",
    "preference_change": "This person asked QWELL to stop sending one kind of message. Everyone must respect that, while other kinds of messages can still go.",
    "goal": "QWELL's goal is that new volunteers do their first shift within a week of joining. Right now most don't, which is the big picture behind the other cards.",
    "opportunity_due": "These volunteer tasks need someone in the next few days. People waiting for a first task could take them.",
}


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
               "as_of": today.isoformat(), "message_purpose": purpose, "what_this_means": EXPLAIN.get(detector, "")}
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
            f"{ref} emailed {days} days ago and got no reply",
            f"{ref} sent an email on {m['received_at'][:10]} called \"{m['subject']}\". It's been {days} days and nobody has written back.",
            "Read the email, do what it asks if anything, and send a short, friendly reply today.",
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
            f"{len(old)} new volunteers never heard back, for over 3 weeks",
            f"{len(old)} people signed up to volunteer and have waited between 22 and {old[0][1]} days without any reply from QWELL.",
            "Send each one a short, personal hello today, say sorry for the wait, and offer one small first task.",
            "CEO", [w[0] for w in old], {"count": len(old), "longest_wait_days": old[0][1]},
            "/org/signups status=new", "volunteer_asks")
    if recent:
        add("S-NOREPLY-NEW", "no_first_reply", "MEDIUM", None,
            f"{len(recent)} recent volunteers still need a hello",
            f"{len(recent)} people signed up in the last 3 weeks and haven't heard from QWELL yet.",
            "Send each a quick hello this week. Aim to reply within 2 days of signup from now on.",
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
                f"{' and '.join(refs)} are the same person: same name and phone, and the email differs only in capital letters.",
                "Combine them into one record, keep the first signup date, and send one reply that says sorry for the wait.",
                "CEO", refs, {"records": len(refs)}, "/org/signups")

    # D05: a business owner in the volunteer queue.
    for s in raw["signups"]:
        if "Partner my business" in (s.get("how_to_help") or ""):
            add(f"S-BIZ-{s['signup_id']}", "wrong_queue", "MEDIUM", None,
                f"{s['signup_id']} wants to partner a business, not volunteer",
                f"{s['signup_id']} ticked \"Partner my business\" on the volunteer form, so the request is sitting in the wrong pile.",
                "Pass it to the CRO (who handles business partners), and tell the person who will get in touch.",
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
                f"{s['signup_id']} filled in the signup form in Spanish. They're stuck at {STEP_WORDS.get(o.get('stuck_at'), 'the start')}.",
                "Write back in Spanish (have a Spanish speaker check it) and send the agreement again.",
                "CEO", [s["signup_id"]], {"stuck_for_days": o.get("stuck_for_days")}, "/org/signups", "volunteer_asks",
                {"their_words_redacted": redact(text, names)})
        if ACCESS_PATTERNS.search(text) and not done:
            add(f"S-ACCESS-{s['signup_id']}", "access_need", "MEDIUM", None,
                f"{s['signup_id']} needs step-free or remote work",
                f"{s['signup_id']} asked for a place without stairs or work from home, and still has no task. "
                f"They've waited {o.get('stuck_for_days')} days at {STEP_WORDS.get(o.get('stuck_at'), 'the next step')}.",
                "Offer them one task they can do from home, today.",
                "CEO", [s["signup_id"]], {"stuck_for_days": o.get("stuck_for_days")}, "/org/onboarding/status", "volunteer_asks",
                {"their_words_redacted": redact(text, names)})
        if REMOTE_ONLY.search(text) and not done and not ACCESS_PATTERNS.search(text):
            add(f"S-REMOTE-{s['signup_id']}", "remote_only", "LOW", None,
                f"{s['signup_id']} can only help online",
                f"{s['signup_id']} can only do short tasks online. Make sure what we offered can be done from home.",
                "Offer a 15 to 30 minute task they can do from home.",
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
            f"{len(no_followup)} volunteers got a task but nobody checked on them",
            f"{len(no_followup)} people were offered a first task over 2 weeks ago, haven't done it, and nobody has asked how it's going.",
            "Send each a short check-in: keep the task, swap it for an easier one, or let it go with no pressure.",
            "CEO", [w[0] for w in no_followup], {"count": len(no_followup), "longest_days": no_followup[0][1]},
            "/org/onboarding/status", "volunteer_asks")
    if unsigned:
        unsigned.sort(key=lambda w: -w[1])
        add("S-UNSIGNED", "agreement_unsigned", "MEDIUM", None,
            f"{len(unsigned)} volunteers haven't signed their agreement",
            f"{len(unsigned)} people got the volunteer agreement between 12 and {unsigned[0][1]} days ago and haven't signed it, so they can't start.",
            "Send one friendly reminder with the link, and offer to help if the form is confusing.",
            "CEO", [w[0] for w in unsigned], {"count": len(unsigned), "longest_days": unsigned[0][1]},
            "/org/onboarding/status", "volunteer_asks")
    if no_invite:
        add("S-NOINVITE", "missed_automation", "HIGH", None,
            f"{len(no_invite)} volunteer never got the team-space invite",
            f"{', '.join(r for r, _ in no_invite)} signed the volunteer agreement, but QWELL's system never sent the invite to the online team space.",
            "Send the invite by hand today, then check why the system skipped it.",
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
                    f"{ref} asked for no more {PURPOSE_WORDS.get(purpose, purpose)}",
                    f"On {p['since']}, {ref} asked QWELL to stop sending {PURPOSE_WORDS.get(purpose, purpose)} for now. They still want: {', '.join(PURPOSE_WORDS.get(k, k) for k in keep) or 'nothing'}.",
                    f"Don't send them {PURPOSE_WORDS.get(purpose, purpose)}. Everything else they still want can go.",
                    "CRO" if purpose == "fundraising_appeals" else "CEO", [ref],
                    {"since": p["since"]}, "/contact-preferences")

    # D09: the goal for first shifts within a week.
    g = raw.get("g04")
    if g and g["status"] in ("off_track", "at_risk"):
        add("S-GOAL-G04", "goal", "HIGH" if g["status"] == "off_track" else "MEDIUM", "MEDIUM",
            "Most new volunteers don't start within a week",
            f"QWELL wants at least {g['target']}% of new volunteers to do a first shift within a week. Right now it's {g['current']}%: {g['status_rule'].split('.')[0]}.",
            "Offer every new person a first task within 2 days of signing up. Fixing the other cards on this page is how to get there.",
            g["owner_role"], [], {"current_pct": g["current"], "target_pct": g["target"]},
            f"/dashboard/goals/G04 as of {g['as_of']}")

    # D10: open opportunities that close within 3 days.
    soon = [o for o in raw["opps"] if o.get("due") and 0 <= (_d(o["due"]) - today).days <= 3]
    if soon:
        add("S-OPPS-SOON", "opportunity_due", "LOW", None,
            f"{len(soon)} volunteer tasks need someone in the next 3 days",
            f"{len(soon)} tasks still need a volunteer by {max(o['due'] for o in soon)}: " + "; ".join(o['title'] for o in soon[:4]) + ".",
            "Offer them to people waiting for a first task, matching their time and whether they can come in person.",
            "CEO", [], {"count": len(soon)}, "/org/opportunities", None,
            {"opportunities": [{k: o[k] for k in ("opp_id", "title", "minutes_needed", "remote_ok", "due", "skills")} for o in soon]})

    counts = raw["activation"]["counts"]
    tiles = {"as_of": raw["activation"]["as_of"], "counts": counts, "rule": raw["activation"]["rule"],
             "total": sum(counts.values()), "goal": g, "waiting_first_reply": len(waiting)}
    return signals, people, tiles, handoffs


def fingerprint(signals):
    return json.dumps([{k: v for k, v in s.items()} for s in signals], sort_keys=True)
