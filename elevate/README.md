# QWELL elevation dash (track 1)

What Executive Director Clayton Gibson needs to know and do **today**, sorted into HIGH (do today), MEDIUM (this week) and LOW (keep an eye on). It refreshes by itself whenever the data changes. Every card says what the problem is, how to fix it and who owns it, with buttons to draft a message, ask Claude, or mark it done.

All data is synthetic and comes from the pack's mock GREATER API. Nothing is ever sent: approved drafts go to the mock outbox, which records them and delivers nothing.

## Run it

Use two Terminal windows, both in the repo folder.

```bash
# Window 1: the mock API
python3 mock-api/server.py

# Window 2: the dash (Python 3.10+)
python3 -m pip install --upgrade "anthropic>=2"
export ANTHROPIC_API_KEY="..."      # or run: ant auth login
python3 elevate/server.py
```

Open http://127.0.0.1:8791. To follow Alex's story, pick a day from **Scenario day**, for example `2026-12-14 · Monday of the Impact Lab`. Without a key the dash still runs and shows the rule cards. Claude's briefing, Ask Claude and drafts switch on when a key is set.

## How it works

1. **Local checks** (`signals.py`) read the mock API as of the scenario clock and find what needs attention: unanswered emails, signups with no first reply, duplicate signups, a business owner in the volunteer queue, access, language and remote-only needs, offers with no follow-up, unsigned agreements, a missed workspace invite, paused contact preferences, goal G04, and openings closing soon. Code does all the counting.
2. **Privacy gate.** Claude sees people only as references (SU-0031). Names, emails and phones stay on this machine, and free text is redacted first. A message that may come from someone in crisis is never sent to Claude: it shows as a hand-off banner with the crisis resources.
3. **Briefing** (`claude.py`, Claude Opus 5.5, effort medium). One structured-output call turns the signals into cards. Code then checks every card. Every number must appear in the data, no names are allowed, a severity can drop by at most one level and never below its floor, and no draft may go to a purpose the person paused. A card that fails is replaced by the rule's own text, with a note saying why.
4. **Ask Claude** (Claude Sonnet 5.5). A side panel chat for one card. Claude can call four read-only tools (`get_person`, `find_open_tasks`, `people_at_step`, `activation_counts`). It answers in **UI blocks** (text, stat, table, people, steps), and the page draws each block with a design-system component. Every answer offers follow-up questions and can suggest one action.
5. **Drafts** (Claude Sonnet 5.5, effort low). Contact preferences are checked first. A paused purpose shows a blocked draft that offers the purposes still allowed. Claude writes `{first_name}`, and the name is filled in on this machine. QWELL's opt-out line is added for each purpose. A person edits the draft and approves it, and only then is it recorded in `POST /outbox`. Replying to an email clears that card on the next refresh.

## Where the prompting lives

- `prompts/brief.md`, `prompts/ask.md` and `prompts/draft.md`: system prompts written in the prompt-rewriter structure (Goal, Context, Inputs, Output format, Constraints, with the `<output_verbosity_spec>`, `<design_and_scope_constraints>` and `<uncertainty_and_ambiguity>` blocks).
- `skills/*.md`: reusable skills loaded into every call: QWELL's voice, the guardrails, how the volunteer journey works, and the severity rubric.
- `instructions.md`: QWELL's custom instructions in plain words. Edit them without touching code.
- The prompt, then the skills and instructions, come first in every request and carry a cache breakpoint, so repeat calls read them from cache. The day's data goes last.
- Every call uses structured outputs (Pydantic schemas in `claude.py`), adaptive thinking with an explicit `effort`, server-side refusal fallbacks, no prefill and no `temperature`.

## Cost

The footer shows the calls, tokens and dollars for the session. Prices per million input/output tokens: Opus 5.5 $4/$20, Sonnet 5.5 $2/$10. A briefing happens only when the signals change (the result is kept by a hash of the signals). Change models with `ELEVATE_BRIEF_MODEL`, `ELEVATE_ASK_MODEL` and `ELEVATE_DRAFT_MODEL`.

The full design is in `specs/claude-priority-dashboard.md`.
