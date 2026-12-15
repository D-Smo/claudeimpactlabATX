// QWELL elevation dash. Renders the briefing, the Ask Claude panel (generative UI blocks) and drafts.
const $ = (s, el = document) => el.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let STATE = null;
let PANEL = null;
let WAS_BUSY = false; // { card, history: [{q, a}] }

const toast = (t) => { const el = $("#toast"); el.textContent = t; el.classList.add("is-on"); setTimeout(() => el.classList.remove("is-on"), 2400); };
const api = async (path, body) => {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || data.message || `Error ${r.status}`);
  return data;
};
const fmtDate = (iso) => iso ? new Date(iso.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" }) : "";
const refName = (ref) => STATE?.people?.[ref]?.name;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const PURPOSE = { fundraising_appeals: "a donation request", program_updates: "program news", volunteer_asks: "a volunteer request", event_invites: "an event invitation", direct_reply: "a direct reply" };
const ROLE = { CEO: "Clayton (Executive Director)", CRO: "Revenue & partners lead", CMO: "Marketing lead", CTO: "Tech lead" };
// Plain words on the page: names beside person IDs, dates as "Nov 24". Claude itself only ever sees the IDs.
function plain(text) {
  return esc(text)
    .replace(/\b(SU-[A-Z0-9]+|V\d{4}|V-ALEX)\b/g, (ref) => refName(ref) ? `${esc(refName(ref))} <span class="e-ref">${ref}</span>` : ref)
    .replace(/\b(20\d\d)-(\d\d)-(\d\d)\b/g, (_, y, m, d) => `${MONTHS[+m - 1]} ${+d}`);
}

// ------------------------------------------------------------------ page
async function load() {
  try { STATE = await api("/api/state"); } catch (e) { return; }
  render();
  if (STATE.refreshing || !STATE.briefing) setTimeout(load, 1500);
  else if (WAS_BUSY) toast(STATE.briefing.mode === "claude" ? "Briefing updated by Claude" : "Briefing updated");
  WAS_BUSY = STATE.refreshing || !STATE.briefing;
}

function render() {
  const s = STATE, b = s.briefing;
  $("#today").textContent = s.today ? `Today · ${fmtDate(s.today)}` : "Today";
  $("#headline").textContent = !b ? (s.error ? "Couldn't load today's data." : "Reading today's data…") : b.headline;
  const mode = !b ? "" : b.mode === "claude"
    ? `✦ Written by Claude from ${Object.keys(s.signals).length} checks on QWELL's data, then checked by code. A person decides every step.`
    : `${Object.keys(s.signals).length} automatic checks on QWELL's volunteer data found these. ${s.claude ? "" : "Claude is off, so the cards use plain built-in wording. Set ANTHROPIC_API_KEY to turn on Claude's briefing, Ask Claude and drafts."}`;
  $("#mode").textContent = (s.refreshing ? "Refreshing… " : "") + mode;
  const err = $("#error"); err.hidden = !s.error; err.textContent = s.error || "";
  renderJumps(); renderHandoffs(); renderTiles();
  const busy = s.refreshing || (!b && !s.error);
  $("#loadbar").hidden = !busy;
  $("#loadbar-text").textContent = s.claude
    ? (b ? "Updating: Claude is rereading today's data. The cards below are from the last check." : "Claude is reading today's data and writing the briefing. This takes about a minute.")
    : "Reading today's data";
  const skel = `<div class="e-skel" aria-hidden="true"><span></span><span></span><span></span><span></span></div>`;
  for (const sev of ["HIGH", "MEDIUM", "LOW"]) {
    const cards = (b?.cards || []).filter((c) => c.severity === sev && !c.hidden);
    $(`#n-${sev}`).textContent = b ? `${cards.length} item${cards.length === 1 ? "" : "s"}` : "";
    const lane = $(`#lane-${sev}`);
    lane.classList.toggle("is-stale", !!(b && s.refreshing));
    lane.innerHTML = !b ? skel.repeat(sev === "HIGH" ? 3 : sev === "MEDIUM" ? 2 : 1)
      : cards.length ? cards.map(cardHTML).join("") : `<p class="e-empty">Nothing here today.</p>`;
  }
  const handled = b?.handled || [];
  $("#handled").hidden = !handled.length;
  $("#handled-list").innerHTML = handled.map((h) => `<li>${esc(h)}</li>`).join("");
  $("#outbox").hidden = !s.outbox.length;
  $("#outbox-rows").innerHTML = s.outbox.map((o) => `<tr><td>${plain(o.to_ref)}</td><td>${esc(PURPOSE[o.purpose] || o.purpose)}</td><td>${esc(o.subject)}</td><td><span class="q-flag q-flag--ok">Recorded, not sent</span></td></tr>`).join("");
  const L = s.ledger;
  $("#foot").innerHTML = `Data: mock GREATER API, scenario day ${esc(s.today || "")}, refreshed ${esc(s.refreshed_at || "never")}. `
    + `Claude: ${s.claude ? `brief ${esc(s.models.brief)}, Ask ${esc(s.models.ask)}, drafts ${esc(s.models.draft)}.` : "off."} `
    + `This session: ${L.calls} calls, ${L.input.toLocaleString()} input + ${L.output.toLocaleString()} output tokens (${L.cache_read.toLocaleString()} cached), about $${L.usd.toFixed(3)}. `
    + `Nothing is ever sent: approved drafts go to the mock outbox.`;
}

function renderJumps() {
  const sel = $("#jump"), c = STATE.clock;
  if (!c) return;
  const now = c.now;
  const opts = [`<option value="">${esc(now.slice(0, 10))} (now)</option>`]
    .concat(c.suggested_jumps.filter((j) => j.to > now).map((j) => `<option value="${esc(j.name)}">${esc(j.to.slice(0, 10))} · ${esc(j.what_you_see)}</option>`))
    .concat([`<option value="__reset">Start over (Nov 2)</option>`]);
  if (sel.dataset.now !== now) { sel.innerHTML = opts.join(""); sel.dataset.now = now; }
}

function renderHandoffs() {
  $("#handoffs").innerHTML = STATE.handoffs.map((h) => `
    <div class="q-handoff" role="alert"><span class="q-flag q-flag--stop">Needs a person now</span>
      <div><strong>${esc(h.message_id)} (${esc(h.received)}) may come from someone in crisis.</strong> Claude didn't read or answer it. A team member should reply today. Share: ${esc(h.resources)}</div></div>`).join("");
}

function renderTiles() {
  const t = STATE.tiles; if (!t) return;
  const c = t.counts, total = t.total;
  const tile = (label, n, def, exception) => `
    <div class="q-tile${exception ? " q-tile--exception" : ""}"><span class="q-eyebrow">${label}</span>
      <div><span class="q-tile__num q-num">${n}</span> <span class="q-tile__of q-num">of ${total}</span></div>
      <div class="q-bar" aria-hidden="true"><span style="width:${Math.round((n / total) * 100)}%"></span></div>
      <p class="q-tile__def">${def}</p><span class="q-tile__stamp q-num">Counted ${plain(t.as_of)}</span></div>`;
  let html = tile("Active volunteers", c.active, "Helped at least once in the last 45 days.")
    + tile("Signed up, not started yet", c.never_activated, `Haven't done a first task yet. ${t.waiting_first_reply} of them never got a reply from QWELL.`, t.waiting_first_reply > 0)
    + tile("Quiet, on a break or left", c.inactive + c.paused + c.withdrawn, `${c.inactive} helped before but not lately, ${c.paused} asked for a break, ${c.withdrawn} left.`);
  const g = t.goal;
  if (g) html += `<div class="q-tile${g.status !== "on_track" ? " q-tile--exception" : ""}"><span class="q-eyebrow">Goal: first shift within a week</span>
      <div><span class="q-tile__num q-num">${g.current}%</span> <span class="q-tile__of">goal ${g.target}%</span></div>
      <div class="q-bar" aria-hidden="true"><span style="width:${g.current}%"></span></div>
      <p class="q-tile__def"><span class="q-flag q-flag--${g.status === "on_track" ? "ok" : g.status === "at_risk" ? "warn" : "stop"}">${esc(g.status.replace("_", " "))}</span> ${esc(g.status_rule.split(".")[0])}.</p>
      <span class="q-tile__stamp q-num">Measured ${plain(g.as_of)} · owner: ${esc(ROLE[g.owner_role] || g.owner_role)}</span></div>`;
  $("#tiles").innerHTML = html;
}

function cardHTML(c) {
  const refs = [...new Set(c.signal_ids.flatMap((id) => (STATE.signals[id] ? [] : [])))];
  const people = [...new Set((c.actions || []).map((a) => a.person_ref).filter(Boolean))];
  const sources = c.signal_ids.map((id) => STATE.signals[id]).filter(Boolean);
  const owners = [...new Set(sources.map((x) => x.owner_role).filter(Boolean))];
  const changePill = c.change === "New" ? `<span class="e-pill e-pill--new">New since last check</span>` : c.change === "Escalated" ? `<span class="e-pill e-pill--up">More urgent than before</span>` : c.change === "Unchanged" ? `<span class="e-pill">Still open</span>` : "";
  const who = c.handled_by === "claude" ? `<span class="q-flag q-flag--claude">Draft ready for you</span>` : `<span class="q-flag q-flag--person">A person decides</span>`;
  const actions = (c.actions || []).map((a, i) => {
    if (a.kind === "draft_message" && a.person_ref) return `<button class="q-btn q-btn--primary" data-act="draft" data-card="${c.id}" data-ref="${esc(a.person_ref)}" data-purpose="${esc(a.purpose || "direct_reply")}">${esc(a.label || "Draft message")}</button>`;
    if (a.kind === "ask_claude") return `<button class="q-btn q-btn--dark" data-act="ask" data-card="${c.id}">✦ ${esc(a.label || "Ask Claude")}</button>`;
    if (a.kind === "assign_owner") return `<button class="q-btn q-btn--quiet" data-act="assign" data-card="${c.id}" data-owner="${esc(a.owner_role || "")}">${esc(a.label || "Assign")}</button>`;
    return "";
  }).join("");
  const hasAsk = (c.actions || []).some((a) => a.kind === "ask_claude");
  return `
  <article class="e-card" data-sev="${c.severity}" id="card-${c.id}">
    <div class="e-meta">${changePill}${who}<span class="e-src">${c.source === "claude" ? "✦ Explained by Claude" : "Found by an automatic check"}${c.confidence && c.confidence !== "high" ? ` · ${esc(c.confidence)} confidence` : ""}</span></div>
    <h3>${plain(c.title)}</h3>
    ${c.what_this_means ? `<p class="e-explain"><strong>What this means</strong>${plain(c.what_this_means)}</p>` : ""}
    <p>${plain(c.problem)}</p>
    ${c.why_it_matters ? `<p class="e-why">${plain(c.why_it_matters)}</p>` : ""}
    <div class="e-fix"><strong>What to do${owners.length ? " · " + esc(owners.map((o) => ROLE[o] || o).join(", ")) : ""}</strong>${plain(c.fix)}</div>
    ${c.guidance?.length ? `<ul class="e-guidance">${c.guidance.map((g) => `<li>${plain(g)}</li>`).join("")}</ul>` : ""}
    ${c.severity_change_reason ? `<p class="e-note">Severity: ${esc(c.severity_change_reason)}</p>` : ""}
    <div class="e-actions">${actions}${hasAsk ? "" : `<button class="q-btn q-btn--dark" data-act="ask" data-card="${c.id}">✦ Ask Claude</button>`}
      <button class="q-btn q-btn--quiet" data-act="done" data-card="${c.id}">Mark done</button></div>
    ${c.follow_ups?.length ? `<div class="e-followups">${c.follow_ups.map((q) => `<button class="e-chip" data-act="ask" data-card="${c.id}" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>` : ""}
    <details class="e-more"><summary>Where this comes from</summary>
      <p class="e-src">${sources.map((s) => `Data: ${esc(s.source)}, checked ${plain(s.as_of)}`).join("<br>")}</p>
      ${people.length ? `<div class="e-refs">${people.map((r) => `<span class="e-ref" title="${esc(refName(r) || "")}">${esc(r)}${refName(r) ? " · " + esc(refName(r)) : ""}</span>`).join("")}</div>` : ""}
    </details>
  </article>`;
}

// ------------------------------------------------------------------ panel: Ask Claude and drafts
function openPanel(card, kicker) {
  PANEL = { card, history: [] };
  $("#panel-kicker").textContent = kicker;
  $("#panel-title").textContent = card.title;
  $("#panel-body").innerHTML = "";
  $("#panel").setAttribute("aria-hidden", "false");
  $("#scrim").hidden = false;
}
function closePanel() { $("#panel").setAttribute("aria-hidden", "true"); $("#scrim").hidden = true; PANEL = null; }
const findCard = (id) => STATE.briefing.cards.find((c) => c.id === id);

async function ask(cardId, question) {
  const card = findCard(cardId);
  if (!PANEL || PANEL.card.id !== cardId) openPanel(card, "✦ Ask Claude");
  $("#ask-form").hidden = false;
  if (!STATE.claude) { $("#panel-body").innerHTML = `<p class="e-error">Claude isn't connected. Set ANTHROPIC_API_KEY in the terminal and restart the dash.</p>`; return; }
  if (!question) { $("#ask-input").focus(); if (!PANEL.history.length) $("#panel-body").innerHTML = suggestHTML(card); return; }
  const body = $("#panel-body");
  body.insertAdjacentHTML("beforeend", `<div class="e-q">${esc(question)}</div><div class="e-loading-row" id="thinking"><span class="e-spinner e-spinner--ink"></span>Claude is looking this up. This can take 10 to 30 seconds.</div>`);
  const askBtn = $("#ask-form button"); askBtn.classList.add("is-busy"); $("#ask-input").disabled = true;
  body.scrollTop = body.scrollHeight;
  try {
    const res = await api("/api/ask", { card_id: cardId, question, history: PANEL.history });
    PANEL.history.push({ q: question, a: res.answer });
    $("#thinking").outerHTML = answerHTML(res, cardId);
  } catch (e) { $("#thinking").outerHTML = `<p class="e-error">${esc(e.message)}</p>`; }
  askBtn.classList.remove("is-busy"); $("#ask-input").disabled = false;
  body.scrollTop = body.scrollHeight;
  refreshFoot();
}

const suggestHTML = (card) => `<p class="e-note">Ask anything about this item. Claude can look up people, open tasks and onboarding steps, but can't change data or send anything.</p>
  <div class="e-followups">${(card.follow_ups?.length ? card.follow_ups : ["Who is affected, and what does each need?", "Which open task fits best?", "What should happen first?"])
    .map((q) => `<button class="e-chip" data-act="ask" data-card="${card.id}" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>`;

// Generative UI: each block type maps to a design-system component.
function blockHTML(b) {
  if (b.type === "stat") return `<div class="q-tile"><span class="q-eyebrow">${esc(b.label)}</span><div><span class="q-tile__num q-num">${esc(b.value)}</span>${b.of ? ` <span class="q-tile__of q-num">${esc(b.of)}</span>` : ""}</div>${b.definition ? `<p class="q-tile__def">${esc(b.definition)}</p>` : ""}${b.as_of ? `<span class="q-tile__stamp">${esc(b.as_of)}</span>` : ""}</div>`;
  if (b.type === "table" && b.columns) return `<div class="q-table-wrap"><table class="q-table"><thead><tr>${b.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${(b.rows || []).map((r) => `<tr>${r.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  if (b.type === "people" && b.people) return `<ul class="e-guidance">${b.people.map((p) => `<li>${plain(p.person_ref)}: ${plain(p.note)}</li>`).join("")}</ul>`;
  if (b.type === "steps" && b.steps) return `<ol class="e-guidance">${b.steps.map((s) => `<li>${plain(s)}</li>`).join("")}</ol>`;
  return b.text ? `<p>${plain(b.text)}</p>` : "";
}
function answerHTML(res, cardId) {
  const a = res.answer, act = a.suggested_action;
  const btn = act && act.kind === "draft_message" && act.person_ref
    ? `<button class="q-btn q-btn--primary" data-act="draft" data-card="${cardId}" data-ref="${esc(act.person_ref)}" data-purpose="${esc(act.purpose || "direct_reply")}">${esc(act.label || "Draft message")}</button>` : "";
  return `<div class="e-a"><span class="q-flag q-flag--claude">Claude${res.tools_used.length ? ` · looked up ${esc([...new Set(res.tools_used)].join(", "))}` : ""}</span>
    ${a.blocks.map(blockHTML).join("")}${btn}
    <div class="e-followups">${a.follow_ups.map((q) => `<button class="e-chip" data-act="ask" data-card="${cardId}" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>
    <span class="e-src">${esc(res.cost.model)} · ${res.cost.calls} call${res.cost.calls > 1 ? "s" : ""} · $${res.cost.usd.toFixed(4)}</span></div>`;
}

async function draft(cardId, ref, purpose) {
  const card = findCard(cardId);
  const keep = PANEL && PANEL.card.id === cardId ? PANEL.history : [];
  openPanel(card, "Draft for your review");
  PANEL.history = keep;
  $("#ask-form").hidden = true;
  $("#panel-body").innerHTML = `<div class="e-loading-row"><span class="e-spinner e-spinner--ink"></span>${STATE.claude ? "Claude is writing a draft. This takes a few seconds." : "Preparing a template"}</div>`;
  try {
    const last = PANEL?.history?.length ? PANEL.history[PANEL.history.length - 1].a.blocks.map((b) => [b.text, ...(b.rows || []).map((r) => r.join(" | ")), ...(b.people || []).map((x) => x.person_ref + ": " + x.note), ...(b.steps || [])].filter(Boolean).join("\n")).join("\n") : null;
    const d = await api("/api/draft", { card_id: cardId, person_ref: ref, purpose, context: last });
    $("#panel-body").innerHTML = draftHTML(d);
    PANEL.draft = d;
  } catch (e) { $("#panel-body").innerHTML = `<p class="e-error">${esc(e.message)}</p>`; }
  refreshFoot();
}
function draftHTML(d) {
  if (d.state === "blocked") return `<article class="q-draft" data-state="blocked">
    <dl class="q-draft__meta"><dt>Status</dt><dd><span class="q-flag q-flag--stop">Blocked by their choice</span></dd></dl>
    <div class="q-draft__body"><p style="margin:0">${plain(d.reason)} So QWELL won't send this kind of message to them.</p></div>
    <div class="q-draft__foot">${(d.allowed || []).map((p) => `<button class="q-btn q-btn--dark" data-act="draft" data-card="${PANEL.card.id}" data-ref="${esc(PANEL.lastRef)}" data-purpose="${esc(p)}">Write ${esc(PURPOSE[p] || p)} instead</button>`).join("")}</div></article>`;
  return `<article class="q-draft" id="draft" data-state="draft">
    <dl class="q-draft__meta"><dt>To</dt><dd>${esc(d.person_ref)} · ${esc(d.to)}</dd><dt>Kind of message</dt><dd>${esc(PURPOSE[d.purpose] || d.purpose)} · ${esc(d.channel)}</dd>
      <dt>Status</dt><dd><span class="q-flag q-flag--draft" id="draft-flag">Draft, not sent</span> ${d.by === "claude" ? `<span class="q-flag q-flag--claude">Written by Claude</span>` : ""}</dd></dl>
    <div class="q-draft__body">
      <label for="d-subject" class="q-eyebrow">Subject</label><input id="d-subject" class="q-input" value="${esc(d.subject)}">
      <label for="d-body" class="q-eyebrow" style="display:block;margin-top:var(--q-s3)">Message, editable</label>
      <textarea id="d-body" class="q-input" rows="9" style="margin-top:var(--q-s2)">${esc(d.body)}</textarea>
      <p class="q-draft__optout">${esc(d.optout)}</p>
      <p class="e-note">Why this: ${esc(d.reason)}</p></div>
    <div class="q-draft__foot"><span class="q-muted">A person approves it. It's recorded, never delivered.</span>
      <button class="q-btn q-btn--primary" data-act="approve">Approve draft</button></div></article>`;
}
async function approveDraft() {
  const d = PANEL.draft;
  const payload = { ...d, subject: $("#d-subject").value, body: $("#d-body").value };
  try {
    const res = await api("/api/approve", payload);
    $("#draft").dataset.state = "approved";
    const f = $("#draft-flag"); f.className = "q-flag q-flag--ok"; f.textContent = "Approved, recorded not sent";
    toast("Draft approved and recorded in the outbox" + (res.warnings?.length ? ` (${res.warnings.length} warning${res.warnings.length > 1 ? "s" : ""})` : ""));
    setTimeout(load, 1500);
  } catch (e) { toast(e.message); }
}
async function refreshFoot() { try { STATE = await api("/api/state"); render(); } catch (e) {} }

// ------------------------------------------------------------------ events
const busyBtn = (btn, label) => { if (!btn || !btn.classList.contains("q-btn")) return () => {}; const old = btn.textContent; btn.classList.add("is-busy"); btn.textContent = label; return () => { btn.classList.remove("is-busy"); btn.textContent = old; }; };
document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("[data-act]"); if (!t) return;
  if (t.dataset.act === "approve") { const done = busyBtn(t, "Recording"); await approveDraft(); return done(); }
  if (t.dataset.act === "done") { busyBtn(t, "Marking"); }
  const { act, card, q, ref, purpose, owner } = t.dataset;
  if (act === "ask") return ask(card, q);
  if (act === "draft") { if (PANEL) PANEL.lastRef = ref; else setTimeout(() => PANEL && (PANEL.lastRef = ref)); return draft(card, ref, purpose).then(() => PANEL && (PANEL.lastRef = ref)); }
  if (act === "approve") return approveDraft();
  if (act === "assign") { toast(`Assigned to ${owner || "an owner"}. They see it on their next refresh.`); return; }
  if (act === "done") { await api("/api/card", { card_id: card, action: "done" }); toast("Marked done. It comes back if the data still shows it next refresh."); return load(); }
});
$("#ask-form").addEventListener("submit", (e) => { e.preventDefault(); const q = $("#ask-input").value.trim(); if (q && PANEL) { $("#ask-input").value = ""; ask(PANEL.card.id, q); } });
$("#panel-close").onclick = closePanel; $("#scrim").onclick = closePanel;
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePanel(); });
$("#refresh").onclick = async () => { await api("/api/refresh", { force: true }); STATE.refreshing = true; render(); setTimeout(load, 600); };
$("#jump").onchange = async (e) => {
  const v = e.target.value; if (!v) return;
  try {
    await api("/api/clock", v === "__reset" ? { reset: true } : { to: v });
    STATE.refreshing = true; render();
    setTimeout(load, 800);
  } catch (err) { toast(err.message); }
};
load();
setInterval(() => { if (!PANEL) load(); }, 10000);
