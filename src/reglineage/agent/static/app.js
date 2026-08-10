const params = new URLSearchParams(location.search);
const presenter = params.get('demo') === '1';
const tabs = ['session', 'change', 'repair', 'evidence'];
const POLL_MS = 1000;
let activeTab = tabs.includes(params.get('view')) ? params.get('view') : 'session';
let consoleState = null;
let stateRevision = '';
let pollTimer = null;
let pollController = null;
let pollFailures = 0;
let decisionInFlight = false;
let unloading = false;

const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
}[char]));
const short = value => value ? `${String(value).slice(0, 10)}…${String(value).slice(-6)}` : '—';
const fact = (label, value, className = '') =>
  `<div><span>${esc(label)}</span><strong class="${className}">${esc(value ?? '—')}</strong></div>`;
const fullHash = (label, value) => value
  ? `<div class="evidence-item"><strong>${esc(label)}</strong><div class="hash-row"><code>${esc(value)}</code><button class="copy-button" data-copy="${esc(value)}" type="button">Copy</button></div></div>`
  : '';
const stageHash = (label, value) => value
  ? `<div class="stage-hash"><span>${esc(label)}</span><code title="${esc(value)}">${esc(presenter ? short(value) : value)}</code><button class="copy-button" data-copy="${esc(value)}" type="button">Copy full</button></div>`
  : '';
const statusClass = value => {
  if (['ACTIVE', 'APPROVED', 'BOUND', 'COMPLETE', 'VERIFIED', 'PASS'].includes(value)) return 'status-verified';
  if (['SUSPENDED', 'REJECTED', 'FAILED', 'INCOHERENT', 'MISMATCH'].includes(value)) return 'status-invalid';
  return 'status-pending';
};
const dialogsOpen = () => Boolean(document.querySelector('dialog[open]'));

if (presenter) document.body.classList.add('presenter');

async function api(path, options = {}) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || response.statusText);
  return data;
}

function preserveUrl() {
  const url = new URL(location.href);
  url.searchParams.set('view', activeTab);
  if (presenter) url.searchParams.set('demo', '1');
  history.replaceState({}, '', url);
}

function emitVisualState() {
  const repair = consoleState?.views?.repair || {};
  const phase = {session: 'intent', change: 'plan', repair: 'execution', evidence: 'publication'}[activeTab];
  const detail = {
    state: consoleState?.status || 'LOADING',
    view: activeTab,
    scene: phase,
    repairState: repair.state || 'NOT_AVAILABLE',
    replacementActive: repair.replacement?.state === 'ACTIVE',
    configured: consoleState?.status === 'READY',
    hasIntent: consoleState?.status === 'READY',
    hasPlan: consoleState?.status === 'READY' && activeTab !== 'session',
    hasExecution: consoleState?.status === 'READY' && ['repair', 'evidence'].includes(activeTab),
    hasPublication: consoleState?.status === 'READY' && activeTab === 'evidence',
    verified: consoleState?.views?.evidence?.publication?.readback_status === 'VERIFIED',
  };
  window.reglineageVisualState = detail;
  window.dispatchEvent(new CustomEvent('reglineage:state', {detail}));
}

function renderTabs() {
  document.querySelectorAll('[role="tab"]').forEach(button => {
    const selected = button.dataset.tab === activeTab;
    button.setAttribute('aria-selected', String(selected));
    button.tabIndex = selected ? 0 : -1;
    if (selected) $('#stage').setAttribute('aria-labelledby', button.id);
  });
}

function readinessList(readiness) {
  return (readiness?.checks || []).map(item =>
    `<li><strong class="${statusClass(item.status)}">${esc(item.status)}</strong><span>${esc(item.name)}</span></li>`
  ).join('');
}

function unconfigured() {
  const preparation = consoleState?.preparation || {};
  return `<div class="scene fail-closed unconfigured-scene">
    <p class="kicker status-invalid">Durable console ${esc(consoleState?.status || 'UNAVAILABLE')}</p>
    <h1>The demo runtime is not ready.</h1>
    <p class="lede">${esc(consoleState?.reason || 'Prepare the deterministic taxi runtime before opening this secondary surface.')}</p>
    <div class="unconfigured-grid">
      <div><span>Exact preparation</span><pre>${esc(preparation.command || '')}</pre><button class="copy-button" data-copy="${esc(preparation.command || '')}" type="button">Copy command</button></div>
      <div><span>Required durable state</span><ul class="readiness-list">${readinessList(consoleState?.readiness)}</ul></div>
    </div>
    <p class="truth-note">${esc(preparation.result || '')} Local console polling is not DataHub CDC.</p>
  </div>`;
}

function renderSession(view) {
  const affected = view.capabilities?.[0]?.affected || 'NOT_ISSUED';
  const unrelated = view.capabilities?.[0]?.unrelated_control || 'NOT_ISSUED';
  const client = view.analysis_client_attribution;
  const orchestrator = view.repair_orchestrator_attribution;
  const dataset = view.dataset || {};
  return `<div class="scene session-scene">
    <p class="kicker">Terminal-first governed session</p>
    <h1>${esc(view.question)}</h1>
    <p class="lede">The MCP terminal remains the product workflow. This browser is its read-only evidence projection and separate decision boundary.</p>
    <div class="controls-grid session-controls">
      <div class="control-card" data-tone="verified"><span>Historical replay</span><strong>${esc(Number(dataset.row_count || 0).toLocaleString())} trips</strong><p>${esc(dataset.source_truth)} source · ${esc(dataset.emission_truth)} emissions</p></div>
      <div class="control-card" data-tone="${affected === 'ACTIVE' ? 'verified' : 'invalid'}"><span>Zone capability</span><strong>zone-v1 · ${esc(affected)}</strong><p>${esc(view.registered_tool)}</p></div>
      <div class="control-card" data-tone="verified"><span>Overall fallback</span><strong>overall-v1 · ${esc(unrelated)}</strong><p>${esc(view.unrelated_tool)}</p></div>
    </div>
    <div class="facts session-facts">
      ${fact('Analysis / MCP client', client ? `${client.client_kind} · ${client.client_id}` : 'NOT_AVAILABLE')}
      ${fact('Repair orchestrator', orchestrator?.client_id || 'NOT_ACTIVE')}
      ${fact('DataHub mode', view.modes?.datahub_mode)}
      ${fact('Evidence mode', view.modes?.evidence_mode)}
    </div>
    <div class="stage-hashes">${stageHash('Source checksum', dataset.source_sha256)}${stageHash('Run identity', view.run_identity)}</div>
    <p class="truth-labels">${(view.truth_labels || []).map(item => `<span>${esc(item)}</span>`).join('')}</p>
  </div>`;
}

function snapshotCard(snapshot, tone) {
  if (!snapshot) return '';
  return `<div class="snapshot-card" data-tone="${tone}"><span>${esc(snapshot.label)}</span><strong>${esc(snapshot.processing_modes?.join(', ') || 'NOT_AVAILABLE')}</strong><p>${esc(short(snapshot.snapshot_hash))} · ${esc(snapshot.truth_label)}</p></div>`;
}

function renderChange(view) {
  const blast = view.blast_radius || {};
  const stop = view.selective_stop || {};
  const affected = stop.affected || view.affected_lease || {};
  const unrelated = stop.unrelated || view.unrelated_lease || {};
  const chronology = (view.chronology || []).map(item => `
    <div class="chronology-step"><span>${esc(item.label)}</span><strong class="${statusClass(item.state)}">${esc(item.state)}</strong><code title="${esc(item.id || '')}">${esc(short(item.id))}</code></div>`).join('');
  return `<div class="scene change-scene ${view.state === 'OBSERVED' ? '' : 'fail-closed'}">
    <p class="kicker status-invalid">PULocationID restriction ${esc(view.state)} · ${esc(stop.label)}</p>
    <h1 class="selective-stop"><span>${esc(affected.label)} → ${esc(affected.state)}</span><span>${esc(unrelated.label)} → ${esc(unrelated.state)}</span></h1>
    <p class="lede">${esc(view.message)} Current zone lifecycle state: ${esc(stop.current_affected_state || affected.state)}.</p>
    <div class="chronology" aria-label="Observed delivered bound chronology">${chronology || '<p>No durable event chronology is available.</p>'}</div>
    <div class="facts change-facts">
      ${fact('Affected tool', blast.affected_tools?.join(', ') || '—')}
      ${fact('Field', blast.affected_fields?.join(', ') || '—')}
      ${fact('Boundaries', blast.affected_boundaries?.join(', ') || '—')}
      ${fact('Source / effect', blast.source ? `${blast.source} · ${blast.effect}` : '—')}
    </div>
    <div class="snapshot-grid">
      ${snapshotCard(view.injected_before, 'neutral')}
      ${snapshotCard(view.observed_restriction, 'invalid')}
      ${snapshotCard(view.current_governance, view.current_governance?.label === 'RESTRICTED_CURRENT' ? 'invalid' : 'verified')}
    </div>
    <div class="stage-hashes">${stageHash('Event hash', blast.event_hash)}${stageHash('Restoration receipt', view.restoration?.receipt_hash)}</div>
  </div>`;
}

function renderRepair(view) {
  const proposal = view.proposal;
  const review = view.review;
  const gates = (view.gates || []).map(item => `
    <div class="gate"><span>${esc(item.label)}</span><strong class="${statusClass(item.state)}">${esc(item.state)}</strong><p>${esc(item.detail)}</p></div>`).join('');
  const action = view.next_terminal_action || {};
  return `<div class="scene repair-scene ${['REPAIR_INCOMPLETE', 'REJECTED'].includes(view.state) ? 'fail-closed' : ''}">
    <p class="kicker ${statusClass(view.state)}">${esc(view.state)}</p>
    <h1>${esc(view.headline)}</h1>
    <p class="lede">The browser records one exact decision only. Repair, database mutation, publication, readback, and activation stay in the governed terminal.</p>
    <div class="gate-sequence" aria-label="Repair and publication gates">${gates}</div>
    <div class="repair-brief">
      ${fact('Candidate', view.candidate_status)}
      ${fact('Current decision', review ? `${review.approval_kind} · ${review.decision?.state}` : 'NOT_REACHED')}
      ${fact('Replacement', view.replacement ? `${view.replacement.tool_id} · ${view.replacement.state}` : 'NOT_ACTIVE')}
      ${fact('Current governance', view.capture_state)}
    </div>
    <div class="stage-hashes">${stageHash('Proposal', proposal?.proposal_hash)}${stageHash('DDL', proposal?.ddl_hash)}${stageHash('Decision', review?.decision?.decision_hash)}</div>
    ${action.command ? `<div class="terminal-action"><span>Exact next terminal action</span><code>${esc(action.command)}</code><button class="copy-button" data-copy="${esc(action.command)}" type="button">Copy command</button></div>` : ''}
  </div>`;
}

function evidenceCounts(publication) {
  return `<div class="evidence-counts">
    ${fact('Entities', publication.entities || 0)}
    ${fact('Memberships', publication.memberships || 0)}
    ${fact('Dataset lineage', publication.dataset_lineage || 0)}
    ${fact('Field lineage', publication.field_lineage || 0)}
    ${fact('Documents', publication.documents || 0)}
    ${fact('Readback', publication.readback_status || 'NOT_RUN')}
  </div>`;
}

function evidenceBody(view) {
  const publication = view.publication || {};
  const binding = view.approval_binding;
  const hashes = view.hashes || {};
  const artifacts = (view.recorded_artifacts || []).map(item => `
    <div class="evidence-item"><strong>${esc(item.label)}</strong><code>${esc(item.path)}</code><p>${esc(item.status)} · not substituted for current live state</p></div>`).join('');
  const audit = (view.audit_events || []).map(item => `
    <div class="evidence-item"><strong>${esc(item.action)}</strong><p>${esc(item.actor)} · ${esc(item.occurred_at)}</p><code>${esc(item.output_hash)}</code></div>`).join('');
  return `<div class="evidence-body">
    <h3>Configured modes and coherent run</h3>
    <div class="evidence-counts">
      ${fact('DataHub', consoleState?.modes?.datahub_mode)}
      ${fact('Evidence', consoleState?.modes?.evidence_mode)}
      ${fact('Refresh', consoleState?.modes?.refresh_mode)}
    </div>
    ${fullHash('Run identity', view.run_identity?.run_identity)}
    <h3>Exact approval and lifecycle hashes</h3>
    ${fullHash('Approval request', binding?.request_hash)}
    ${fullHash('Bound subject', binding?.subject_hash)}
    ${fullHash('Decision', hashes.decision)}
    ${fullHash('Event', hashes.event)}
    ${fullHash('Observation', hashes.observation)}
    ${fullHash('Proposal', hashes.proposal)}
    ${fullHash('Publication manifest', hashes.manifest)}
    ${fullHash('ContextPatch', hashes.context_patch)}
    ${fullHash('Readback receipt', hashes.readback_receipt)}
    <h3>DataHub publication and fresh readback</h3>
    ${evidenceCounts(publication)}
    <h3>ContextPatch</h3><pre>${esc(JSON.stringify(publication.context_patch || null, null, 2))}</pre>
    <h3>Capability audit</h3>${audit || '<p>No audit events are available.</p>'}
    <h3>Recorded benchmark artifacts</h3>${artifacts}
  </div>`;
}

function renderEvidence(view) {
  const publication = view.publication || {};
  const summary = publication.context_patch_summary;
  const hashes = view.hashes || {};
  const headline = publication.readback_status === 'VERIFIED'
    ? 'Institutional evidence is hash-bound and freshly verified.'
    : publication.readback_status === 'FAILED'
      ? 'Fresh readback failed. No replacement was activated.'
      : 'Durable evidence is bound. Fresh readback has not run.';
  return `<div class="scene evidence-scene">
    <p class="kicker ${statusClass(publication.readback_status)}">DataHub readback · ${esc(publication.readback_status)}</p>
    <h1>${esc(headline)}</h1>
    <p class="lede">${esc(summary?.correction || 'The durable proof remains available even before publication.')}</p>
    ${evidenceCounts(publication)}
    <div class="context-summary">
      ${fact('ContextPatch', summary?.status || 'NOT_RUN')}
      ${fact('Affected fields', summary?.affected_fields?.join(', ') || '—')}
      ${fact('Affected tools', summary?.affected_tools?.join(', ') || '—')}
    </div>
    <div class="stage-hashes evidence-hashes">
      ${stageHash('Event', hashes.event)}${stageHash('Proposal', hashes.proposal)}${stageHash('Manifest', hashes.manifest)}${stageHash('Readback', hashes.readback_receipt)}
    </div>
    <p class="truth-note">Full ContextPatch, hashes, audit events, and recorded-artifact labels remain in the Evidence drawer.</p>
  </div>`;
}

function renderControls() {
  const label = $('#next-action-label');
  const controls = $('#controls');
  const action = consoleState?.next_terminal_action || {};
  label.textContent = action.label || 'Wait for backend state';
  if (action.kind === 'BROWSER_REVIEW') {
    controls.innerHTML = '<button class="primary" data-dialog="review-dialog" type="button">Open exact decision <span aria-hidden="true">→</span></button>';
  } else if (action.command) {
    controls.innerHTML = `<button class="primary" data-copy="${esc(action.command)}" type="button">Copy exact command</button>`;
  } else {
    controls.replaceChildren();
  }
}

function render() {
  renderTabs();
  const mode = consoleState?.modes?.datahub_mode || 'NOT_CONFIGURED';
  $('#workflow-state').textContent = consoleState?.status === 'READY'
    ? `${consoleState.views.repair.state} · ${mode}`
    : `Console ${consoleState?.status || 'LOADING'}`;
  $('#analysis-id').textContent = consoleState?.status === 'READY'
    ? `${consoleState.views.session.registered_tool} · ${presenter ? short(consoleState.readiness.run_identity) : consoleState.readiness.run_identity}`
    : 'No configured TaxiSlice';
  const stage = $('#stage');
  stage.setAttribute('aria-busy', 'false');
  stage.innerHTML = consoleState?.status === 'READY'
    ? ({session: renderSession, change: renderChange, repair: renderRepair, evidence: renderEvidence})[activeTab](consoleState.views[activeTab])
    : unconfigured();
  renderControls();
  preserveUrl();
  emitVisualState();
}

function selectTab(tab, focus = true) {
  if (!tabs.includes(tab)) return;
  activeTab = tab;
  render();
  if (focus) document.querySelector(`[data-tab="${tab}"]`)?.focus({preventScroll: true});
}

function openEvidence() {
  pollController?.abort();
  const view = consoleState?.views?.evidence || {recorded_artifacts: []};
  $('#evidence-sections').innerHTML = evidenceBody(view);
  $('#open-evidence').setAttribute('aria-expanded', 'true');
  $('#evidence-drawer').showModal();
}

function toast(message) {
  const node = $('#toast');
  node.textContent = message;
  node.classList.add('show');
  setTimeout(() => node.classList.remove('show'), 1400);
}

function updateConnection(failed = false) {
  const node = $('#connection-status');
  node.classList.toggle('connection-warning', failed);
  node.textContent = failed
    ? 'Local console polling · connection interrupted · last good state retained'
    : `Local console polling · updated ${new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'})}`;
}

function schedulePoll(delay = POLL_MS) {
  clearTimeout(pollTimer);
  if (!unloading && !document.hidden) pollTimer = setTimeout(pollConsole, delay);
}

async function pollConsole() {
  if (unloading || pollController) return;
  if (document.hidden || dialogsOpen() || decisionInFlight) return schedulePoll();
  pollController = new AbortController();
  try {
    const data = await api('/api/north-star/console', {signal: pollController.signal});
    pollFailures = 0;
    updateConnection();
    const revision = data.revision || JSON.stringify(data);
    if (revision !== stateRevision) {
      stateRevision = revision;
      consoleState = data;
      render();
    }
  } catch (error) {
    if (error.name !== 'AbortError') {
      pollFailures += 1;
      updateConnection(true);
    }
  } finally {
    pollController = null;
    schedulePoll(pollFailures ? Math.min(5000, POLL_MS * (2 ** pollFailures)) : POLL_MS);
  }
}

function populateReviewDialog() {
  const review = consoleState?.views?.repair?.review;
  if (!review) return false;
  const copy = review.copy || {};
  $('#review-dialog-kicker').textContent = copy.kicker || 'Exact durable decision';
  $('#review-dialog-title').textContent = copy.title || 'Review exact durable binding';
  $('#review-summary').textContent = `${copy.summary || review.approval_kind} · request ${short(review.request_hash)} · subject ${short(review.subject_hash)}`;
  $('#rationale').value = copy.rationale || '';
  $('#approve-decision').textContent = copy.approve_label || 'Approve exact binding';
  $('#reject-decision').textContent = copy.reject_label || 'Reject exact binding';
  return true;
}

document.addEventListener('click', async event => {
  const dialogId = event.target.closest('[data-dialog]')?.dataset.dialog;
  if (dialogId) {
    pollController?.abort();
    if (dialogId === 'review-dialog' && !populateReviewDialog()) return;
    return document.getElementById(dialogId).showModal();
  }
  const closeId = event.target.closest('[data-close]')?.dataset.close;
  if (closeId) return document.getElementById(closeId).close();
  const copy = event.target.closest('[data-copy]')?.dataset.copy;
  if (copy) {
    try { await navigator.clipboard.writeText(copy); toast('Copied full value'); }
    catch { toast('Copy unavailable'); }
  }
});

document.querySelectorAll('[role="tab"]').forEach(button => {
  button.onclick = () => selectTab(button.dataset.tab, false);
  button.onkeydown = event => {
    if (!['Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    selectTab(event.key === 'Home' ? tabs[0] : tabs.at(-1));
  };
});

document.addEventListener('keydown', event => {
  if (dialogsOpen() || event.metaKey || event.ctrlKey || event.altKey) return;
  const target = event.target;
  if (target.matches('input, textarea, select') || target.isContentEditable) return;
  let next = null;
  if (/^[1-4]$/.test(event.key)) next = Number(event.key) - 1;
  if (event.key === 'ArrowRight') next = (tabs.indexOf(activeTab) + 1) % tabs.length;
  if (event.key === 'ArrowLeft') next = (tabs.indexOf(activeTab) - 1 + tabs.length) % tabs.length;
  if (next === null) return;
  event.preventDefault();
  selectTab(tabs[next]);
});

$('#open-evidence').onclick = openEvidence;
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.addEventListener('close', () => schedulePoll(0));
}
$('#evidence-drawer').addEventListener('close', () => {
  $('#evidence-sections').replaceChildren();
  $('#open-evidence').setAttribute('aria-expanded', 'false');
});
$('#review-form').onsubmit = async event => {
  event.preventDefault();
  const submitter = event.submitter;
  const buttons = event.currentTarget.querySelectorAll('button');
  decisionInFlight = true;
  buttons.forEach(button => button.disabled = true);
  $('#error').textContent = '';
  try {
    const review = consoleState.views.repair.review;
    const data = await api('/api/north-star/decision', {
      method: 'POST',
      body: JSON.stringify({
        request_id: review.request_id,
        request_hash: review.request_hash,
        decision: submitter.value,
        reviewer: $('#reviewer').value,
        rationale: $('#rationale').value,
      }),
    });
    consoleState = data;
    stateRevision = data.revision || JSON.stringify(data);
    $('#review-dialog').close();
    activeTab = 'repair';
    updateConnection();
    render();
  } catch (error) {
    $('#error').textContent = error.message;
  } finally {
    decisionInFlight = false;
    buttons.forEach(button => button.disabled = false);
    schedulePoll(0);
  }
};

document.addEventListener('visibilitychange', () => {
  clearTimeout(pollTimer);
  if (document.hidden) pollController?.abort();
  else schedulePoll(0);
});
addEventListener('pagehide', () => {
  unloading = true;
  clearTimeout(pollTimer);
  pollController?.abort();
});

pollConsole();
