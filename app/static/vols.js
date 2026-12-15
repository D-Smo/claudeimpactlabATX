/* Steps 3 and 4: volunteer triage and Clayton's digest. */
let VOLS = null;
window.loadVols = async function(){
  const d = await api("/api/vols");
  if(d.__err) return;
  VOLS = d;
  const A = await api("/api/alex");
  const need = d.cards.filter(c => c.status === "new").length;
  const approved = d.cards.filter(c => c.decision).length;
  const rec = (d.outbox.items || d.outbox.recorded || []).length, sup = (d.outbox.suppressed || []).length;
  $("#vols").innerHTML = `
    ${d.as_of < "2026-12-14" ? `<div class="warn" style="margin-bottom:12px">The scenario clock is at ${esc(d.as_of)}. Signups only show once they've arrived: press <b>Jump to Dec 14</b> to see the full queue.</div>` : ""}
    <div class="stats">
      <div class="stat accent"><b>${d.unanswered}</b><span>Signups with no reply (status new)</span></div>
      <div class="stat"><b>${need}</b><span>People to answer (duplicates merged)</span></div>
      <div class="stat"><b>${d.opportunities_open}</b><span>Open first tasks</span></div>
      <div class="stat"><b>${approved}</b><span>Approved by a person this session</span></div>
      <div class="stat"><b>${rec} / ${sup}</b><span>Outbox recorded / suppressed</span></div>
    </div>
    ${alexCard(A)}
    <div class="card"><div class="row" style="justify-content:space-between">
      <div><h2 style="margin:0">Crisis screen</h2><div class="note">Every signup is screened. Paste any incoming message to test it. The desk never counsels anyone.</div></div>
      <span class="cost">Model calls this run: 0 · tokens 0 · $0.00</span></div>
      <div class="row" style="margin-top:8px"><input id="screenText" placeholder="Paste a message to screen" style="flex:1"><button class="btn ghost" onclick="screenMsg()">Screen</button></div>
      <div id="screenOut"></div></div>
    ${d.cards.map(volCard).join("")}
    <div class="card"><h2>Whole pipeline as of ${esc(d.pipeline.as_of || d.as_of)}</h2>
      <div class="note" style="margin-bottom:8px">${Object.entries(d.pipeline.counts||{}).map(([k,v]) => esc(k.replace("_"," ")) + ": <b>" + v + "</b>").join(" · ")} (from GET /org/activation)</div>
      <details><summary class="note" style="cursor:pointer">Show all ${(d.pipeline.items||[]).length} people</summary>
      <table><tr><th>Person</th><th>Status</th><th>Signed up</th><th>First task</th><th>Days to first task</th></tr>
      ${(d.pipeline.items||[]).map(p => `<tr><td>${esc(p.person_ref)}</td><td>${esc(p.status)}</td><td>${esc(p.signed_up)}</td><td>${esc(p.first_task_on||"")}</td><td>${p.days_to_first_task ?? ""}</td></tr>`).join("")}</table></details></div>`;
};
function flagHtml(f){ return `<span class="chip ${f.kind}" style="margin:2px 4px 2px 0">${esc(f.text)}</span>`; }
function consentLine(c){
  const p = c.prefs.found ? `GREATER record ${esc(c.prefs.entity_id)}: volunteer asks <b>${esc(c.prefs.by_purpose.volunteer_asks)}</b>, appeals <b>${esc(c.prefs.by_purpose.fundraising_appeals)}</b>${c.prefs.do_not_contact ? ", <b>do not contact</b>" : ""}.`
                          : `No GREATER preference record yet (checked /contact-preferences).`;
  return `<div class="note">Consent checked. ${p} Signup form allows: ${c.form_consent.map(esc).join(", ") || "nothing"}.</div>`;
}
function volCard(c){
  const id = c.person_ref;
  const head = `<div class="row" style="justify-content:space-between"><h3 style="margin:0">${esc(c.first_name)} ${esc(c.last_initial)}. <span class="note">· ${c.ids.map(esc).join(" + ")} · ${esc(c.status)} · signed up ${esc(c.submitted)}${c.waited_days != null ? " · waited " + c.waited_days + " days" : ""}</span></h3>
     ${c.decision ? `<span class="chip ok">${c.decision.action === "routed" ? "Routed to " + esc(c.decision.to) : "Approved · task " + esc(c.decision.opp_id) + " · outbox " + esc((c.decision.outbox||{}).id || c.decision.outbox_status)}</span>` : ""}</div>`;
  const said = `<div class="src" style="font-family:inherit;margin-top:8px"><b>Skills:</b> ${esc(c.skills)}\n<b>Time:</b> ${esc(c.availability)}\n<b>Interests:</b> ${esc(c.interests)}\n<b>ZIP:</b> ${esc(c.zip)} · <b>prefers</b> ${esc(c.preferred_contact)}${c.notes ? "\n<b>Lead's note:</b> " + esc(c.notes) : ""}</div>`;
  const flags = `<div style="margin-top:8px">${c.flags.map(flagHtml).join("")}</div>`;
  let act = "";
  if(c.action === "crisis"){
    act = `<div class="alert"><b>Hand to a person now.</b> No draft. Resources to share:<ul>${c.resources.map(r => "<li>"+esc(r)+"</li>").join("")}</ul></div>`;
  } else if(c.action === "route"){
    act = `<div class="good">No volunteer reply. This goes to the Chief Revenue Officer as a partner inquiry.</div>
      ${c.decision ? "" : `<div class="row" style="margin-top:8px"><button class="btn" onclick="routeVol('${id}')">Hand to CRO</button></div>`}`;
  } else if(c.action === "hold"){
    act = `<div class="warn"><b>No message drafted.</b> A person keeps this one.</div>`;
  } else {
    const opts = c.options.map(o => `<option value="${esc(o.opp_id)}" ${o.opp_id === c.opp_id ? "selected" : ""}>${esc(o.opp_id)} · ${esc(o.title)} (${o.minutes} min${o.remote ? ", remote" : ""})</option>`).join("");
    act = `<div style="margin-top:10px"><label class="note"><b>Suggested first task</b> (open, not past due)</label>
        <select id="opp-${id}" ${c.decision ? "disabled" : ""} onchange="swapTask('${id}')">${opts}</select>
        <div class="good" id="why-${id}"><b>Why it fits:</b> ${esc(c.reason)}.</div></div>
      <div style="margin-top:10px"><label class="note"><b>Draft reply</b> · ${c.channel === "sms" ? "text message (they prefer texts)" : "email"} · ${c.lang === "es" ? "en español" : "English"} · purpose volunteer_asks · editable</label>
        ${c.channel === "email" ? `<input id="subj-${id}" value="${esc(c.subject)}" ${c.decision ? "disabled" : ""} style="margin-bottom:6px">` : ""}
        <textarea id="body-${id}" style="min-height:220px" ${c.decision ? "disabled" : ""}>${esc(c.body)}</textarea></div>
      ${c.decision ? "" : `<div class="row" style="margin-top:8px"><button class="btn pink" onclick="approveVol('${id}')">Approve: record task + put in outbox</button><span class="note">Nothing is delivered. The mock outbox records it.</span></div>`}`;
  }
  return `<div class="card" id="card-${id}">${head}${flags}${said}${consentLine(c)}${act}</div>`;
}
window.swapTask = function(id){
  const c = VOLS.cards.find(x => x.person_ref === id), o = c.options.find(x => x.opp_id === $("#opp-"+id).value);
  $("#why-"+id).innerHTML = `<b>Why it fits:</b> ${esc(o.why)}.`;
  const b = $("#body-"+id);
  b.value = b.value.replace(c.reason_title_cache || c.options.find(x => x.opp_id === c.opp_id).title, o.title).replace(c.reason, o.why);
  c.reason = o.why; c.reason_title_cache = o.title; c.opp_id = o.opp_id;
};
window.approveVol = async function(id){
  const c = VOLS.cards.find(x => x.person_ref === id);
  const r = await api("/api/vols/approve", {person_ref:id, ids:c.ids, opp_id:$("#opp-"+id).value, channel:c.channel,
      subject: c.channel === "email" ? $("#subj-"+id).value : "", body:$("#body-"+id).value});
  if(!r.__err){ const w = ((r.decision.outbox||{}).warnings||[]); toast("Recorded " + ((r.decision.outbox||{}).id||"") + (w.length ? " · outbox note: " + w[0].split(":")[0].replace(/_/g," ") + " (consent is from the signup form)" : " · no warnings")); }
  loadVols();
};
window.routeVol = async function(id){ await api("/api/vols/approve", {person_ref:id, action:"route"}); toast("Handed to the CRO. No volunteer reply."); loadVols(); };
window.screenMsg = async function(){
  const r = await api("/api/vols/screen", {text: $("#screenText").value});
  $("#screenOut").innerHTML = r.crisis ? `<div class="alert"><b>${esc(r.say)}</b><ul>${r.resources.map(x => "<li>"+esc(x)+"</li>").join("")}</ul></div>`
                                       : `<div class="good">No crisis signs found. It still goes through a person before any reply.</div>`;
};

/* ---------------- digest ---------------- */
window.loadDigest = async function(){
  const d = await api("/api/digest");
  if(d.__err) return;
  const c = d.counts, li = a => a.length ? `<ul>${a.map(x => "<li>"+esc(x)+"</li>").join("")}</ul>` : `<p class="note">None.</p>`;
  $("#digest").innerHTML = `
  <div class="card" style="max-width:880px">
    <div class="row" style="justify-content:space-between"><span class="chip lav">Monday digest · for ${esc(d.for)}</span><span class="cost">Built from GET /org/activation?as_of=${esc(d.as_of)} · 0 tokens · $0.00</span></div>
    <h1 style="margin-top:10px">${d.unanswered} signups still have no reply</h1>
    <p class="lede" style="margin-bottom:12px">As of the end of Sunday, December 13. The oldest has waited since ${esc(d.oldest_unanswered)}. People who did a first task took a median of <b>${d.median_days_to_first_task} days</b> to get there (${d.first_task_people} people).</p>
    <div class="stats">
      <div class="stat"><b>${c.active}</b><span>Active</span></div><div class="stat"><b>${c.inactive}</b><span>Inactive</span></div>
      <div class="stat accent"><b>${c.never_activated}</b><span>Never activated</span></div><div class="stat"><b>${c.paused}</b><span>Paused</span></div>
      <div class="stat"><b>${c.withdrawn}</b><span>Withdrawn</span></div><div class="stat"><b>${d.pipeline}</b><span>In the pipeline</span></div>
    </div>
    <div class="good" style="margin-bottom:16px">Counts match GET /org/activation?as_of=${esc(d.as_of)} exactly; they're read from it, not retyped.</div>
    <h2>Needs a person this week</h2>
    <table><tr><th>Owner</th><th>Decision</th></tr>${d.decisions.map(x => `<tr><td><span class="chip ${x.owner === "CRO" ? "rose" : x.owner === "CEO" ? "lav" : "rev"}">${esc(x.owner === "ops_lead" ? "Ops Lead" : x.owner)}</span></td><td>${esc(x.text)}</td></tr>`).join("")}</table>
    <h2 style="margin-top:20px">Quiet stalls</h2>
    <div class="grid2">
      <div><h3>Signed up Sept/Oct, never answered (${d.stalls.never_answered_sep_oct.length})</h3>${li(d.stalls.never_answered_sep_oct)}
           <h3>Placed, no follow-up (${d.stalls.placed_no_follow_up.length})</h3>${li(d.stalls.placed_no_follow_up)}
           <h3>Workspace invite never sent (${d.stalls.no_workspace_invite.length})</h3>${li(d.stalls.no_workspace_invite)}</div>
      <div><h3>Agreement unsigned 12+ days (${d.stalls.agreements_unsigned_12_plus.length})</h3>${li(d.stalls.agreements_unsigned_12_plus)}</div>
    </div>
    <h2 style="margin-top:8px">Held on purpose</h2>${li(d.held_on_purpose)}
    <h2>Done at the desk this session</h2>${d.desk_this_session.length ? li(d.desk_this_session.map(x => `${x.ref}: ${x.action}${x.opp_id ? " · " + x.opp_id : ""}${x.to ? " to " + x.to : ""}`)) : `<p class="note">Nothing approved yet.</p>`}
    <p class="note">Time saved is an estimate, not a measurement: ${d.estimates.minutes_per_signup_by_hand} min per signup by hand and ${d.estimates.leadership_minutes_per_10_signups} leadership minutes per 10 signups are unverified planning guesses from baseline.json.</p>
  </div>`;
};

function alexCard(A){
  if(!A || !A.visible) return "";
  const said = A.said.map(x => `<li><b>${esc(x.at.slice(0,10))}</b> · ${esc(x.source)}: "${esc(x.text)}"</li>`).join("");
  return `<div class="card" style="border:2px solid var(--pink)" id="card-SU-ALEX">
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">Alex R. (they/them) · SU-ALEX · the plan follows what Alex said</h2>
      <span class="chip ${A.changed ? "dup" : "ok"}">${A.minutes_per_week} min a week${A.changed ? " · changed" : ""}</span></div>
    <ul class="note" style="margin:8px 0">${said}</ul>
    ${A.changed ? `<div class="warn">Alex's time dropped from 40 to about ${A.minutes_per_week} minutes a week, so the desk only suggests editing tasks of ${A.minutes_per_week} minutes or less.</div>` : ""}
    ${A.assigned.length ? `<div class="good">Already recorded for Alex: ${A.assigned.map(esc).join(", ")}</div>` : ""}
    ${A.pick ? `<div class="good"><b>Suggested:</b> ${esc(A.pick.opp_id)} · ${esc(A.pick.title)} (${A.pick.minutes_needed} min, online, due ${esc(A.pick.due)}). Fits: editing, and within ${A.minutes_per_week} minutes a week.</div>
      <input id="subj-SU-ALEX" value="${esc(A.subject)}" style="margin:8px 0 6px"><textarea id="body-SU-ALEX" style="min-height:200px">${esc(A.body)}</textarea>
      <div class="row" style="margin-top:8px"><button class="btn pink" onclick="approveAlex('${esc(A.pick.opp_id)}')">Approve: record task + put in outbox</button>
      <span class="note">Volunteer asks are opted in. Fundraising appeals have nothing to do with this message.</span></div>`
      : `<div class="warn">No open editing task fits ${A.minutes_per_week} minutes right now. Nothing is drafted, and a person decides.</div>`}
  </div>`;
}
window.approveAlex = async function(opp){
  const r = await api("/api/vols/approve", {person_ref:"SU-ALEX", ids:["SU-ALEX"], opp_id:opp, channel:"email", subject:$("#subj-SU-ALEX").value, body:$("#body-SU-ALEX").value});
  if(!r.__err) toast("Recorded " + ((r.decision.outbox||{}).id||"") + " for Alex");
  loadVols();
};
