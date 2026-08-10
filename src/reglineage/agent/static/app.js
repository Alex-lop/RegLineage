const params = new URLSearchParams(location.search);
const presenter = params.get('demo') === '1';
const tabs = ['session', 'change', 'repair', 'evidence'];
let activeTab = tabs.includes(params.get('view')) ? params.get('view') : 'session';
let consoleState = null;

const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
}[char]));
const short = value => value ? `${String(value).slice(0, 10)}…${String(value).slice(-6)}` : '—';
const fact = (label, value, className = '') =>
  `<div><span>${esc(label)}</span><strong class="${className}">${esc(value)}</strong></div>`;
const hash = (label, value) => value
  ? `<div class="evidence-item"><strong>${esc(label)}</strong><div class="hash-row"><code>${esc(value)}</code><button class="copy-button" data-copy="${esc(value)}" type="button">Copy</button></div></div>`
  : '';

if (presenter) document.body.classList.add('presenter');

async function api(path, options = {}) {
  $('#error').textContent = '';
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
  });
}

function unconfigured() {
  return `<div class="scene fail-closed">
    <p class="kicker status-invalid">North-Star console unavailable</p>
    <h1>No staged durable TaxiSlice is configured.</h1>
    <p class="lede">${esc(consoleState?.reason || 'Configure the terminal runtime before opening this secondary human surface.')}</p>
    <div class="facts">
      ${fact('Live session state', 'NOT_AVAILABLE')}
      ${fact('Approval actions', 'Disabled')}
      ${fact('Recorded artifacts', 'Links only · not live state')}
    </div>
  </div>`;
}

function renderSession(view) {
  const rows = (view.capabilities || []).map(item => `
    <tr><td>${esc(item.capability)}</td><td><strong>${esc(item.affected)}</strong></td><td>${esc(item.unrelated_control)}</td></tr>`).join('');
  return `<div class="scene">
    <p class="kicker">Terminal-first governed session</p>
    <h1>${esc(view.question)}</h1>
    <p class="lede">This browser is only the separate human review and evidence surface. The MCP terminal remains the product workflow.</p>
    <div class="facts">
      ${fact('Client', view.client_attribution)}
      ${fact('Registered tool', view.registered_tool)}
      ${fact('Unrelated control', view.unrelated_tool)}
    </div>
    <div class="backend-table"><table><thead><tr><th>Capability</th><th>Affected lease</th><th>Unrelated lease</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="truth-labels">${(view.truth_labels || []).map(item => `<span>${esc(item)}</span>`).join('')}</p>
  </div>`;
}

function renderChange(view) {
  const blast = view.blast_radius || {};
  return `<div class="scene ${view.state === 'OBSERVED' ? '' : 'fail-closed'}">
    <p class="kicker ${view.state === 'OBSERVED' ? 'status-verified' : 'status-pending'}">${esc(view.state)}</p>
    <h1>One affected capability stopped. The unrelated control remained available.</h1>
    <p class="lede">The exact impact below is reconstructed by the backend from the accepted polling event and immutable lease states.</p>
    <div class="controls-grid">
      <div class="control-card" data-tone="pending"><span>Before</span><strong>${esc(view.before?.processing_modes?.join(', ') || 'Not observed')}</strong><p>${esc(short(view.before?.snapshot_hash))}</p></div>
      <div class="control-card" data-tone="invalid"><span>After</span><strong>${esc(view.after?.processing_modes?.join(', ') || 'Not observed')}</strong><p>${esc(short(view.after?.snapshot_hash))}</p></div>
      <div class="control-card" data-tone="verified"><span>Unaffected control</span><strong>${esc(view.unrelated_lease?.state)}</strong><p>${esc(view.unrelated_lease?.lease_id)}</p></div>
    </div>
    <div class="facts">
      ${fact('Affected state', view.affected_lease?.state)}
      ${fact('Affected tool', blast.affected_tools?.join(', ') || '—')}
      ${fact('Field', blast.affected_fields?.join(', ') || '—')}
      ${fact('Boundaries', blast.affected_boundaries?.join(', ') || '—')}
      ${fact('Policy epoch', blast.policy_epoch || '—')}
    </div>
    ${hash('Event hash', blast.event_hash)}
  </div>`;
}

function renderRepair(view) {
  const proposal = view.proposal;
  const incomplete = view.state === 'REPAIR_INCOMPLETE';
  const rejected = view.state === 'REJECTED';
  const review = view.review;
  return `<div class="scene ${incomplete || rejected ? 'fail-closed' : ''}">
    <p class="kicker ${view.state === 'ACTIVE' ? 'status-verified' : incomplete || rejected ? 'status-invalid' : 'status-pending'}">${esc(view.state)}</p>
    <h1>${incomplete ? 'Database candidate exists. DataHub verification failed. No replacement activated.' : rejected ? 'Repair rejected. The affected capability remains suspended.' : 'A fixed borough repair waits at exact human boundaries.'}</h1>
    <p class="lede">${proposal ? 'The backend owns this reviewed recipe, validation, publication, and activation sequence. The browser can record only an exact approval or rejection.' : 'No backend proposal is available.'}</p>
    <div class="controls-grid">
      <div class="control-card" data-tone="pending"><span>Candidate</span><strong>${esc(view.candidate_status)}</strong><p>${esc(proposal?.candidate_view || 'Not created')}</p></div>
      <div class="control-card" data-tone="invalid"><span>Removed / transformed</span><strong>${esc(proposal?.removed_fields?.join(', ') || '—')}</strong><p>${esc(proposal?.transformed_fields?.join(', ') || '—')}</p></div>
      <div class="control-card" data-tone="verified"><span>Replacement</span><strong>${esc(view.replacement?.state || 'NOT_ACTIVE')}</strong><p>${esc(view.replacement?.tool_id || 'Activation requires verified readback')}</p></div>
    </div>
    <div class="brief-grid">
      <article><span>Validation plan</span><strong>${esc(proposal?.validation_plan?.length || 0)} fixed checks</strong><p>${esc(proposal?.validation_plan?.join(' · ') || 'Not available')}</p></article>
      <article><span>Rollback plan</span><strong>Fail closed</strong><p>${esc(proposal?.rollback_plan || 'Not available')}</p></article>
      <article><span>Current review</span><strong>${esc(review?.approval_kind || 'None')}</strong><p>${esc(review?.decision?.state || 'No durable request')}</p></article>
    </div>
    ${hash('Proposal hash', proposal?.proposal_hash)}
    ${hash('DDL hash', proposal?.ddl_hash)}
    ${hash('Approval request hash', review?.request_hash)}
    ${hash('Bound subject hash', review?.subject_hash)}
    ${hash('Decision hash', review?.decision?.decision_hash)}
  </div>`;
}

function evidenceBody(view) {
  const publication = view.publication || {};
  const binding = view.approval_binding;
  const artifacts = (view.recorded_artifacts || []).map(item => `
    <div class="evidence-item"><strong>${esc(item.label)}</strong><code>${esc(item.path)}</code><p>${esc(item.status)} · not substituted for current live state</p></div>`).join('');
  const audit = (view.audit_events || []).map(item => `
    <div class="evidence-item"><strong>${esc(item.action)}</strong><p>${esc(item.actor)} · ${esc(item.occurred_at)}</p><code>${esc(item.output_hash)}</code></div>`).join('');
  return `<div class="evidence-body">
    <h3>Exact approval and policy binding</h3>
    ${hash('Approval request', binding?.request_hash)}
    ${hash('Subject', binding?.subject_hash)}
    ${hash('Decision', binding?.decision?.decision_hash)}
    <h3>DataHub publication and fresh readback</h3>
    <div class="evidence-counts">
      ${fact('Entities', publication.entities || 0)}
      ${fact('Memberships', publication.memberships || 0)}
      ${fact('Dataset lineage', publication.dataset_lineage || 0)}
      ${fact('Field lineage', publication.field_lineage || 0)}
      ${fact('Documents', publication.documents || 0)}
      ${fact('Readback', publication.readback_status || 'NOT_RUN')}
    </div>
    <h3>ContextPatch</h3><pre>${esc(JSON.stringify(publication.context_patch || null, null, 2))}</pre>
    <h3>Capability audit</h3>${audit || '<p>No audit events are available.</p>'}
    <h3>Recorded benchmark artifacts</h3>${artifacts}
  </div>`;
}

function renderEvidence(view) {
  return `<div class="scene evidence-scene">
    <p class="kicker">Reconstructable evidence</p>
    <h1>Approvals, lineage, ContextPatch, audit, and readback stay bound.</h1>
    <p class="lede">Recorded artifacts are clearly separated from the currently configured TaxiSlice.</p>
    ${evidenceBody(view)}
  </div>`;
}

function renderControls() {
  const label = $('#next-action-label');
  const controls = $('#controls');
  const repair = consoleState?.views?.repair;
  if (consoleState?.status !== 'READY') {
    label.textContent = 'Configure a staged durable TaxiSlice';
    controls.replaceChildren();
  } else if (repair?.state === 'AWAITING_LOCAL_DEMO_APPROVAL') {
    label.textContent = `Review exact ${repair.review.approval_kind} binding`;
    controls.innerHTML = '<button class="primary" data-dialog="review-dialog" type="button">Open local demo gate <span aria-hidden="true">→</span></button>';
  } else {
    label.textContent = repair?.state === 'REPAIR_INCOMPLETE'
      ? 'Keep affected capability suspended'
      : 'Continue in the governed terminal';
    controls.replaceChildren();
  }
}

function render() {
  renderTabs();
  $('#workflow-state').textContent = consoleState?.status === 'READY'
    ? `${consoleState.views.repair.state} · local demo approval gate`
    : 'North-Star console unconfigured';
  $('#analysis-id').textContent = consoleState?.status === 'READY'
    ? consoleState.views.session.registered_tool
    : 'No configured TaxiSlice';
  const stage = $('#stage');
  stage.setAttribute('aria-busy', 'false');
  if (consoleState?.status !== 'READY') stage.innerHTML = unconfigured();
  else stage.innerHTML = ({
    session: renderSession,
    change: renderChange,
    repair: renderRepair,
    evidence: renderEvidence,
  })[activeTab](consoleState.views[activeTab]);
  renderControls();
  preserveUrl();
  emitVisualState();
}

function selectTab(tab, focus = true) {
  activeTab = tab;
  render();
  if (focus) document.querySelector(`[data-tab="${tab}"]`)?.focus({preventScroll: true});
}

function openEvidence() {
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

document.addEventListener('click', async event => {
  const dialogId = event.target.closest('[data-dialog]')?.dataset.dialog;
  if (dialogId) {
    const review = consoleState.views.repair.review;
    $('#review-summary').textContent = `${review.approval_kind} · ${short(review.request_hash)} · subject ${short(review.subject_hash)}`;
    return document.getElementById(dialogId).showModal();
  }
  const closeId = event.target.closest('[data-close]')?.dataset.close;
  if (closeId) return document.getElementById(closeId).close();
  const copy = event.target.closest('[data-copy]')?.dataset.copy;
  if (copy) {
    try { await navigator.clipboard.writeText(copy); toast('Copied'); }
    catch { toast('Copy unavailable'); }
  }
});

document.querySelectorAll('[role="tab"]').forEach((button, index) => {
  button.onclick = () => selectTab(button.dataset.tab, false);
  button.onkeydown = event => {
    let next = null;
    if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
    if (event.key === 'ArrowLeft') next = (index - 1 + tabs.length) % tabs.length;
    if (event.key === 'Home') next = 0;
    if (event.key === 'End') next = tabs.length - 1;
    if (next === null) return;
    event.preventDefault();
    selectTab(tabs[next]);
  };
});

$('#open-evidence').onclick = openEvidence;
$('#evidence-drawer').addEventListener('close', () => {
  $('#evidence-sections').replaceChildren();
  $('#open-evidence').setAttribute('aria-expanded', 'false');
});
$('#review-form').onsubmit = async event => {
  event.preventDefault();
  const submitter = event.submitter;
  const buttons = event.currentTarget.querySelectorAll('button');
  buttons.forEach(button => button.disabled = true);
  try {
    consoleState = await api('/api/north-star/decision', {
      method: 'POST',
      body: JSON.stringify({
        request_id: consoleState.views.repair.review.request_id,
        request_hash: consoleState.views.repair.review.request_hash,
        decision: submitter.value,
        reviewer: $('#reviewer').value,
        rationale: $('#rationale').value,
      }),
    });
    $('#review-dialog').close();
    activeTab = 'repair';
    render();
  } catch (error) {
    $('#error').textContent = error.message;
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
};

api('/api/north-star/console').then(data => {
  consoleState = data;
  render();
}).catch(error => {
  consoleState = {status: 'UNCONFIGURED', reason: error.message, views: {repair: {}, evidence: {recorded_artifacts: []}}};
  render();
});
