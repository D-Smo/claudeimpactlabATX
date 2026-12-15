# Submission: QWELL elevation dash

## 1. Team and track

- Team name: D-Smo (solo)
- Team members: D-Smo
- Track: Modern Organization Operations (track 1)
- How far you got: the full-brief digest for the Executive Director (where a person must step in, with counts that match `GET /org/activation`), first replies and next steps drafted per person, contact preferences honored per purpose. The minimum gift-notice demo (Juniper Circle, DEMO-017, CSV export, duplicate flag) is built separately in PR 1 of this repo (`python3 run.py`, port 8790).
- The QWELL user named in the brief: the Executive Director (Clayton Gibson), with the General Operations Lead.

**Summary.** The elevation dash shows Clayton what he must know and do today, sorted into HIGH (do today), MEDIUM (this week) and LOW (keep an eye on). Local checks read the volunteer data and find the stalls: unanswered emails, signups with no reply, duplicates, a business owner in the volunteer queue, access and language needs, unsigned agreements, a missed workspace invite, and paused preferences. Claude turns them into plain-language cards with one next step each, and code checks every card. From any card Clayton can ask Claude to dig deeper or draft a reply. A person approves every message, and nothing is ever sent.

## 2. The demo judges see by 8:00

- Starting point: the mock API (`python3 mock-api/server.py`) with the clock at `event_day` (2026-12-14). Endpoints used: `/org/signups`, `/org/activation`, `/org/onboarding/status`, `/org/opportunities`, `/test-inbox`, `/story/alex`, `/contact-preferences`, `/dashboard/goals/G04`, `/outbox`, `/clock`.
- Steps in the demo:
  1. Open http://127.0.0.1:8791. The headline, the volunteer counts (matching `/org/activation`) and goal G04 (27.8% against 50%) are at the top.
  2. HIGH cards first: Alex's four emails waiting up to 20 days, 9 signups with no reply for over 3 weeks, a workspace invite that never went out.
  3. Ask Claude on Alex's card: "Which open task fits best?" Claude looks up Alex and the open tasks with read-only tools and answers with a table.
  4. Draft reply: one reply to all four emails with a 15-minute task, sized to Alex's new availability. Approve it, and it's recorded in the outbox, not sent. Alex's card clears on the next refresh.
  5. Try a donation request to Alex: the draft is blocked ("asked QWELL on Dec 8 to stop sending donation requests") and offers program news instead.
  6. Jump the scenario clock: the briefing refreshes by itself.
- Planted cases handled: Alex's availability drop (AX-08) and paused appeals (AX-14); the SU-0009 / SU-0038 duplicate; SU-0044 business owner routed to the CRO; SU-0031 access need; SU-0047 Spanish signup; the six people never answered; SU-0022 and SU-0043 placed with no follow-up; SU-0045 missed workspace invite; agreements unsigned 12 days or more; Alex's survey mention kept unlinked.
- Scorer output: track 1 has no scorer. Counts are checked against `GET /org/activation`.
- What is simulated: sending (the mock outbox only records), time (the scenario clock) and all data.

## 3. How another volunteer runs it

- What they need: Python 3.10 or newer, `pip install "anthropic>=2"`, and an Anthropic API key (optional: without one the dash runs on the built-in rule cards).
- Setup from a fresh clone:
  ```bash
  git clone https://github.com/D-Smo/claudeimpactlabATX && cd claudeimpactlabATX
  python3 -m pip install --upgrade "anthropic>=2"
  python3 mock-api/server.py &            # mock GREATER API on :8787
  export ANTHROPIC_API_KEY="..."          # or: ant auth login
  python3 elevate/server.py               # dash on http://127.0.0.1:8791
  ```
- Where settings live: the models in env vars `ELEVATE_BRIEF_MODEL`, `ELEVATE_ASK_MODEL` and `ELEVATE_DRAFT_MODEL`; the prompts in `elevate/prompts/`; the skills (voice, guardrails, journey, severity rubric, plain language) in `elevate/skills/`; QWELL's house rules in plain words in `elevate/instructions.md`; the check thresholds in `elevate/signals.py`. The instructions and skills are safe to edit.
- Setup time: about 10 minutes.
- Fictional test cases: pick a day under "Scenario day". A passing run on Dec 14 shows Alex's unanswered emails as HIGH, the volunteer counts match `/org/activation`, and a donation-request draft to Alex is blocked.
- **How to pause it:** stop `elevate/server.py` (Ctrl-C). The dash never sends anything on its own. Drafts exist only until a person approves them, and approved ones are only recorded in the outbox, so there is nothing to un-send and nothing goes twice on restart.

## 4. What it costs after the free credits

- Example monthly volume: 20 briefings, 40 Ask Claude answers and 40 drafts.
- Models: Claude Opus 5.5 for the briefing (one call per data change, where judgment matters most); Claude Sonnet 5.5 for Ask Claude and drafts (interactive and cheaper).
- Tokens per run, measured tonight: briefing about 6,900 input and 4,900 output ($0.15); Ask answer about $0.035; draft about $0.01.
- AI cost per month: about $5 (estimate from measured runs). A briefing runs only when the data changes.
- Hosting and software: $0. It runs on a laptop with Python's standard library plus the Anthropic SDK.
- Volunteer minutes: about 10 minutes a day to read the briefing and approve drafts.
- With zero AI budget: the checks, the counts and the rule cards still work, with plain built-in wording, and template drafts for a person to edit.

## 5. Decisions that stay with a person

- Every outgoing message / General Operations Lead or Executive Director / a draft in QWELL's voice with the purpose, the opt-out line and the reason it fits.
- A message that may come from someone in crisis / a team member, at once / it never goes to Claude: a hand-off banner shows with 988, The Trevor Project, Trans Lifeline and 911.
- Routing a business owner to partnerships / CRO / a card naming the person and what they asked for.
- Merging duplicate signups / General Operations Lead / both references and why they match.
- Changing a volunteer's task after their time drops / General Operations Lead / open tasks that fit the new time.
- Anything Claude is unsure about / the card's owner / the card is marked low confidence with a follow-up question.

## 6. Owner and backup

- Proposed owner: General Operations Lead.
- Backup: Executive Director.
- January contact: GitHub `D-Smo`.
- Weekly: open the dash on Monday, work the HIGH cards, approve drafts, and edit `elevate/instructions.md` if the wording needs changing.

## 7. Portable export

- Format: JSON.
- Contents: every card with severity, problem, next step, owner role, person references, source and date, plus the volunteer counts and the outbox log.
- How: `curl -s http://127.0.0.1:8791/api/state > briefing.json`.
- Loading elsewhere: any spreadsheet or CRM import of JSON; person references join to `signups.csv`.
- Nothing lives only in a paid service.

## 8. The January measure

- Measure: share of signups completing a first task within seven days (goal G04), and unassigned signups.
- Collected from `/org/activation` and the onboarding status, which the dash already reads.
- Baseline: 27.8% (5 of 18) as of Nov 29 in the pack data. Staff time per signup (25 minutes, `baseline.json`) is an unverified planning estimate.
- Success after four weeks: G04 at or above 50%, and no signup waiting more than 2 days for a first reply.

## 9. Data and privacy

- Pack files and endpoints: those listed in section 2.
- Sent to Claude: person references (SU-0031), counts, dates, onboarding steps, open task details and redacted free text. Staying on the machine: names, emails, phone numbers and addresses. The page adds names beside references after Claude answers, and drafts use `{first_name}`, which is filled in locally.
- Contact preferences: checked per purpose before every draft. A paused purpose shows a blocked draft that offers the purposes still allowed (Alex: donation requests paused, program news kept). The mock outbox also refuses opted-out purposes.
- Research and survey data: not used. Alex's survey mention is only thanked, never linked.
- No answer-key file was read or put into a prompt.
- Before real data: review the redaction rules, the crisis screen and the hosting, and get a data-processing agreement for the API.

## 10. Repo

- Repo URL: https://github.com/D-Smo/claudeimpactlabATX
- MIT License in the root: yes
- Commit or tag to judge: `main` on D-Smo/claudeimpactlabATX (the elevation dash is in `elevate/`, the spec in `specs/`)
- Screenshots or video: to come
