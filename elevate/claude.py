"""Every Claude call the elevation dash makes, with its schema, checks and cost.

Three jobs, each on the cheapest model that does it well (override with env vars):
  brief  Claude Opus 5.5, effort medium: today's signals -> ranked HIGH/MEDIUM/LOW cards
  ask    Claude Sonnet 5.5, effort medium: "dig deeper" chat with read-only tools, answers as UI blocks
  draft  Claude Sonnet 5.5, effort low: one message in QWELL's voice for a person to review
"""
import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import List, Literal, Optional

from pydantic import BaseModel

import signals as S

HERE = Path(__file__).parent
MODELS = {
    "brief": os.environ.get("ELEVATE_BRIEF_MODEL", "claude-opus-5-5"),
    "ask": os.environ.get("ELEVATE_ASK_MODEL", "claude-sonnet-5-5"),
    "draft": os.environ.get("ELEVATE_DRAFT_MODEL", "claude-sonnet-5-5"),
}
EFFORT = {"brief": "medium", "ask": "medium", "draft": "low"}
PRICE = {  # USD per million tokens: input, output, cache read, cache write (5 min)
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SEVERITY = ["LOW", "MEDIUM", "HIGH"]
PURPOSES = ["volunteer_asks", "program_updates", "event_invites", "fundraising_appeals", "direct_reply"]

# ---------------------------------------------------------------- output schemas

class Action(BaseModel):
    kind: Literal["draft_message", "ask_claude", "assign_owner", "open_data"]
    label: str
    purpose: Optional[Literal["volunteer_asks", "program_updates", "event_invites", "fundraising_appeals", "direct_reply"]]
    person_ref: Optional[str]
    owner_role: Optional[str]


class Card(BaseModel):
    severity: Literal["HIGH", "MEDIUM", "LOW"]
    severity_change_reason: Optional[str]
    title: str
    what_this_means: str
    problem: str
    why_it_matters: str
    fix: str
    guidance: List[str]
    actions: List[Action]
    follow_ups: List[str]
    handled_by: Literal["person", "claude"]
    confidence: Literal["high", "medium", "low"]
    signal_ids: List[str]


class Briefing(BaseModel):
    headline: str
    cards: List[Card]
    handled: List[str]


class Block(BaseModel):
    type: Literal["text", "stat", "table", "people", "steps"]
    text: Optional[str]
    label: Optional[str]
    value: Optional[str]
    of: Optional[str]
    definition: Optional[str]
    as_of: Optional[str]
    columns: Optional[List[str]]
    rows: Optional[List[List[str]]]
    people: Optional[List["PersonNote"]]
    steps: Optional[List[str]]


class PersonNote(BaseModel):
    person_ref: str
    note: str


Block.model_rebuild()


class Answer(BaseModel):
    blocks: List[Block]
    follow_ups: List[str]
    suggested_action: Optional[Action]


class Draft(BaseModel):
    subject: str
    body: str
    reason: str

# ---------------------------------------------------------------- client, prompts, cost

_client = None
_lock = threading.Lock()
LEDGER = {"calls": 0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "usd": 0.0, "by_job": {}}


def client():
    """An Anthropic client, or None when no credentials are set (the dash then runs without Claude)."""
    global _client
    if _client is None:
        if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                or os.environ.get("ANTHROPIC_PROFILE") or Path.home().joinpath(".config/anthropic").exists()):
            return None
        try:
            import anthropic
            _client = anthropic.Anthropic()
        except Exception:
            return None
    return _client


def available():
    return client() is not None


def system_blocks(job):
    """Stable text first so it caches: the job's prompt, then skills, then custom instructions."""
    skills = "\n\n".join(f'<skill name="{p.stem}">\n{p.read_text().strip()}\n</skill>'
                         for p in sorted((HERE / "skills").glob("*.md")))
    instructions = (HERE / "instructions.md").read_text().strip()
    return [
        {"type": "text", "text": (HERE / "prompts" / f"{job}.md").read_text().strip()},
        {"type": "text", "text": f"<skills>\n{skills}\n</skills>\n\n<custom_instructions>\n{instructions}\n</custom_instructions>",
         "cache_control": {"type": "ephemeral"}},
    ]


def record(job, model, usage):
    p = PRICE.get(model, PRICE["claude-opus-5-5"])
    inp = usage.input_tokens or 0
    out = usage.output_tokens or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
    usd = (inp * p[0] + out * p[1] + cr * p[2] + cw * p[3]) / 1e6
    with _lock:
        LEDGER["calls"] += 1
        for k, v in (("input", inp), ("output", out), ("cache_read", cr), ("cache_write", cw)):
            LEDGER[k] += v
        LEDGER["usd"] += usd
        j = LEDGER["by_job"].setdefault(job, {"model": model, "calls": 0, "usd": 0.0})
        j["calls"] += 1
        j["usd"] += usd
    return {"model": model, "input": inp, "output": out, "cache_read": cr, "cache_write": cw, "usd": round(usd, 4)}


def call(job, messages, output_format, tools=None, max_tokens=16000):
    kwargs = dict(model=MODELS[job], max_tokens=max_tokens, system=system_blocks(job), messages=messages,
                  output_config={"effort": EFFORT[job]}, output_format=output_format)
    if tools:
        kwargs["tools"] = tools
    if not MODELS[job].startswith("claude-haiku"):
        # If Claude declines, the API retries on a fallback model in the same call.
        kwargs.update(betas=[FALLBACK_BETA], fallbacks="default")
    resp = client().beta.messages.parse(**kwargs)
    return resp, record(job, MODELS[job], resp.usage)

# ---------------------------------------------------------------- brief

def numbers(text):
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")}


def fallback_card(sig, note=None):
    acts = [{"kind": "ask_claude", "label": "Ask Claude", "purpose": None, "person_ref": None, "owner_role": None}]
    if sig.get("message_purpose") and len(sig["person_refs"]) == 1:
        acts.insert(0, {"kind": "draft_message", "label": "Draft a reply" if sig["message_purpose"] == "direct_reply" else "Draft message",
                        "purpose": sig["message_purpose"], "person_ref": sig["person_refs"][0], "owner_role": sig["owner_role"]})
    return {"severity": sig["default_severity"], "severity_change_reason": None, "title": sig["title"],
            "what_this_means": sig.get("what_this_means", ""), "problem": sig["problem"], "why_it_matters": "", "fix": sig["fix"], "guidance": [note] if note else [],
            "actions": acts, "follow_ups": [], "handled_by": "person", "confidence": "high",
            "signal_ids": [sig["signal_id"]], "source": "rules"}


def check_card(card, sig_by_id, people):
    """Code's checks on one Claude card. Returns (card, problems)."""
    problems = []
    sigs = [sig_by_id[i] for i in card["signal_ids"] if i in sig_by_id]
    if not sigs:
        return card, ["cites no known signal"]
    allowed = numbers(json.dumps(sigs)) | numbers(json.dumps([s["as_of"] for s in sigs]))
    text = " ".join([card["title"], card["what_this_means"], card["problem"], card["why_it_matters"], card["fix"]] + card["guidance"])
    stray = sorted(n for n in numbers(text) if n not in allowed and n not in {"1", "2", "3", "5", "7", "15", "30"})
    if stray:
        problems.append("numbers not in the data: " + ", ".join(stray))
    names = {people[r]["first_name"] for s in sigs for r in s["person_refs"] if r in people} | \
            {people[r]["last_name"] for s in sigs for r in s["person_refs"] if r in people}
    if any(re.search(rf"\b{re.escape(n)}\b", text) for n in names if len(n) > 2):
        problems.append("names a person")
    # Severity: at most one level below the default, never below a floor.
    default = max(SEVERITY.index(s["default_severity"]) for s in sigs)
    floor = max([SEVERITY.index(s["floor"]) for s in sigs if s.get("floor")] or [0])
    got = SEVERITY.index(card["severity"])
    fixed = max(got, default - 1, floor)
    if fixed != got:
        card["severity"] = SEVERITY[fixed]
        card["severity_change_reason"] = f"Kept at {SEVERITY[fixed]} by QWELL's rules (floor or one-level limit)."
    # A draft must use a purpose the person hasn't paused.
    for a in card["actions"]:
        if a["kind"] == "draft_message" and a.get("person_ref") in people:
            prefs = people[a["person_ref"]].get("preferences", {}).get("purposes", {})
            if prefs.get(a.get("purpose"), {}).get("status") in ("paused", "opted_out"):
                a["purpose"] = "program_updates" if a["purpose"] == "fundraising_appeals" else "direct_reply"
    return card, problems


def brief(signals, people, today, changes):
    """Ask Claude for the briefing, then check it. Falls back to rule cards for anything that fails."""
    sig_by_id = {s["signal_id"]: s for s in signals}
    to_claude = [{k: v for k, v in s.items()} for s in signals]
    user = (f"<today>{today}</today>\n<changes_since_last_refresh>{json.dumps(changes, sort_keys=True)}</changes_since_last_refresh>\n"
            f"<signals>\n{json.dumps(to_claude, indent=1, sort_keys=True)}\n</signals>")
    resp, cost = call("brief", [{"role": "user", "content": user}], Briefing)
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"Claude didn't return a briefing (stop_reason {resp.stop_reason})")
    out = resp.parsed_output.model_dump()
    cards, covered = [], set()
    for c in out["cards"]:
        c, problems = check_card(c, sig_by_id, people)
        if problems:
            for sid in c["signal_ids"]:
                if sid in sig_by_id and sid not in covered:
                    cards.append(fallback_card(sig_by_id[sid], "Claude's summary failed a check (" + "; ".join(problems) + "), so this shows the rule's own text."))
                    covered.add(sid)
            continue
        c["source"] = "claude"
        cards.append(c)
        covered |= set(c["signal_ids"])
    for sid, s in sig_by_id.items():
        if sid not in covered:
            cards.append(fallback_card(s))
    out["cards"] = cards
    out["cost"] = cost
    return out


def rules_brief(signals):
    cards = [fallback_card(s) for s in signals]
    high = sum(c["severity"] == "HIGH" for c in cards)
    return {"headline": f"{high} thing{'s' if high != 1 else ''} need{'' if high != 1 else 's'} someone today.",
            "cards": cards, "handled": [], "cost": None}

# ---------------------------------------------------------------- ask (dig deeper)

TOOLS = [
    {"name": "get_person", "description": "One person's signup answers (redacted, in their words), onboarding steps, activation status and which contact purposes they allow. Use it before suggesting a task or message for someone.",
     "strict": True, "input_schema": {"type": "object", "additionalProperties": False, "required": ["person_ref"],
                                      "properties": {"person_ref": {"type": "string", "description": "e.g. SU-0031 or SU-ALEX"}}}},
    {"name": "find_open_tasks", "description": "Open volunteer opportunities as of today, filtered by remote work and time needed.",
     "strict": True, "input_schema": {"type": "object", "additionalProperties": False, "required": ["remote_only", "max_minutes"],
                                      "properties": {"remote_only": {"type": "boolean"},
                                                     "max_minutes": {"type": ["integer", "null"], "description": "Longest task in minutes, or null for any"}}}},
    {"name": "people_at_step", "description": "People whose onboarding is stuck at one step, with days waiting. Steps: welcome_reply, agreement_signed, workspace_invite, first_task_offered, first_task_done, checkin.",
     "strict": True, "input_schema": {"type": "object", "additionalProperties": False, "required": ["step"],
                                      "properties": {"step": {"type": "string"}}}},
    {"name": "activation_counts", "description": "Counts of active, inactive, never-activated, paused and withdrawn people as of a date (default today), with the rule used.",
     "strict": True, "input_schema": {"type": "object", "additionalProperties": False, "required": ["as_of"],
                                      "properties": {"as_of": {"type": ["string", "null"], "description": "YYYY-MM-DD or null for today"}}}},
]


def run_tool(name, args, people):
    names = [p["first_name"] for p in people.values()] + [p["last_name"] for p in people.values()]
    if name == "get_person":
        ref = args["person_ref"]
        signups = {s["signup_id"]: s for s in S.get("/org/signups")}
        s = signups.get(ref)
        onb = next((o for o in S.get("/org/onboarding/status") if o["person_ref"] == ref), None)
        act = next((a for a in S.get("/org/activation")["items"] if a["person_ref"] == ref), None)
        if not (s or onb or act):
            return {"error": f"no person {ref} as of today"}
        out = {"person_ref": ref, "onboarding": onb, "activation": act}
        if s:
            out["signup"] = {k: S.redact(s.get(k), names) for k in ("how_to_help", "skills_free_text", "availability_free_text",
                                                                  "interests_free_text", "notes", "preferred_contact", "ok_to_contact_for", "status")}
            out["signup"]["submitted_on"] = s["submitted_at"][:10]
            prefs = S.lookup_preferences(s["email"])
            out["contact_purposes"] = {k: v["status"] for k, v in prefs["purposes"].items()}
            out["do_not_contact"] = prefs["do_not_contact"]
        return out
    if name == "find_open_tasks":
        q = "/org/opportunities?status=open" + ("&remote=1" if args["remote_only"] else "") + \
            (f"&max_minutes={args['max_minutes']}" if args.get("max_minutes") else "")
        return [{k: o[k] for k in ("opp_id", "title", "minutes_needed", "remote_ok", "skills", "schedule", "due", "owner_role")} for o in S.get(q)]
    if name == "people_at_step":
        return [{k: o[k] for k in ("person_ref", "signed_up", "stuck_at", "stuck_for_days", "stuck_note", "lead_touches")}
                for o in S.get("/org/onboarding/status?stuck_at=" + args["step"])]
    if name == "activation_counts":
        d = S.get("/org/activation" + (f"?as_of={args['as_of']}" if args.get("as_of") else ""))
        return {"as_of": d["as_of"], "counts": d["counts"], "rule": d["rule"]}
    return {"error": f"unknown tool {name}"}


def ask(card, card_signals, question, history, people):
    """history: earlier turns as [{"q": ..., "a": Answer dict}]."""
    seed = (f"<card>\n{json.dumps(card, indent=1)}\n</card>\n<signals>\n{json.dumps(card_signals, indent=1, sort_keys=True)}\n</signals>")
    messages = [{"role": "user", "content": seed + "\n\nQuestion: " + (history[0]["q"] if history else question)}]
    for i, turn in enumerate(history):
        messages.append({"role": "assistant", "content": json.dumps(turn["a"])})
        messages.append({"role": "user", "content": history[i + 1]["q"] if i + 1 < len(history) else question})
    costs = []
    for _ in range(6):
        resp, cost = call("ask", messages, Answer, tools=TOOLS)
        costs.append(cost)
        if resp.stop_reason != "tool_use":
            break
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                try:
                    out = run_tool(b.name, b.input, people)
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out)[:20000]})
                except Exception as e:
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": f"error: {e}", "is_error": True})
        messages.append({"role": "user", "content": results})
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"Claude didn't return an answer (stop_reason {resp.stop_reason})")
    tools_used = [b.name for m in messages if m["role"] == "assistant" and not isinstance(m["content"], str)
                  for b in m["content"] if getattr(b, "type", "") == "tool_use"]
    return {"answer": resp.parsed_output.model_dump(), "tools_used": tools_used,
            "cost": {"usd": round(sum(c["usd"] for c in costs), 4), "calls": len(costs), "model": MODELS["ask"]}}

# ---------------------------------------------------------------- draft

OPT_OUT = {
    "volunteer_asks": 'From QWELL Community Foundation. Reply "pause" and we won\'t ask you to volunteer until you say so.',
    "program_updates": 'From QWELL Community Foundation. Reply "stop updates" and we won\'t send program news.',
    "event_invites": 'From QWELL Community Foundation. Reply "no invites" and we won\'t send event invitations.',
    "fundraising_appeals": 'From QWELL Community Foundation. Reply "stop" and we won\'t email you about giving again.',
    "direct_reply": 'From QWELL Community Foundation. Reply "stop" any time and we\'ll stop writing.',
}


def draft(card, card_signals, person_ref, purpose, context):
    payload = {"purpose": purpose, "channel": "email", "person_ref": person_ref, "card": {k: card.get(k) for k in ("title", "problem", "fix")},
               "their_words_redacted": context.get("their_words"), "open_tasks": context.get("tasks"),
               "what_ask_claude_recommended": context.get("ask_claude_said")}
    resp, cost = call("draft", [{"role": "user", "content": f"<request>\n{json.dumps(payload, indent=1)}\n</request>"}], Draft, max_tokens=8000)
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"Claude didn't return a draft (stop_reason {resp.stop_reason})")
    d = resp.parsed_output.model_dump()
    d["cost"] = cost
    return d


def signals_hash(signals):
    return hashlib.sha256(S.fingerprint(signals).encode()).hexdigest()[:16]
