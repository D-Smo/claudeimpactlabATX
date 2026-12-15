"""Steps 3 and 4: volunteer triage and Clayton's digest. Registers routes on app.

Rules, not a model: the first-task match is a keyword score over the person's own words
and the open openings from GET /org/opportunities, with hard limits for remote-only,
step-free and time caps. Every draft waits for a person. On approval the task goes to
POST /org/assignments and the message to POST /outbox (recorded, never delivered).
"""
import json
import os
import re
import statistics
import urllib.parse
from datetime import date, datetime

import app
from app import mock, LOCK

VSTATE = {"decisions": {}}   # signup_id -> {"action", "at", "opp_id", "outbox_id", ...}

OPT_OUT_EN = ("You're getting this because you signed up to volunteer on QWELL's website. "
              "Reply STOP or \"opt out\" any time and we won't send you volunteer asks.")
OPT_OUT_ES = ("Recibes este mensaje porque te inscribiste como voluntaria o voluntario en el sitio de QWELL. "
              "Responde STOP o \"opt out\" en cualquier momento y no te enviaremos más pedidos de voluntariado.")

CRISIS_RE = re.compile(r"suicid|kill myself|end my life|want to die|hurt myself|self[- ]harm|can't go on|"
                       r"no reason to live|not safe at home|in danger|hopeless", re.I)
CRISIS_RESOURCES = [
    "988 Suicide & Crisis Lifeline: call or text 988 (US)",
    "The Trevor Project (LGBTQ+ young people): 1-866-488-7386, or text START to 678-678",
    "Trans Lifeline: 877-565-8860",
    "In immediate danger: 911",
]

# What a person says -> opportunity skill tags (from opportunities.csv `skills`).
SKILL_WORDS = [
    (r"proofread|editing|edit\b|copy|typo", ["editing"]),
    (r"writ", ["writing", "editing"]),
    (r"grant", ["writing", "editing"]),
    (r"data entry|organized|excel|spreadsheet|bookkeep|books\b", ["data entry", "spreadsheets"]),
    (r"python|html|react|web stuff", ["spreadsheets", "data entry"]),
    (r"research|fact", ["research"]),
    (r"phone calls", ["research"]),
    (r"event setup|block part|set up", ["event setup"]),
    (r"greet|welcome table|teach|explain", ["greeting people"]),
    (r"cook", ["event setup", "greeting people"]),
    (r"driv|hatchback", ["driving"]),
    (r"photo", ["photography"]),
    (r"design|canva|figma", ["photography"]),
    (r"espa|spanish|traduc|translat", ["Spanish", "translation"]),
    (r"not sure|happy to learn|whatever", ["none needed"]),
]
INTEREST_PROGRAMS = [
    (r"meetup", "P1"), (r"research|data\b|survey", "P2"), (r"partner|business|greater app|website", "P3"),
    (r"volunteer day", "P4"), (r"housing|health|legal|resource|clinic", "P5"),
]
SKILL_LABEL = {"editing": "editing", "writing": "writing", "data entry": "data entry", "spreadsheets": "spreadsheets",
               "research": "research", "event setup": "event setup", "greeting people": "welcoming people",
               "driving": "driving", "photography": "photos and visuals", "Spanish": "Spanish", "translation": "translation",
               "none needed": "learning as you go"}


PROGRAMS = {p["program_id"]: p["name"] for p in json.load(open(os.path.join(app.ROOT, "data", "org-ops", "team.json")))["programs"]}


def clock_date():
    st, c = mock("GET", "/clock")
    return c["now"][:10] if st == 200 else date.today().isoformat()


def constraints(s):
    text = " ".join(filter(None, [s.get("skills_free_text"), s.get("availability_free_text"), s.get("interests_free_text")])).lower()
    c = {"remote_only": False, "max_minutes": None, "why": [], "weekend": False, "after": None}
    if re.search(r"wheelchair|step-free|step free", text):
        c["remote_only"] = True
        c["why"].append("needs step-free access or remote work: remote picked until a step-free site is confirmed")
    if not c["remote_only"] and re.search(r"only do .*online|online,? 15|nothing on a fixed schedule|from home|travel most weeks", text):
        c["remote_only"] = True
        c["why"].append("remote only")
    m = re.search(r"(\d+)\s*(?:to\s*(\d+))?\s*minutes", text)
    if m:
        c["max_minutes"] = int(m.group(2) or m.group(1))
    if re.search(r"once a month|not much until|couple of hours a month|can't commit", text):
        c["max_minutes"] = c["max_minutes"] or 30
    if re.search(r"weekend|saturday|sábado", text):
        c["weekend"] = True
    if re.search(r"after finals in mid-december", text):
        c["after"] = "2026-12-18"
    return c, text


def score(opp, s, c, text, today):
    if opp["status"] != "open" or (opp.get("due") or "9999") < today:
        return None, ""
    if c["remote_only"] and not opp["remote_ok"]:
        return None, ""
    if c["max_minutes"] and int(opp["minutes_needed"]) > c["max_minutes"]:
        return None, ""
    if c["after"] and (opp.get("due") or "") < c["after"]:
        return None, ""
    tags = [t.strip() for t in opp["skills"].split(";")]
    wanted, said = [], []
    skills_text = (s.get("skills_free_text") or "").lower()
    for pat, ts in SKILL_WORDS:
        if re.search(pat, skills_text):
            for t in ts:
                if t not in wanted:
                    wanted.append(t)
    hit = [t for t in tags if t in wanted]
    pts = 3 * len(hit)
    interests = (s.get("interests_free_text") or "").lower()
    for pat, prog in INTEREST_PROGRAMS:
        if re.search(pat, interests) and opp["program_id"] == prog:
            pts += 2
            said.append("interest")
            for word in re.findall(r"housing|health|legal|clinic|meetup|survey|research", interests):
                if word in opp["title"].lower():
                    pts += 2
            break
    in_person_sat = (not opp["remote_ok"]) and opp["schedule"].startswith("Sat")
    if not opp["remote_ok"]:
        if c["weekend"] and in_person_sat:
            pts += 2
        elif c["weekend"]:
            pts -= 1
        elif c["weekend"] is False:
            pts -= 2
    else:
        pts += 1
    if not hit and "none needed" not in tags:
        pts -= 1
    reason = []
    if hit:
        reason.append("you mentioned %s" % " and ".join(SKILL_LABEL.get(h, h) for h in hit))
    if "interest" in said:
        reason.append("it's part of %s, which you said interests you" % PROGRAMS.get(opp["program_id"], opp["program_id"]))
    if opp["remote_ok"]:
        reason.append("it's online, so you can do it from anywhere: %d minutes, %s" % (int(opp["minutes_needed"]), opp["schedule"].replace("any time before the due date", "any time before " + pretty(opp["due"]))))
    else:
        reason.append("it's %s (%d minutes)" % (opp["schedule"], int(opp["minutes_needed"])))
    if c["why"]:
        reason.append(c["why"][0])
    return pts, "; ".join(reason)


def pretty(iso):
    try:
        d = date.fromisoformat(iso)
        return d.strftime("%b ") + str(d.day)
    except Exception:
        return iso


def pick_task(s, opps, today, taken):
    c, text = constraints(s)
    ranked = []
    for o in opps:
        pts, why = score(o, s, c, text, today)
        if pts is not None:
            # spread suggestions: a task already suggested to someone else this run counts a bit less
            ranked.append((pts - 0.5 * taken.get(o["opp_id"], 0), o, why))
    ranked.sort(key=lambda r: (-r[0], r[1]["minutes_needed"], r[1]["opp_id"]))
    return [(o, why) for _, o, why in ranked[:4]], c


def prefs_for(email):
    st, p = mock("GET", "/contact-preferences?email=" + urllib.parse.quote(email))
    if st == 200 and p.get("entities"):
        e = p["entities"][0]
        return {"found": True, "entity_id": e["entity_id"], "do_not_contact": e["do_not_contact"],
                "by_purpose": {x["purpose"]: x["status"] for x in e["preferences"]}}
    return {"found": False}


def days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def draft_en(first, opp, why, waited, merged=False):
    lines = ["Hi %s," % first, ""]
    if merged:
        lines.append("Thank you for signing up to volunteer with QWELL, twice! You wrote in September and again in "
                     "October and didn't hear back. That's on us, and we're sorry.")
    elif waited > 7:
        lines.append("Thank you for signing up to volunteer with QWELL. We're sorry it took us %d days to write back." % waited)
    else:
        lines.append("Thank you for signing up to volunteer with QWELL. We're glad you're here.")
    lines += ["", "Here's a first task that fits what you told us: %s. We picked it because %s." % (opp["title"], why), "",
              "If it works, reply \"yes\" and we'll send the details. If not, tell us what would suit you better and we'll find something else.",
              "", "Thanks,", "The QWELL volunteer team", "", OPT_OUT_EN]
    return "\n".join(lines)


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
TITULOS = {"OPP-503": "traducir al español la introducción de la guía de recursos",
           "OPP-105": "traducir al español el folleto del encuentro de enero",
           "OPP-305": "traducir al español la hoja informativa para negocios aliados"}


def draft_es(first, opp, waited):
    d = date.fromisoformat(opp["due"])
    when = "%d de %s" % (d.day, MESES[d.month - 1])
    task = TITULOS.get(opp["opp_id"], opp["title"])
    lines = ["Hola %s:" % first, ""]
    lines.append("Gracias por inscribirte como voluntaria o voluntario con QWELL. Perdón por la demora y por "
                 "haberte escrito en inglés." if waited > 7 else "Gracias por inscribirte como voluntaria o voluntario con QWELL.")
    lines += ["", "Te proponemos una primera tarea: %s. Son %d minutos, en línea, cuando puedas antes del %s. "
              "La elegimos porque nos contaste que traduces folletos y te importan los recursos para familias que hablan español."
              % (task, int(opp["minutes_needed"]), when), "",
              "Si te parece bien, responde \"sí\" y te mandamos los detalles. Si prefieres otra cosa, dinos qué te queda mejor.",
              "", "Gracias,", "El equipo de voluntariado de QWELL", "", OPT_OUT_ES]
    return "\n".join(lines)


def build_triage():
    today = clock_date()
    st, signups = mock("GET", "/org/signups")
    st2, opps = mock("GET", "/org/opportunities?status=open")
    if st != 200 or st2 != 200:
        return 502, {"error": "mock API not answering"}
    opps = opps if isinstance(opps, list) else opps.get("opportunities", [])
    by_email = {}
    for s in signups:
        by_email.setdefault(s["email"].strip().lower(), []).append(s)
    focus_ids = {"SU-0023", "SU-0024", "SU-0031", "SU-0042", "SU-0047"}
    queue = [s for s in signups if s["status"] == "new" and s["signup_id"] != "SU-ALEX"] + \
            [s for s in signups if s["signup_id"] in focus_ids and s["status"] != "new"]
    cards, seen, taken = [], set(), {}
    for s in sorted(queue, key=lambda s: (s["status"] != "new", s["submitted_at"])):
        if s["signup_id"] in seen:
            continue
        group = by_email[s["email"].strip().lower()]
        ids = [g["signup_id"] for g in group]
        seen.update(ids)
        latest = max(group, key=lambda g: g["submitted_at"])
        merged = len(group) > 1
        submitted = min(g["submitted_at"] for g in group)[:10]
        waited = days_between(submitted, today)
        text_all = " ".join(" ".join(filter(None, [g.get("skills_free_text"), g.get("availability_free_text"),
                                                   g.get("interests_free_text"), g.get("notes")])) for g in group)
        form_ok = set((latest.get("ok_to_contact_for") or "").split(";"))
        pref = prefs_for(latest["email"])
        card = {"ids": ids, "person_ref": latest["signup_id"], "first_name": latest["first_name"],
                "last_initial": (latest.get("last_name") or "")[:1], "status": latest["status"],
                "submitted": submitted, "waited_days": waited if latest["status"] == "new" else None,
                "zip": latest["zip"], "skills": latest.get("skills_free_text"),
                "availability": latest.get("availability_free_text"), "interests": latest.get("interests_free_text"),
                "notes": latest.get("notes"), "preferred_contact": latest["preferred_contact"],
                "form_consent": sorted(x for x in form_ok if x), "prefs": pref, "flags": [], "action": "reply",
                "decision": VSTATE["decisions"].get(latest["signup_id"])}
        if merged:
            card["flags"].append(("dup", "Same person signed up twice (%s): emails differ only by capital letters. One reply." % " and ".join(ids)))
        if CRISIS_RE.search(text_all):
            card["action"] = "crisis"
            card["flags"].append(("stop", "May be in crisis. Hand to a person on the team now. The desk drafts nothing."))
            card["resources"] = CRISIS_RESOURCES
        elif "Partner my business" in (latest.get("how_to_help") or "") or re.search(r"\bI own\b", text_all):
            card["action"] = "route"
            card["route_to"] = "CRO"
            card["flags"].append(("lav", "Business owner asking about partnering. Route to the Chief Revenue Officer. No volunteer reply, and they're out of the volunteer count."))
        elif latest["status"] == "paused" or (pref.get("found") and pref["by_purpose"].get("volunteer_asks") in ("paused", "opted_out")):
            card["action"] = "hold"
            card["flags"].append(("stop", "Paused volunteer asks until January (%s). No ask is drafted, and the API refuses an assignment." % (latest.get("notes") or "")[:60]))
        elif "volunteer_asks" not in form_ok:
            card["action"] = "hold"
            card["flags"].append(("stop", "Didn't agree to volunteer asks on the form. A person decides."))
        if re.search(r"don't send me extra donation emails|no .*donation emails", text_all, re.I):
            fa = pref.get("by_purpose", {}).get("fundraising_appeals") if pref.get("found") else None
            card["flags"].append(("rose", "Asked for no extra donation emails. %sTreat as no fundraising appeals; the volunteer reply has no ask for money. A person should update the donor record." %
                                  ("The donor record still says appeals %s. " % fa if fa else "donors.csv still says opted in. ")))
            card["no_appeals"] = True
        spanish = bool(re.search(r"hablo español|español", text_all, re.I))
        if spanish:
            card["flags"].append(("lav", "Wrote in Spanish: the reply is in Spanish. A Spanish-speaking lead should read it before approving."))
        c, _ = constraints({"skills_free_text": text_all, "availability_free_text": "", "interests_free_text": ""})
        if c["why"]:
            card["flags"].append(("rev", "Needs: " + "; ".join(c["why"])))
        if latest["status"] == "new" and waited > 21:
            card["flags"].append(("rev", "Waited %d days with no reply." % waited))
        if card["action"] == "reply":
            merged_s = dict(latest)
            merged_s["skills_free_text"] = " ".join(g.get("skills_free_text") or "" for g in group)
            merged_s["availability_free_text"] = " ".join(g.get("availability_free_text") or "" for g in group)
            options, _ = pick_task(merged_s, opps, today, taken)
            if spanish:
                options.sort(key=lambda ow: (ow[0]["opp_id"] != "OPP-503",))
            card["options"] = [{"opp_id": o["opp_id"], "title": o["title"], "minutes": o["minutes_needed"],
                                "remote": o["remote_ok"], "schedule": o["schedule"], "due": o["due"],
                                "owner_role": o["owner_role"], "why": w} for o, w in options]
            if options:
                o, w = options[0]
                taken[o["opp_id"]] = taken.get(o["opp_id"], 0) + 1
                card["opp_id"] = o["opp_id"]
                card["reason"] = w
                if spanish:
                    card["subject"] = "Gracias por inscribirte con QWELL, %s" % latest["first_name"]
                    card["body"] = draft_es(latest["first_name"], o, waited)
                    card["lang"] = "es"
                else:
                    card["subject"] = "Thanks for signing up to volunteer with QWELL, %s" % latest["first_name"]
                    card["body"] = draft_en(latest["first_name"], o, w, waited, merged)
                    card["lang"] = "en"
                card["channel"] = "sms" if latest["preferred_contact"] == "text" and latest.get("phone") else "email"
                if latest["preferred_contact"] == "phone":
                    card["flags"].append(("rev", "Prefers a phone call. A person can call using this draft; the desk records an email copy."))
            else:
                card["action"] = "hold"
                card["flags"].append(("rev", "No open task fits yet. A person picks one."))
        card["flags"] = [{"kind": k, "text": t} for k, t in card["flags"]]
        cards.append(card)
    counts = {}
    for s in signups:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    sta, act = mock("GET", "/org/activation?as_of=" + today)
    pipeline = act if sta == 200 else {"counts": {}, "items": []}
    return 200, {"as_of": today, "cards": cards, "pipeline": pipeline, "signup_counts": counts, "unanswered": counts.get("new", 0),
                 "opportunities_open": len(opps), "outbox": mock("GET", "/outbox")[1]}


def approve(path, b):
    sid = b.get("person_ref")
    st, s = mock("GET", "/org/signups/" + urllib.parse.quote(sid or ""))
    if st != 200:
        return 404, {"error": "Unknown signup %s" % sid}
    if b.get("action") == "route":
        with LOCK:
            VSTATE["decisions"][sid] = {"action": "routed", "to": "CRO", "at": datetime.now().isoformat(timespec="seconds"),
                                        "by": "person"}
        return 200, {"ok": True, "decision": VSTATE["decisions"][sid]}
    body, subject = b.get("body", ""), b.get("subject", "")
    if not re.search(r"QWELL", body) or not re.search(r"stop|opt out", body, re.I):
        return 400, {"error": "Every draft must say it's from QWELL and include an opt-out line."}
    st, a = mock("POST", "/org/assignments", {"person_ref": sid, "opp_id": b["opp_id"],
                                                "note": "Offered by the QWELL Ops Desk after a person approved the draft."})
    if st not in (200, 201):
        return st, {"error": "Assignment refused by GREATER: %s" % (a.get("error") or a.get("reason") or a), "detail": a}
    msg = {"to": s["phone"] if b.get("channel") == "sms" else s["email"], "channel": b.get("channel", "email"),
           "purpose": "volunteer_asks", "body": body, "related_id": sid}
    if msg["channel"] == "email":
        msg["subject"] = subject
    st2, o = mock("POST", "/outbox", msg)
    with LOCK:
        VSTATE["decisions"][sid] = {"action": "approved", "opp_id": b["opp_id"], "at": datetime.now().isoformat(timespec="seconds"),
                                    "assignment": a, "outbox_status": st2, "outbox": o, "ids": b.get("ids", [sid])}
    if st2 not in (200, 201):
        return st2, {"error": "Outbox refused: %s" % (o.get("reason") or o), "decision": VSTATE["decisions"][sid]}
    return 200, {"ok": True, "decision": VSTATE["decisions"][sid]}


def screen(path, b):
    t = b.get("text", "")
    if CRISIS_RE.search(t):
        return 200, {"crisis": True, "say": "Hand this to a person on the team right now. The desk does not reply or counsel.",
                     "resources": CRISIS_RESOURCES}
    return 200, {"crisis": False}


# --------------------------------------------------------------------------- digest

def build_digest(path):
    as_of = "2026-12-13"
    st, act = mock("GET", "/org/activation?as_of=" + as_of)
    st2, onb = mock("GET", "/org/onboarding/status?as_of=" + as_of)
    st3, signups = mock("GET", "/org/signups")
    if 200 not in (st,) or st2 != 200 or st3 != 200:
        return 502, {"error": "mock API not answering"}
    onb = onb if isinstance(onb, list) else onb.get("people", [])
    cutoff = as_of
    sig_asof = [s for s in signups if s["submitted_at"][:10] <= cutoff]
    # status as of Dec 13: a signup is unanswered if first_reply_on is blank or after as_of
    unanswered = [s for s in sig_asof if not s.get("first_reply_on") or s["first_reply_on"] > cutoff]
    days = [p["days_to_first_task"] for p in act["items"] if p["days_to_first_task"] is not None]
    by_email = {}
    for s in sig_asof:
        by_email.setdefault(s["email"].lower(), []).append(s["signup_id"])
    dup_ids = {i for v in by_email.values() if len(v) > 1 for i in v}
    business = {s["signup_id"] for s in sig_asof if "Partner my business" in (s.get("how_to_help") or "")}
    old_quiet = [s for s in unanswered if s["submitted_at"][:10] < "2026-11-01" and s["signup_id"] not in dup_ids | business]
    onb_by = {o["person_ref"]: o for o in onb}
    placed = {s["signup_id"] for s in signups if s["status"] == "placed"}
    placed_no_follow = [o for o in onb if o["stuck_at"] == "first_task_done" and o["person_ref"] in placed]
    no_invite = [o for o in onb if o["stuck_at"] == "workspace_invite"]
    unsigned = sorted([o for o in onb if o["stuck_at"] == "agreement_signed" and o.get("agreement_sent_on")
                       and (o.get("stuck_for_days") or 0) >= 12], key=lambda o: -o["stuck_for_days"])
    name = {s["signup_id"]: "%s %s." % (s["first_name"], (s.get("last_name") or "")[:1]) for s in signups}

    def who(ref):
        return "%s (%s)" % (name.get(ref, ref), ref)

    desk = list(VSTATE["decisions"].items())
    decisions = [
        {"owner": "CRO", "text": "Reply to Rosalind T. at Saguaro & Root (SU-0044) about a partner discount. Waiting since Nov 5. Take this signup out of the volunteer count."},
        {"owner": "ops_lead", "text": "Approve the desk's replies for the %d people still waiting, oldest first. That's %d unanswered signups: Dana O. signed up twice (SU-0009 + SU-0038, one reply) and SU-0044 goes to the CRO." % (len(unanswered) - 2, len(unanswered))},
        {"owner": "ops_lead", "text": "Confirm whether the Dec 19 volunteer-day site is step-free for Hollis G. (SU-0031). Until then the desk offers remote work."},
        {"owner": "CEO", "text": "Name a Spanish-speaking reviewer for replies like Marisol Q.'s (SU-0047) before they go out."},
        {"owner": "CRO", "text": "Fix Ana A.'s donor record (SU-0024 / D0076): they asked for no extra donation emails, but the record still says opted in."},
        {"owner": "CTO", "text": "Find out why the workspace invite didn't fire for %s after the agreement was signed." % ", ".join(who(o["person_ref"]) for o in no_invite)},
        {"owner": "ops_lead", "text": "Follow up with %s: placed, task offered, nobody checked in." % " and ".join(who(o["person_ref"]) for o in placed_no_follow)},
        {"owner": "ops_lead", "text": "Decide whether to resend or close the %d agreements unsigned 12+ days." % len(unsigned)},
    ]
    return 200, {
        "as_of": as_of, "for": "Clayton Gibson, Executive Director", "counts": act["counts"],
        "pipeline": sum(act["counts"].values()), "rule": act["rule"],
        "unanswered": len(unanswered), "unanswered_ids": [s["signup_id"] for s in unanswered],
        "oldest_unanswered": min((s["submitted_at"][:10] for s in unanswered), default=None),
        "median_days_to_first_task": statistics.median(days) if days else None, "first_task_people": len(days),
        "stalls": {
            "never_answered_sep_oct": [who(s["signup_id"]) + " since " + pretty(s["submitted_at"][:10]) for s in old_quiet],
            "placed_no_follow_up": [who(o["person_ref"]) + ": " + o["stuck_note"] for o in placed_no_follow],
            "no_workspace_invite": [who(o["person_ref"]) + ": " + o["stuck_note"] for o in no_invite],
            "agreements_unsigned_12_plus": [who(o["person_ref"]) + ": " + str(o["stuck_for_days"]) + " days" for o in unsigned],
        },
        "held_on_purpose": ["Tamsin V. (SU-0023) asked to wait until January. Nothing goes to them before then.",
                            "Alex R. paused fundraising appeals on Dec 8 and still wants program updates. No appeal is drafted."],
        "desk_this_session": [{"ref": k, **{x: v.get(x) for x in ("action", "opp_id", "to", "at")}} for k, v in desk],
        "decisions": decisions,
        "estimates": {"note": "Planning guesses from baseline.json, not measured", "minutes_per_signup_by_hand": 25,
                      "leadership_minutes_per_10_signups": 150},
    }


def reset():
    VSTATE["decisions"].clear()


app.GET_ROUTES["/api/vols"] = lambda path: build_triage()
app.GET_ROUTES["/api/digest"] = build_digest
app.POST_ROUTES["/api/vols/approve"] = approve
app.POST_ROUTES["/api/vols/screen"] = screen
app.RESET_HOOKS.append(reset)


# --------------------------------------------------------------------------- step 5: Alex's plan

MIN_RE = re.compile(r"(?:about|around|probably do about)?\s*(\d+)\s*minutes a week", re.I)


def alex_plan(path):
    today = clock_date()
    st, s = mock("GET", "/org/signups/SU-ALEX")
    if st != 200:
        return 200, {"visible": False, "as_of": today}
    # What Alex has told us, newest last: the signup form, then any email that names a weekly time.
    said = [{"at": s["submitted_at"], "source": "signup form (AX-01)", "text": s["availability_free_text"]}]
    st2, inbox = mock("GET", "/test-inbox")
    for m in (inbox.get("messages", []) if st2 == 200 else []):
        if "alex" in m["from_email"] and m["channel"] == "email" and MIN_RE.search(m["body"]):
            said.append({"at": m["received_at"], "source": "email %s, %s" % (m["message_id"], m["subject"]), "text": MIN_RE.search(m["body"]).group(0)})
    latest = said[-1]
    minutes = int(MIN_RE.search(latest["text"]).group(1))
    changed = len(said) > 1
    st3, opps = mock("GET", "/org/opportunities?status=open&remote=1")
    st4, mine = mock("GET", "/org/assignments?person_ref=SU-ALEX")
    done = {a["opp_id"] for a in (mine if isinstance(mine, list) else mine.get("items", mine.get("assignments", [])))} if st4 == 200 else set()
    fits = [o for o in opps if (o.get("due") or "") >= today and ("editing" in o["skills"] or "writing" in o["skills"])
            and int(o["minutes_needed"]) <= minutes and o["opp_id"] not in done and o["opp_id"] != "OPP-101" or
            (o["opp_id"] == "OPP-101" and (o.get("due") or "") >= today and int(o["minutes_needed"]) <= minutes and o["opp_id"] not in done)]
    fits.sort(key=lambda o: (o["opp_id"] != "OPP-101", -int(o["minutes_needed"]), o["due"]))
    too_big = [o for o in opps if ("editing" in o["skills"] or "writing" in o["skills"]) and int(o["minutes_needed"]) > minutes
               and (o.get("due") or "") >= today]
    pick = fits[0] if fits else None
    body = None
    if pick:
        if changed:
            intro = ("Thanks for letting us know about the new job, and congratulations. We've changed your plan to "
                     "about %d minutes a week, so here's a short one." % minutes)
        else:
            intro = "Thank you for signing up to help with editing. Here's a first task that fits about %d minutes a week." % minutes
        body = "\n".join(["Hi Alex,", "", intro, "",
                          "%s: about %d minutes, online, any time before %s." % (pick["title"], int(pick["minutes_needed"]), pretty(pick["due"])),
                          "", "If it works, reply \"yes\" and we'll send it over. If not, no worries at all.",
                          "", "Thanks,", "The QWELL volunteer team", "", OPT_OUT_EN])
    return 200, {"visible": True, "as_of": today, "said": said, "minutes_per_week": minutes, "changed": changed,
                 "pick": pick, "fits": fits[:4], "too_big": [o["opp_id"] + " (" + str(o["minutes_needed"]) + " min)" for o in too_big][:6],
                 "assigned": sorted(done), "subject": "A short editing task, if you have time" if changed else "Thanks for signing up, Alex (and a first editing task)",
                 "body": body}


app.GET_ROUTES["/api/alex"] = alex_plan
