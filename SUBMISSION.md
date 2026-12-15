# Submission: QWELL Ops Desk

## 1. Team and track

- Team name: _(fill in)_
- Team members: D-Smo
- Track: Modern Organization Operations
- How far you got: the full minimum demo, plus Alex's first task and the plan change after email AX-08 (15 minutes a week), (gift notice to verified record, CSV export with thank-you, duplicate hold), plus volunteer triage with approvable replies and first tasks, the test-inbox gift flow with Alex's duplicate, and the Executive Director's digest.
- The QWELL user named in the brief: the General Operations Lead (daily use) and the Executive Director, Clayton Gibson (the digest).

**Summary.** The QWELL Ops Desk is a small local web app. A volunteer pastes a gift notice, or pulls notices from the GREATER test inbox, and checks the extracted record beside the original text. On approval, the desk adds a short thank-you to a CSV export, and repeat notices are held instead of counted twice. For volunteers, it puts the unanswered signups first. For each one it drafts a reply with a first task that fits the person's own words about skills, time and access, and it checks consent first. A person approves each reply, and the approved task is recorded in GREATER's assignments. The Executive Director gets one page with the pipeline counts, the quiet stalls and each decision that needs a person, with an owner.

## 2. The demo judges see by 8:00

- Starting point: `python run.py`, then **Reset demo** (`POST /clock/reset`), so the clock starts at 2026-11-02 09:00 CT. Files: `data/org-ops/volunteer-journey/*`, `data/org-ops/team.json`, `data/fundraising/track2/platform-exports/actblue_charities_export.csv`. Endpoints: `/clock`, `/clock/advance`, `/clock/reset`, `/test-inbox`, `/contact-preferences`, `/org/signups`, `/org/opportunities`, `/org/activation`, `/org/onboarding/status`, `/org/assignments`, `/outbox`.
- Steps in the demo: see `DEMO.md`. In short: (1) paste the Juniper Circle notice, approve it, export it, paste it again and see the duplicate held with the total still $250; (2) jump to Dec 14, pull the test inbox, and see Alex's Dec 1 gift caught twice in the export and the appeal pause respected; (3) approve volunteer replies and tasks; (4) read Clayton's digest.
- Planted cases handled: Juniper Circle repeat; Alex's `DEMO-AX-1201` twice in the ActBlue export; Alex's appeals pause, where the thank-you has no ask; SU-0009/SU-0038 merged into one reply; SU-0023 paused, so no draft and the API refuses the assignment; SU-0024's request for no donation emails, flagged against the donor record; SU-0044 routed to the CRO; SU-0031 offered remote only until a step-free site is confirmed; SU-0047 answered in Spanish by text; SU-0042 remote, 15 to 30 minutes; a crisis screen that hands off to a person with the GUARDRAILS resources; and in the digest, the six Sept/Oct unanswered signups, SU-0022 and SU-0043, SU-0045's missing invite and the agreements unsigned 12+ days.
- Scorer output: Track 1 has no scorer. The digest counts are read from `GET /org/activation?as_of=2026-12-13` (14 / 2 / 65 / 1 / 2), and the median of 11 days across 16 people matches `baseline.json`.
- What is simulated: sending (the mock outbox records and never delivers), time (the scenario clock), and the gift and signup feeds (the mock API and the pack's CSVs).

## 3. How another volunteer runs it

- What they need: Python 3.9 or newer. No packages, accounts or API key.
- Setup from a fresh clone:
  ```
  git clone <this repo>
  cd claudeimpactlabATX
  python run.py
  ```
- Where settings live: message templates and the opt-out lines are in `app/app.py` (`thank_you`, `OPT_OUT_LINE`) and `app/volunteers.py` (`draft_en`, `draft_es`, `OPT_OUT_EN/ES`). Task-matching keywords are in `SKILL_WORDS` and `INTEREST_PROGRAMS`, and the crisis words are in `CRISIS_RE`. Leads may change the wording and keywords. Leave the opt-out lines and the crisis hand-off in place.
- How long setup takes: about 5 minutes.
- Fictional test cases: follow `DEMO.md`. A passing run shows an export total of $250.00 with one thank-you after step 1, an export total of $300.00 after step 2 ($50.00 of it from Alex) with one held line, outbox IDs `OB-000n` on approval with SU-0023 refused, and digest counts of 14 / 2 / 65 / 1 / 2.
- **How to pause it:** create an empty file named `PAUSED` in the repo root. Every approval then returns "paused", and drafts stay drafts, so nothing reaches the outbox or assignments. Delete the file to resume. Already-approved items show as approved, and the API refuses a repeated assignment (409), so nothing goes twice.

## 4. What it costs after the free credits

- Example monthly volume: 40 signups and 60 gift notices.
- Model: none. Notices and signups have a predictable shape, so rules and templates do the job, and a person approves every result. Adding Claude Haiku 5.5 later to polish drafts would cost about 1,000 input and 300 output tokens per draft, around $0.0003, so 100 drafts a month would be about $0.03. That's an estimate, not measured.
- Tokens per run, measured: 0 input and 0 output. The UI shows "0 tokens · $0.00" on each screen.
- AI cost per month: $0.
- Hosting and software per month: $0. It runs on a laptop.
- Volunteer minutes per month: about 1 minute to check and approve each gift and 2 minutes per signup reply, so roughly 140 minutes a month at this volume. That's an estimate, to be measured in January.
- What still works if the AI budget is zero: everything.

## 5. Decisions that stay with a person

- Approving every gift record / a volunteer or the CFO / the extracted fields beside the highlighted original, with duplicate flags.
- Whether a held duplicate is really a separate gift / CFO / the matching record and why it matched.
- Sending each volunteer reply / Ops Lead / a draft, a suggested task with a reason, alternatives and the consent check.
- A possible crisis / any team member, right away / a hand-off with the 988, Trevor Project, Trans Lifeline and 911 resources. No draft is made.
- Partnership inquiries (SU-0044) / CRO / routed with the person's own words, and no volunteer reply.
- Accessibility (SU-0031) / Ops Lead / remote tasks offered, plus a request to confirm the step-free site.
- Spanish replies (SU-0047) / a Spanish-speaking reviewer named by the CEO / a Spanish draft.
- Fixing a donor record that disagrees with the person's own words (SU-0024) / CRO / a flag on the card and in the digest.
- Anything the desk isn't sure about, such as no task fitting or missing consent / Ops Lead / a held card with no draft.
- Donors who want to discuss a large gift, reporters, data requests, complaints and scams aren't handled by the desk. They stay in QWELL's normal inbox, with a person.

## 6. Owner and backup

- Proposed owner: General Operations Lead.
- Backup: Executive Director.
- Who answers questions in January: GitHub `D-Smo`.
- Weekly work: Monday, open the digest and assign each decision. Daily, approve the reply drafts and gift records, then export the CSV.

## 7. Portable export

- Format: CSV.
- Contents: gift ID, gift date, donor label, amount, recurring, the donor's stated purpose, source reference, source, approval time and the thank-you draft. No contact details.
- How to produce it: the **Export approved CSV** button (`GET /api/gifts/export.csv`).
- How to load it: open it in any spreadsheet, or import it into a CRM as a gifts table.
- Anything locked in a paid service: nothing.

## 8. The January measure

- Measure: the share of signups completing a first task within seven days, unassigned signups, and lead touches per signup.
- How it's collected: from the same `onboarding_status` and `activation` data the digest reads. No extra entry.
- Baseline: 5 of 77 (6.5%) completed a first task within 7 days, 48 signups were unassigned, and the median was 11 days to a first task (`baseline.json`). The 25 minutes per signup by hand is an unverified planning estimate.
- Success after four weeks: every new signup gets a reply within 2 days, the 7-day first-task share is above 30%, and there are no unanswered signups older than 7 days.

## 9. Data and privacy

- Pack files and endpoints: listed in section 2.
- Fields sent to Claude: none. Nothing leaves the machine.
- Contact preferences: each draft checks `GET /contact-preferences` and the signup form, per purpose. Volunteer replies use the `volunteer_asks` purpose and are refused for paused people. Alex's paused fundraising appeals block any appeal, and the gift thank-you contains no ask. The outbox also refuses do-not-contact and paused purposes, and the desk shows that refusal.
- Research and survey data: not used. Alex is never linked to a survey response.
- Answer keys: no file under any `answer-keys/` folder was read or put into a prompt.
- Before real data: review the contact-detail redaction, store approvals somewhere durable (today they're in memory), connect a real sender only behind the same approval step, and have a Spanish speaker review the Spanish templates.

## 10. Repo

- Repo URL: https://github.com/D-Smo/claudeimpactlabATX
- MIT License in the repo's root: yes (`LICENSE`).
- Commit or tag to judge: the latest commit on the submitted branch.
- Screenshots or a short video: none.
