# Spec: Claude priority briefing on every data refresh

Status: draft for review · Owner: D-Smo · Written 2026-12-14

## 1. Goal

Every time QWELL's data refreshes, the dashboard shows what needs attention, sorted into **HIGH**, **MEDIUM** and **LOW**. Each item says what the problem is and how to solve it, gives guidance, and offers buttons to act on it or dig deeper with Claude.

The same flow works for every priority level. Only the severity, the order and how prominent the card is change.

What done looks like:

1. A refresh (a live drop, a scenario-clock jump or a changed file) produces a new briefing within about a minute, without anyone pressing a button.
2. Every card cites the data it came from, with its period, its date and its denominator. Code checks every number before the card is shown.
3. Nothing identifying, withheld or answer-key related ever reaches the model.
4. A person approves every outgoing message and makes every decision about people, money, the press and research releases.

## 2. How it works

```
 data refresh ──► 1. load + detect (Python, local) ──► 2. privacy gate (local)
                                                            │
                         signals.json (aggregates only) ◄───┘
                                     │
                          3. Claude brief (one call) ──► 4. verify (local) ──► 5. dashboard
                                                                                  │
                                       6. "Dig deeper" chat with read-only tools ◄┘
                                       7. Actions: draft to /outbox, task, open data
```

1. **Detect locally.** Python reads the files and mock API and runs fixed checks ("detectors", section 4). Each check that fires becomes a *signal*: a small JSON object with an ID, the numbers involved, their period and source, and a suggested severity. Code does the counting and the arithmetic. Claude never computes a rate from raw rows.
2. **Privacy gate.** A local filter drops or redacts every field marked `local-only` or `never` in section 3, and applies the release rules (min cell, approved audiences). Only the filtered signals go on.
3. **Brief.** One structured-output call turns the signals into cards: it merges related signals, writes the problem and the fix, and orders them. It can propose a different severity, with a reason, inside the limits in section 5.
4. **Verify.** Code checks that every number in every card appears in the cited signals, that every `signal_id` exists, and that floors were respected (a crisis signal stays HIGH). A card that fails is shown as the raw signal with a "Claude's summary failed a check" note, never dropped silently.
5. **Show.** The dashboard renders the three lanes and marks each card New, Escalated, Unchanged or Resolved against the last refresh.
6. **Dig deeper.** A side panel opens a chat seeded with that card and its signals. Claude can call read-only tools against the mock API to look further.
7. **Act.** Buttons create drafts in `POST /outbox` (never sent, and refused for opted-out contacts), create a task, or open the underlying view. Nothing leaves without a person's click.

The brief is cached by a hash of `signals.json`. If a refresh doesn't change any signal, no new call is made.

## 3. Parameter catalog: what in this repo can go to Claude

Every data source in the repo, grouped by area. The **Send** column is the rule the privacy gate enforces:

- `yes`: may be sent as is (aggregates, definitions, public directory info).
- `aggregate`: send counts, rates and IDs that code computed, never the rows.
- `redact`: free text that goes through local redaction (names, emails, phones, addresses, handles) first.
- `local-only`: used by detectors on this machine, never sent.
- `never`: not read by this feature at all.

IDs (`donor_id`, `volunteer_id`, `person_ref`, `place_id`, `sponsor_id`) may be sent as references so cards can link back. Names, emails and phones go only to the UI, which looks them up locally after Claude answers.

### 3.1 Impact dashboard (`data/impact/dashboard/`, `/dashboard/*`)

| Source | Fields | Send | Notes |
|---|---|---|---|
| `weekly_operating_totals.csv` · `/dashboard/weekly` | week_start, week_end, provenance, new_members, total_members, members_active_7d, vouches, places_added, redemptions_used, points_earned, points_redeemed, quest_steps_completed, volunteer_hours, volunteer_shifts, volunteer_shifts_checked_in, volunteers_with_shift, events_held, event_headcount, donations_usd, gifts_count, donors_giving, recurring_gifts_usd, one_time_gifts_usd, gifts_usd_card, gifts_usd_ach, gifts_usd_check, gifts_usd_cash | yes | Send the latest week, the prior week and a 4-week sum, not all 52 rows. Keep `provenance`: simulated weeks must be labelled. |
| `channel_reach_weekly.csv` · `/dashboard/channels` | week_start, channel, audience_size, gained, lost, engagements, posts_or_sends, opens_or_visits | aggregate | Send each channel's net change over 4 and 13 weeks. |
| `service_requests_weekly.csv` · `/dashboard/service-requests` | week_start, week_end, program_id, requests_received, requests_fulfilled, fulfillment_rate, rate_display, unique_requesters, notes | aggregate | Code computes the multi-week rate as total fulfilled ÷ total received, never an average of weekly rates. A zero-request week is "No requests". |
| `volunteer_activity_weekly.csv` · `/dashboard/volunteer-activity` | week_start, week_end, roster, new_signups, active, inactive, never_activated, no_shift_on_file, signups_activated_7d, activation_complete | yes | |
| `goals.csv` · `/dashboard/goals` | goal_id, objective, metric_key, target, unit, period, owner_role, current, status, as_of, status_rule | yes | The main source of goal signals. Diff `status` against the last refresh. |
| `metric_dictionary.csv` · `/dashboard/metrics` | metric_key, definition, numerator, denominator, unit, source_file, source_column, derived_from, refresh, caveats | yes | Stable. Goes in the cached system block (section 7.3). |
| `release_labels.csv` · `/dashboard/release-labels` | metric_key, audiences, min_cell, min_cell_applies_to, approval_status, approved_by_role, notes | yes | Stable and cached. The gate also uses it to decide what an external view may show. |
| `survey_aggregates.csv` · `/dashboard/survey-aggregates` | period, period_start, period_end, area, area_zips, segment, measure, n, value, unit, released, reason, data_status | aggregate | Only rows with `released` true, and only for the leadership view. A withheld cell is sent as "withheld", never with its n or value, and never with the totals that would let it be worked out. |
| `population_reach.csv` · `/dashboard/population` | area, area_zips, estimated_lgbtqia_adults, members, served_by_program, pct_reached, as_of, note | yes | |
| `live-drop/drop.json` · `POST /dashboard/live-drop` | week_start, week_end, files, unchanged, source_freshness, goal_status_changes, giving_tuesday | yes | The refresh trigger. `source_freshness` feeds the stale-data detector. |
| `answer-keys/` | everything | never | Only the scorers read answer keys. |

### 3.2 App and partner impact (`data/impact/`, `/impact/*`)

| Source | Fields | Send | Notes |
|---|---|---|---|
| `org_metrics_daily.csv` · `/impact/org/daily` | date, new_members, total_members, members_active_7d, vouches, places_added, redemptions_used, points_earned, points_redeemed, quest_steps_completed, volunteer_hours, donations_usd, events_held | aggregate | 7- and 28-day sums. |
| `events.csv` | event_id, date, type, neighborhood, headcount, volunteers, sponsor_ids, partner_place_id | aggregate | Events by neighborhood, used to spot areas with members but no events. |
| `partner_monthly.csv` · `/impact/places/{id}/monthly` | place_id, place_name, month, redemptions_used, check_ins, points_redeemed, active_rewards, suppressed_fields | aggregate | Respect `suppressed_fields`: a count of 1 to 4 stays withheld. |
| `sponsor_monthly.csv` · `/impact/sponsors/{id}/monthly` | sponsor_id, month, newsletter_sends_with_mention, newsletter_opens, newsletter_clicks_to_sponsor, website_sponsor_page_views, sponsored_events, sponsored_event_headcount, funded_rewards_redeemed, suppressed_fields | aggregate | Same suppression rule. |
| `sponsor_funded_rewards.csv` | reward_id, sponsor_id | yes | |
| `place_vouch_stats.json` · `/places/{id}/stats` | place_id, place_name, snapshot_date, vouch_count, recommend_yes/meh/no_pct, impact_avg, inclusivity_avg, integrity_avg, sub_avgs, distributions, welcome_signal_counts, trend | aggregate | Ratings are hidden under 5 vouches. The gate drops them. |

### 3.3 Fundraising (`data/fundraising/`, `/fundraising/*`)

| Source | Fields | Send | Notes |
|---|---|---|---|
| `donors.csv` | donor_id, first_name, last_name, email, zip, donor_type, first_gift_date, last_gift_date, gift_count, total_given_usd, largest_gift_usd, recurring_monthly_usd, preferred_channel, email_opt_in, do_not_contact, also_volunteers, source, notes | aggregate | Send donor_id, donor_type and the gift numbers. Names, email and zip are local-only. `notes` is redact. |
| `gifts.csv` | gift_id, donor_id, date, amount_usd, campaign, method, recurring | aggregate | Totals by campaign and week, lapsed recurring donors by ID. |
| `crm_interactions.csv` | interaction_id, entity_type, entity_id, date, channel, direction, owner_role, summary, outcome | redact | `summary` is free text. |
| `do_not_contact.csv` | entity_type, entity_id, email, reason | local-only | Used to suppress actions. Never sent. |
| `track2/platform-exports/actblue_charities_export.csv` · `/fundraising/platform-exports/actblue` | receipt_id, date, amount, recurring, recurrence_number, donor_first_name, donor_last_name, donor_email, donor_zip, designation, reference_code, receipt_status, payout_date | local-only | Code de-duplicates against the other export. Send only "N likely duplicates worth $X" with receipt IDs. |
| `track2/platform-exports/betterunite_export.csv` · `/fundraising/platform-exports/betterunite` | transaction_id, created_at, donor_name, email, amount_usd, fund, campaign_page, recurring, receipt_emailed | local-only | Same. |
| `track2/donor_replies.jsonl` · `/fundraising/replies` | reply_id, donor_id, at, channel, subject, body, kind, linked_gift_id | redact | `body` is redacted before Haiku classifies it (section 6). |
| `track2/program_updates.jsonl` · `/fundraising/program-updates` | update_id, date, program_id, title, body, numbers_cited, status, verified_by_role | yes | Only `status` verified updates may be quoted to donors. |
| `track2/capacity_evidence.csv` · `/fundraising/capacity/{donor_id}` | donor_id, evidence_type, detail, date, source | redact | |
| `track2/campaign_calendar.csv` · `/fundraising/campaigns` | campaign_id, name, start, end, goal, audience, channels, story_angle, owner_role, status | yes | |
| `track2/prospect_notes.jsonl` · `/fundraising/prospect-notes` | note_id, at, business_id, business_name, kind, direction, channel, from_role, text, source_id | redact | |
| `track2/public-sources/` · `/fundraising/public-sources` | source_id, business_id, source_type, title, published, url, decision_maker_role, contact_route, signal, confidence, notes, plus each PS0xx.md | yes | Never follow the URLs: some could match a real business by chance. |
| `track2/prospects_extra.csv` | business_id, name, kind, subtype, city, neighborhood, zip, website, public_email, public_phone, employees_band, partner_status, source, notes | aggregate | Leave out the website, email and phone. |
| `track2/past-emails/*.md` | full text | yes | Voice examples for drafts. |
| `track2/answer-keys/` | everything | never | |

### 3.4 Organization operations (`data/org-ops/`, `/org/*`)

| Source | Fields | Send | Notes |
|---|---|---|---|
| `tasks.csv` | task_id, title, area, owner_role, priority, status, created, due, notes | yes | Overdue and due-soon detector. |
| `grants.csv` | grant_id, funder, amount_usd, status, deadline, owner_role, fit_notes | yes | Deadline detector. |
| `budget_monthly.csv` | month, type, category, budget_usd, actual_usd | aggregate | Variance by category, year to date. |
| `calendar.csv` | date, start, minutes, title, who, where | yes | |
| `team.json` | organization, scenario_date, leads, programs | yes | Roles and owners. Cached. |
| `inbox.jsonl` | message_id, received_at, from_name, from_email, to, subject, body | redact | Crisis screening runs locally first (section 4, D01). Sender name and email stay local. |
| `meeting-notes/*.md` | full text | yes | Decisions and owners. |
| `volunteers.csv` | volunteer_id, first_name, last_initial, email, skills, availability, status, joined, preferred_contact, languages | aggregate | Skills and availability by ID. Name and email local-only. |
| `volunteer_shifts.csv` | shift_id, volunteer_id, date, program_id, role, hours, checked_in | aggregate | |
| `volunteer-journey/signups.csv` · `/org/signups` | signup_id, submitted_at, first_name, last_name, email, phone, zip, how_to_help, skills_free_text, availability_free_text, interests_free_text, preferred_contact, ok_to_contact_for, notes, status, volunteer_id, first_reply_on, status_updated | redact | The three `*_free_text` fields are redacted, then classified. Name, email, phone and zip local-only. |
| `volunteer-journey/activation_status.csv` · `/org/activation` | person_ref, status, signed_up, first_task_on, last_contribution_on, days_to_first_task, contributions_90d | yes | |
| `volunteer-journey/onboarding_status.csv` · `/org/onboarding/status` | person_ref, signed_up, welcome_reply_on, agreement_sent_on, agreement_signed_on, photo_permission, workspace_invite_on, first_task_offered_on, first_task_done_on, checkin_on, stuck_at, stuck_for_days, stuck_note, lead_touches | aggregate | Counts stuck at each step. `stuck_note` is redact. |
| `volunteer-journey/onboarding_steps.json` · `/org/onboarding/steps` | about, steps | yes | Cached. |
| `volunteer-journey/opportunities.csv` · `/org/opportunities` | opp_id, title, program_id, minutes_needed, skills, remote_ok, schedule, due, owner_role, voice_cue, status, posted_on, closed_on | yes | |
| `volunteer-journey/task_completions.csv` | completion_id, person_ref, opp_id, completed_on, minutes, note | yes | |
| `volunteer-journey/baseline.json` | label, as_of, estimates_unverified, computed_from_data, january_measures | yes | Say which numbers are unverified estimates. |
| `answer-keys/` | everything | never | |

### 3.5 Shared, story and contact rules (`data/shared/`, `data/story/`)

| Source | Fields | Send | Notes |
|---|---|---|---|
| `shared/contact_preferences.csv` · `/contact-preferences` | entity_type, entity_id, email, purpose, status, channel, updated_at, source | local-only | Decides which actions are allowed per purpose. Claude sees only "appeals paused, program updates on". |
| `shared/contact_preferences_history.csv` | change_id, entity_type, entity_id, email, purpose, old_status, new_status, channel, effective_at, recorded_at, source, note | aggregate | Recent changes by purpose. |
| `shared/sponsors.csv` | sponsor_id, name, sponsor_type, tier, annual_amount_usd, start_date, renewal_date, status, contact_name, contact_title, contact_email, perks, relationship_owner_role, last_contact_date | aggregate | Renewal and last-contact detector. The three contact fields are local-only. |
| `shared/businesses.csv` | business_id, name, kind, subtype, neighborhood, zip, street_address, lat, lng, website, public_email, public_phone, instagram, employees_band, years_open, self_identified_tags, public_signals, source, partner_status, place_id | aggregate | No website, email, phone or Instagram: they're invented and could match a real account. |
| `shared/places.json`, `shared/rewards.json` · `/places`, `/rewards` | directory fields | yes | |
| `story/alex_profile.json` · `/story/alex/profile` | person, as_of, state, preference_history, history, privacy | aggregate | Alex's current state and preferences as of the clock, by reference. |
| `story/alex_timeline.jsonl` · `/story/alex` | event_id, at, kind, channel, from, to, subject, body, in_reply_to, tracks, refs, note | redact | Only events at or before the scenario clock. |
| `story/clock.json` · `/clock` | timezone, start, event_day, end, suggested_jumps | yes | `now` for every brief comes from `GET /clock`, not the wall clock. |
| `/test-inbox`, `/outbox` | messages to QWELL, recorded drafts | redact | |

### 3.6 Privacy track (`data/privacy/`, `/recovery/*`, `/research/*`)

| Source | Send | Notes |
|---|---|---|
| `privacy/redemptions.csv` | local-only | `member_ref` is identifying. Aggregate on the machine only. |
| `privacy/survey_responses.csv` | aggregate | Never send a row. Use `survey_aggregates.csv` instead. |
| `privacy/survey_free_text.jsonl` | redact | Local redaction, then theme counts only. Never linked to a person. |
| `privacy/pos_profiles.csv` | yes | |
| `privacy/recovery/*` | local-only | Not in scope for this dashboard. |
| `privacy/answer-keys/` | never | |

## 4. Detectors (what can fire, and its starting severity)

Code computes each signal. The severity here is the default. Section 5 says how Claude may change it.

| ID | Detector | Fires when | Default | Floor |
|---|---|---|---|---|
| D01 | Possible crisis | An inbox message, reply or survey answer matches the local crisis screen | HIGH | HIGH, and never sent to Claude: the card goes straight to a person with the crisis resources |
| D02 | Consent conflict | A queued or drafted message goes to someone on do-not-contact, or to a purpose they paused | HIGH | HIGH |
| D03 | Privacy leak risk | A view would show a withheld cell, a count of 1 to 4, or totals that let one be worked out | HIGH | HIGH |
| D04 | Goal got worse | A goal's `status` moved down since the last refresh (G07 goes from on track at 81.1% to at risk at 68.6% with the live drop) | HIGH if it is now off track, otherwise MEDIUM | MEDIUM |
| D05 | Goal off track | A goal is off track (G04: 5 of 18 new volunteers had a first shift within 7 days) | HIGH | MEDIUM |
| D06 | Deadline | A grant or task is due within 7 days (GR002, the Capitol Arts Fund letter of intent, due 2026-12-17) | HIGH within 7 days, MEDIUM within 30 | none |
| D07 | Overdue task | A task in `tasks.csv` is past due and not done | MEDIUM, HIGH if priority is high | none |
| D08 | People waiting | A signup has no first reply after 2 days, or someone is stuck at an onboarding step past its limit | MEDIUM | none |
| D09 | Story change | Alex (or anyone) changed a contact preference or availability since the last refresh | MEDIUM | MEDIUM |
| D10 | Stale source | A source in `source_freshness` is older than the refresh week (the shift log stops after 2026-11-30) | MEDIUM | none |
| D11 | Trend | A channel or metric declines over 4 straight weeks (Facebook loses followers every week) | LOW, MEDIUM after 8 weeks | none |
| D12 | Coverage gap | An area has members but no events (the Northern suburbs) | LOW | none |
| D13 | Duplicate gifts | The two platform exports share likely-duplicate gifts | MEDIUM | none |
| D14 | Spike | A week's number is more than 3× its 8-week median (Giving Tuesday brings 64 gifts, $23,345, on 2026-12-01) | LOW: thank-you opportunity | none |
| D15 | Budget variance | A category is more than 15% over budget year to date | MEDIUM | none |
| D16 | Sponsor renewal | A sponsor renews within 60 days, or has had no contact in 90 days | MEDIUM within 30 days, else LOW | none |
| D17 | Unverified number | A program update cites numbers not yet verified, or a metric's release label is pending | LOW | none |

The thresholds (2 days, 15%, 3×) are starting guesses. Keep them in one `detectors.yaml` so QWELL can tune them.

## 5. Severity rubric

- **HIGH:** someone could be hurt, a privacy or consent rule could be broken, money or a deadline is lost within 7 days, or a goal is off track. It needs a person today.
- **MEDIUM:** it gets worse if nobody acts this week: a goal at risk, a deadline in 8 to 30 days, people waiting on a reply, stale or duplicated data.
- **LOW:** worth knowing or a chance to take: slow trends, coverage gaps, thank-you moments.

Claude may move a signal **up** freely and **down** by at most one level, never below its floor. Each change needs a one-sentence reason, shown on the card ("Claude raised this from MEDIUM: the deadline is the same day as the board meeting"). Code enforces the floors after the call.

Within a lane, cards are ordered by: floor-locked first, then deadline (soonest first), then the number of people affected.

## 6. Which model does what

Prices are per million input / output tokens, from the starter pack and Anthropic's model table (checked 2026-12-14).

| Job | Model | Effort | Why |
|---|---|---|---|
| Refresh brief: signals to cards (section 7) | Claude Opus 5.5 · `claude-opus-5-5` · $4 / $20 | `medium` | One call per refresh, where judgment and careful writing matter most. Cheap at this volume. |
| Dig deeper chat with tools (section 8) | Claude Sonnet 5.5 · `claude-sonnet-5-5` · $2 / $10 | `medium` | Interactive and multi-turn, so speed and cost per turn matter. Switch the button to Opus for a hard question. |
| Per-row tagging: redacted inbox, donor replies, signup free text, survey themes | Claude Haiku 5.5 · `claude-haiku-5-5` · $0.10 / $0.50 | `low` | Many short, simple classifications. Use the Batch API (half price) for backfills. |
| Drafting an outgoing message from a card | Claude Sonnet 5.5 | `medium` | Good voice at half Opus's price. A person edits and approves it. |

Rough cost per refresh, to measure and replace with real numbers: the brief takes about 15,000 input tokens (most of them cached after the first run) and about 6,000 output tokens including thinking. That's around $0.15 to $0.20 on Opus 5.5. A weekly refresh costs under $1 a month. Log `usage` on every call, and show tokens and cost per refresh in the dashboard footer, because judges ask.

Try the brief on Sonnet 5.5 at `high` effort against the same signals before settling. If the cards are as good, use it.

## 7. The refresh brief call

### 7.1 Request settings

```python
response = client.beta.messages.parse(
    model="claude-opus-5-5",
    max_tokens=16000,
    output_config={"effort": "medium"},          # Opus 5.5 defaults to medium; set it explicitly
    output_format=Briefing,                       # Pydantic model, section 7.4
    betas=["server-side-fallback-2026-07-01"],
    fallbacks="default",                          # if Claude declines, the API retries on a fallback model
    system=[
        {"type": "text", "text": BRIEF_SYSTEM},                                   # 7.2, never changes
        {"type": "text", "text": reference_block(), "cache_control": {"type": "ephemeral"}},  # 7.3
    ],
    messages=[{"role": "user", "content": refresh_block(signals, now)}],          # 7.3, changes every run
)
```

Rules that keep this cheap and reliable:

- **Stable first, changing last.** The system prompt, then the reference block (metric dictionary, release labels, team roles, onboarding steps), then a cache breakpoint, then this refresh's signals. Never put a timestamp or the clock time above the breakpoint, or the cache misses every time. Check `usage.cache_read_input_tokens` on the second run.
- **No prefill and no `temperature`.** Current models reject both. Structured outputs set the format.
- **Thinking stays on.** Opus 5.5 can't turn it off. `effort` is the dial.
- **Check `stop_reason`** before reading the result: `refusal` means fall back to showing raw signals, and `max_tokens` means retry with a higher limit.
- **Credentials:** `ant auth login`, or `ANTHROPIC_API_KEY` in the environment. Never in the repo.

### 7.2 System prompt (`BRIEF_SYSTEM`)

```text
You are the operations analyst for QWELL, an LGBTQIA+ community nonprofit in Austin that runs the GREATER app. You turn this week's data signals into a short, ranked briefing for QWELL's leads, starting with Executive Director Clayton Gibson.

## Goal
Write one card per problem or opportunity, sorted into HIGH, MEDIUM and LOW, so a lead can see in two minutes what needs them today and what to do about it.

## Context
Code has already counted everything and checked privacy rules. You receive signals: each has a signal_id, the numbers, their period, their source, a default severity and, for some, a floor. Leads read the cards on a dashboard between other work, so each card must stand on its own.

## Inputs
<reference> holds metric definitions, release labels, team roles and onboarding steps. <refresh> holds the scenario time, what changed since the last refresh, and the signals.

## Output format
Return a Briefing object. For each card:
- title: under 10 words, says what is wrong or what the chance is.
- problem: two sentences at most: what is happening, with the number, its period and its denominator.
- why_it_matters: one sentence on who is affected or what is lost if nobody acts.
- fix: the next step, written as an instruction to a named role, with when.
- guidance: two to four short steps, or a caveat the lead needs before acting.
- actions: one to three buttons from the allowed kinds.
- dig_deeper: two or three questions a lead might ask next.
- signal_ids: every signal the card draws on.

<output_verbosity_spec>
Keep the whole briefing under 900 words. Write plain, warm, direct sentences. Merge signals that share a cause into one card and list every signal_id. Put the most urgent card first in each lane.
</output_verbosity_spec>

## Constraints
<design_and_scope_constraints>
- Use only numbers that appear in the signals, written exactly as given, because code checks every number and drops a card that fails.
- Give every number its period, and give a rate its denominator ("9 of 12, 75%").
- Say a withheld or hidden value was withheld to protect people. Never estimate it and never call it zero.
- Keep a service delivered apart from a wellbeing outcome, and don't claim one caused the other.
- Recommend; a person decides. Any action that contacts someone is a draft for a person to approve.
- You may raise a severity freely or lower it by one level, never below a signal's floor. Give a one-sentence reason in severity_change_reason.
- Write QWELL in capitals, call the app GREATER and use LGBTQIA+ for the community.
</design_and_scope_constraints>

<uncertainty_and_ambiguity>
If a signal's source is stale or marked simulated, say so in guidance and lower your confidence. If two signals conflict, make one card that names the conflict and asks a lead to check the source. Don't fill a gap with a guess: set confidence to "low" and add a dig_deeper question that would settle it.
</uncertainty_and_ambiguity>
```

### 7.3 How the data is formatted

Send JSON, not CSV, inside XML tags. Keep keys in a fixed order (`json.dumps(..., sort_keys=True)`) so the cache prefix doesn't shift.

```xml
<reference>
  <metric_dictionary>[{"metric_key": "...", "definition": "...", "numerator": "...", "denominator": "...", "caveats": "..."}]</metric_dictionary>
  <release_labels>[...]</release_labels>
  <team>{"leads": [...], "programs": [...]}</team>
  <onboarding_steps>[...]</onboarding_steps>
</reference>
```

```xml
<refresh>
  <now>2026-12-08T09:00:00-06:00</now>          <!-- from GET /clock -->
  <trigger>live_drop week 2026-11-30</trigger>
  <changes_since_last>{"new": ["S-D04-G07"], "resolved": [], "unchanged": 6}</changes_since_last>
  <signals>
    [
      {
        "signal_id": "S-D04-G07",
        "detector": "D04",
        "default_severity": "MEDIUM",
        "floor": "MEDIUM",
        "metric_key": "service_request_fulfillment_rate",
        "values": {"before": 81.1, "after": 68.6, "target": 75, "unit": "percent"},
        "period": "4 weeks ending 2026-12-06",
        "denominator": "requests received",
        "source": "goals.csv (live-drop), as_of 2026-12-06",
        "owner_role": "CEO",
        "provenance": "simulated"
      }
    ]
  </signals>
</refresh>
```

Each signal carries everything a card needs: the numbers already computed, the period, the denominator, the source with its date, and the owner. That is what lets code check the card afterwards.

### 7.4 Output schema

```python
from typing import Literal
from pydantic import BaseModel

Severity = Literal["HIGH", "MEDIUM", "LOW"]

class Action(BaseModel):
    kind: Literal["draft_message", "create_task", "open_view", "ask_claude", "assign_owner"]
    label: str                    # button text, under 5 words
    owner_role: str               # CEO, CRO, CMO, CTO, ...
    target: str                   # view path, signal_id or purpose of the message
    needs_approval: bool          # true for anything that contacts someone or spends money

class Card(BaseModel):
    card_id: str                  # stable: hash of the sorted signal_ids
    severity: Severity
    default_severity: Severity
    severity_change_reason: str | None
    title: str
    problem: str
    why_it_matters: str
    fix: str
    guidance: list[str]
    actions: list[Action]
    dig_deeper: list[str]
    signal_ids: list[str]
    confidence: Literal["high", "medium", "low"]

class Briefing(BaseModel):
    headline: str                 # one sentence for the top of the dashboard
    cards: list[Card]
```

### 7.5 Checks after the call (all in code)

1. Every `signal_id` exists in this refresh.
2. Every number in title, problem, fix and guidance appears in the cited signals' values (reuse `numbers()` from `starter/claude_quickstart.py`).
3. No card is below its signals' highest floor.
4. No card names a person, an email or a phone number.
5. Every `draft_message` action's purpose is allowed for its audience under `contact_preferences.csv` and `do_not_contact.csv`. If not, the button shows "Paused by their choice" and is disabled.
6. Every signal appears in at least one card. A missing one is shown as a raw signal card.

## 8. Dig deeper with Claude

Clicking **Ask Claude** on a card, or one of its `dig_deeper` questions, opens a side panel.

- **Seed:** the card, its signals and the reference block (cached). The first user message is the question that was clicked.
- **Model:** Claude Sonnet 5.5 at `medium` effort, streaming, so the answer appears as it's written.
- **Tools:** read-only wrappers around the mock API, each defined with `strict: true` and a JSON schema: `get_dashboard_table(name, audience)`, `get_goal(goal_id)`, `get_metric(metric_key)`, `get_signups(status)`, `get_onboarding_status()`, `get_campaigns()`, `get_program_updates()`, `get_clock()`. Each wrapper runs the privacy gate on what it returns, so the panel can't reach anything the brief couldn't.
- **No write tools.** Claude can suggest an action. The panel shows it as a button, and a person clicks it.
- **Memory across refreshes:** store each card's thread by `card_id`. When the same card comes back next week, the panel opens with the earlier conversation and what changed.

System prompt (shortened; same constraint blocks as 7.2):

```text
You are helping a QWELL lead look into one item from this week's briefing. Answer the question using the card, its signals and the read-only tools. Call a tool when the answer needs data the card doesn't have; call independent tools in parallel. Give every number its period and denominator. Say "withheld to protect people" for any hidden value. End with one suggested next step and who should take it. Keep answers under 200 words unless the lead asks for more.
```

## 9. Per-row tagging with Haiku

Some detectors need a label on free text: inbox messages (needs reply / FYI / spam), donor replies (thanks / change request / pause request / question), signup interests (which program fits) and survey themes.

1. **Crisis screen first, locally**, with a keyword and pattern list. A match skips the model and becomes a D01 card for a person, with the resources from `GUARDRAILS.md` (988, The Trevor Project, Trans Lifeline, 911). No agent ever replies.
2. **Redact locally:** names, emails, phones, street addresses, handles and IDs become `[NAME]`, `[EMAIL]` and so on.
3. **Classify** with Haiku 5.5 at `low` effort and a structured output of `{label, confidence, reason}`. Run backfills through the Batch API and key results by `custom_id`, never by position.
4. **Only counts and IDs** go into signals ("4 donor replies ask to pause appeals: R012, R019, ...").

Check the tags with the track scorers where one exists (`python tools/score_triage.py` for the inbox). Never put an answer-key file in a prompt.

## 10. Dashboard UI

**Top bar:** the headline sentence, the scenario time, which refresh this is ("Week of 2026-11-30, live drop"), and the counts per lane (for example "2 HIGH · 4 MEDIUM · 3 LOW").

**Three lanes**, HIGH on the left (or on top on a phone). HIGH cards are expanded by default; MEDIUM and LOW show title and problem until clicked. Each lane says "Nothing here this week" when empty.

**Each card shows:**

- A severity pill, a status pill (New, Escalated, Unchanged, Resolved since last refresh) and the owner role.
- Title, problem, why it matters, and the fix in a highlighted box.
- Evidence chips: each number with its period and "as of" date. Clicking a chip opens the source row or view.
- Guidance as a short list, and the severity-change reason if Claude changed it.
- Buttons from `actions`:
  - **Draft message:** opens an editable draft (Sonnet 5.5) with QWELL's sign-off and opt-out line. **Approve** posts it to `POST /outbox`, which records it and never sends it. Disabled with a reason when a preference blocks it.
  - **Create task:** prefilled title, owner role and due date, added to the task list.
  - **Open data:** the underlying view, filtered.
  - **Ask Claude:** the side panel (section 8), with the `dig_deeper` questions as one-click chips.
  - **Snooze 7 days**, **Mark resolved** and **Disagree with severity**, logged with the card_id so detector thresholds can be tuned.

**Footer:** tokens and cost for this refresh and month to date, the models used, and a "Show raw signals" toggle.

Follow the QWELL design system (`DESIGN.md`, `tokens.css`, body class `q-app`): HIGH uses `.q-flag--stop`, MEDIUM `.q-flag--warn` and LOW `.q-flag--ok` or `--draft`, each with its glyph and word, never color alone. A D01 crisis card uses the `.q-handoff` banner (`role="alert"`) with the crisis resources.

## 11. Refresh triggers

- `POST /dashboard/live-drop` succeeding (a second POST returns 409: don't rerun).
- `POST /clock/advance` or `/clock/reset`.
- A changed modification time on any file in section 3 (polled every 60 seconds in the demo).
- A **Refresh now** button.

Debounce for 5 seconds so a burst of changes makes one brief. If the signals hash is unchanged, reuse the last briefing.

## 12. Build order for the demo

1. Detectors D04, D05, D06 and D10 on the impact dashboard files, writing `signals.json`. No Claude yet: show raw signals in three lanes.
2. The brief call (section 7) with the checks in 7.5. Show the cards.
3. The live drop as the refresh trigger: show G07 moving from on track to at risk as a New card.
4. Ask Claude panel with three read-only tools.
5. Draft message to `/outbox`, with Alex's paused appeals blocking a fundraising draft but allowing a program update.
6. Haiku tagging for the inbox and donor replies, with the local crisis screen.
7. The rest of the detectors.

## 13. Out of scope

- Sending anything. The outbox records and never delivers.
- Any live QWELL system, the real GREATER app, qwell.lgbt or greaterapp.org.
- Letting Claude change data, goals or preferences.
- Showing survey answers or redemptions per person.

## 14. Open questions

1. Which views does this go on first: the track 1 Ops Desk from PR 1, a new leadership page, or both?
2. Should external views (donor, sponsor, public) get their own cards, or does the briefing stay leadership-only?
3. Who besides Clayton sees HIGH cards: every lead, or only the owner role?
4. Opus 5.5 or Sonnet 5.5 for the brief, once both are tried on the same signals.

## Sources

- Repo: `CLAUDE.md`, `GUARDRAILS.md`, `data/README.md`, `data/impact/dashboard/README.md`, `tracks/3-impact-dashboards/CLAUDE.md`, `starter/README.md`, `starter/claude_quickstart.py`, and `GET /` on the mock API.
- Anthropic, Prompting best practices: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices
- Anthropic, Models and pricing: https://platform.claude.com/docs/en/about-claude/models/overview
