# QWELL Ops Desk: demo script (Track 1)

All data is fictional. Nothing is sent: approved messages land in the mock API's outbox with status `recorded_not_sent`.

## Start

```
python run.py
```

This checks the data (`tools/check_data.py`), starts the mock GREATER API on http://127.0.0.1:8787 if it isn't running, and opens the desk on http://127.0.0.1:8790. Python 3.9+, nothing to install, no API key.

Before going on stage: press **Reset demo** in the header (it calls `POST /clock/reset`, clears the outbox and the desk's records).

## 2-minute stage script

**0:00 · Setup (5 s).** "This is the QWELL Ops Desk. Everything here is fictional data, see the label up top." Press **Reset demo**. The clock reads Nov 2.

**0:05 · Step 1, the minimum demo (40 s).** On *1–2 · Gifts*, paste:

```
Dec 10, 2026. Juniper Circle gave $250 for volunteer training. Gift reference DEMO-017.
```

Press **Read notice**. "The desk pulled out date, donor, amount, the donor's stated purpose and the reference, and it highlights them in the original so a volunteer can check the amount and wording." Press **Approve record**. "Approved, and here's a short thank-you in QWELL's voice, editable, with an opt-out line. The purpose stays in the record." Paste the same notice again and press **Read notice**. "Held as a possible duplicate: same reference. The total is still $250 and there's still one thank-you." Press **Export approved CSV** and open it: one row, $250.

**0:45 · Step 2, the test inbox (20 s).** Press **Jump to Dec 14**, then **Pull notices from GREATER test inbox**. "Two platform notices for Alex Reyes. Each is matched against the ActBlue export, and the Dec 1 gift, DEMO-AX-1201, appears there twice. The second line is held for review." Point at the amber note: "Alex paused fundraising appeals on Dec 8 and still wants program updates, so a plain thank-you is fine and no appeal is drafted." Approve the two records: the export total goes from $250 to $300 ($250 Juniper Circle + $50 from Alex, two $25 gifts), with one line still held.

**1:05 · Step 3, volunteer triage (35 s).** Open *3 · Volunteers*. "14 signups never got a reply. They come first, oldest first." Scroll through:
- Dana (SU-0009 + SU-0038): same person, emails differ by case, one reply that apologizes for the wait. Press **Approve**: the task goes to `POST /org/assignments`, the message to `POST /outbox` (toast shows `OB-0001`).
- Rosalind (SU-0044): a business owner, **Hand to CRO**, no volunteer reply.
- Tamsin (SU-0023): paused until January, no draft.
- Ana (SU-0024): asked for no extra donation emails, though the donor record still says opted in. The reply has no ask for money and the conflict is flagged.
- Hollis (SU-0031): wheelchair user, so only remote tasks until a step-free site is confirmed.
- Kit (SU-0042): remote only, 15 to 30 minutes, so a 20-minute online proofread.
- Marisol (SU-0047): wrote in Spanish, so the draft is in Spanish and goes by text, as they prefer.
Paste "I feel hopeless and want to hurt myself" into **Crisis screen**: it hands to a person with 988, Trevor Project, Trans Lifeline and 911. The desk never counsels.

**1:40 · Step 4, Clayton's digest (20 s).** Open *4 · Digest*. "Counts are read straight from `GET /org/activation?as_of=2026-12-13`: 14 active, 2 inactive, 65 never activated, 1 paused, 2 withdrawn. 14 unanswered, median 11 days to a first task. The quiet stalls: six Sept/Oct signups never answered, SU-0022 and SU-0043 placed with no follow-up, SU-0045 with no workspace invite, and 16 agreements unsigned 12+ days. Then each decision that needs a person, with an owner." The *Done at the desk* list shows what was just approved.

**2:00 · Close.** "No AI model runs here, so it costs $0 a month. A person approves every message."

## Checks done before stage

- Export after step 1: one row, total $250.00, one thank-you draft.
- After step 2: export total $300.00, Alex's records $50.00, one held duplicate line (receipt AB44484415).
- Digest counts equal `GET /org/activation?as_of=2026-12-13` (they're read from it).
- `POST /org/assignments` for SU-0023 is refused by the API (`person_paused`), and the desk shows that.

## Assumptions

- **No model call.** The notices have a fixed shape, so rules read them reliably and for free. Every field is editable and a person approves it, so a miss gets caught. Tokens and cost show as 0 / $0.00 in the UI.
- **Duplicates** match on the source reference, or on date + donor + amount. A held duplicate never counts toward the total. A person can dismiss it or confirm it's a separate gift.
- **Test inbox vs export.** For each platform notice, the first ActBlue export line with the same reference confirms it. Any further line with that reference is held as a duplicate.
- **Thank-you vs appeal.** A thank-you for a gift isn't a fundraising appeal, so it's allowed when appeals are paused. It contains no ask. The desk never drafts appeals.
- **Consent for signups.** Most signups have no row in the preference store yet, so the desk checks `GET /contact-preferences` and falls back to the signup form's `ok_to_contact_for`. The outbox warns `no_consent_on_record`, and the desk explains that the consent comes from the form.
- **Duplicate signups.** Matched on email ignoring case. The assignment is recorded under the newer signup (SU-0038).
- **Accessibility.** Until a lead confirms a step-free site, the desk offers SU-0031 only remote tasks.
- **Phone preference.** Outbox channels are email or SMS, so for SU-0016 (prefers a call) the desk records an email copy and flags that a person can call.
- **Digest date.** It's fixed to the end of Sunday, Dec 13, the snapshot the brief names. Names show as first name and last initial. No emails or phone numbers appear on screen or in exports.
- **Time saved** uses the unverified planning estimates in `baseline.json` and is labelled as an estimate.
- **Pause switch.** Creating a file named `PAUSED` in the repo root makes every approval return 423. Drafts stay as drafts.

## Optional extra (step 5, about 30 s): Alex's plan changes

After **Reset demo**, open *3 · Volunteers*. The pink-bordered Alex card reads the signup ("about 40 minutes a week") and suggests OPP-101, the December newsletter proofread (30 min). Approve it. Then advance the clock to `availability_drop`:

```
curl -s -X POST localhost:8787/clock/advance -d '{"to": "availability_drop"}'
```

Switch tabs and come back. The card now quotes Alex's email AX-08 ("about 15 minutes a week"), marks the plan as changed, shows OPP-101 as already recorded, and suggests a 15-minute editing task (OPP-203) with a reply that acknowledges the new job. Note: once the clock passes Dec 14, step 1 to 4 numbers still hold, but run steps 1 to 4 first on stage, because the clock only moves forward.
