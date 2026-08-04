const reviewer = 'urn:li:corpuser:reglineage_probe_privacy_owner';
const mutation = {
  target_urn: 'urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage_probe_customer_profiles,PROD)',
  field_path: 'email',
  confirmation: 'MUTATE REGLINEAGE DEMO GOVERNANCE',
};
const params = new URLSearchParams(location.search);
const presenter = params.get('demo') === '1';
const tabOrder = ['intent', 'plan', 'execution', 'publication', 'trust'];
const deepScene = tabOrder.includes(params.get('scene')) ? params.get('scene') : null;
const stateLabels = {
  PLAN_AWAITING_REVIEW: 'Plan awaiting human approval',
  PLAN_APPROVED: 'Plan approved · compiler ready',
  RESULT_AWAITING_REVIEW: 'Aggregate result awaiting review',
  RESULT_APPROVED: 'Result approved · ready to publish',
  PUBLISHED: 'Evidence published to DataHub',
  APPROVAL_INVALIDATED: 'Approval invalidated · fail closed',
};
let sessionId = params.get('session') || localStorage.getItem('reglineage_session');
let current = null;
let activeTab = deepScene || 'intent';
let handoff = null;
let systemStatus = null;

const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
}[char]));
const short = value => value ? `${String(value).slice(0, 10)}…${String(value).slice(-6)}` : '—';
const safeUrl = value => {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? esc(url.href) : '#';
  } catch {
    return '#';
  }
};
const fact = (label, value, className = '') =>
  `<div><span>${esc(label)}</span><strong class="${className}">${esc(value)}</strong></div>`;
const hashRow = (label, value) => value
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

function toast(message) {
  const node = $('#toast');
  node.textContent = message;
  node.classList.add('show');
  setTimeout(() => node.classList.remove('show'), 1400);
}

function preserveUrl() {
  const url = new URL(location.href);
  if (sessionId) url.searchParams.set('session', sessionId);
  else url.searchParams.delete('session');
  url.searchParams.set('scene', activeTab);
  if (presenter) url.searchParams.set('demo', '1');
  history.replaceState({}, '', url);
}

function sceneFor(session) {
  if (session.trust_receipt) return 'trust';
  if (session.state === 'PUBLISHED') return 'publication';
  if (['RESULT_AWAITING_REVIEW', 'RESULT_APPROVED'].includes(session.state)) return 'execution';
  if (['PLAN_AWAITING_REVIEW', 'PLAN_APPROVED', 'APPROVAL_INVALIDATED'].includes(session.state)) return 'plan';
  return 'intent';
}

function emitVisualState() {
  const detail = {
    state: current?.state || 'NEW',
    scene: activeTab,
    hasIntent: Boolean(current?.analysis_intent),
    hasPlan: Boolean(current?.plan),
    hasExecution: Boolean(current?.execution),
    hasPublication: Boolean(current?.publication),
    verified: current?.trust_receipt?.status === 'VERIFIED',
  };
  window.reglineageVisualState = detail;
  window.dispatchEvent(new CustomEvent('reglineage:state', {detail}));
}

function render(session, focusScene = true) {
  current = session;
  sessionId = session.session_id;
  localStorage.setItem('reglineage_session', sessionId);
  if (focusScene) activeTab = sceneFor(session);
  handoff = session.state === 'PUBLISHED' ? handoff : null;
  $('#analysis-id').textContent = session.analysis_id || session.session_id;
  renderState();
  renderTabs();
  renderStage();
  renderControls();
  preserveUrl();
  emitVisualState();
  if (session.state === 'PUBLISHED') loadHandoff();
}

function renderState() {
  const base = current ? (stateLabels[current.state] || current.state) : 'Ready for intent';
  $('#workflow-state').textContent = systemStatus ? `${base} · ${systemStatus.mode}` : base;
}

function renderTabs() {
  document.querySelectorAll('[role="tab"]').forEach(button => {
    const selected = button.dataset.tab === activeTab;
    button.setAttribute('aria-selected', String(selected));
    button.tabIndex = selected ? 0 : -1;
  });
}

function renderStage() {
  if (current?.state === 'APPROVAL_INVALIDATED') {
    const drift = (current.governance_drift?.changes || [])
      .map(item => item.reason_code).filter((item, index, values) => values.indexOf(item) === index);
    $('#stage').innerHTML = `
      <div class="scene fail-closed">
        <p class="kicker status-invalid">Approval invalidated</p>
        <h1>Changed policy. No execution.</h1>
        <p class="lede">RegLineage rechecked governance, found ${esc(drift.join(', ') || 'metadata drift')}, and permanently invalidated the approval before data could run.</p>
        <div class="facts">
          ${fact('Execution', 'Blocked')}
          ${fact('Prior approval', 'Cannot be reused')}
          ${fact('Recovery', 'Fresh plan required')}
        </div>
      </div>`;
    return;
  }
  const renderers = {
    intent: renderIntent,
    plan: renderPlan,
    execution: renderExecution,
    publication: renderPublication,
    trust: renderTrust,
  };
  $('#stage').innerHTML = renderers[activeTab]();
}

function renderIntent() {
  if (!current?.analysis_intent) {
    return `
      <div class="scene">
        <p class="kicker">Intent</p>
        <h1>Does this use have a right to exist?</h1>
        <p class="lede">State the question. RegLineage will find the governed context before it touches data.</p>
        <label class="sr-only" for="question">Business question</label>
        <textarea id="question" class="question" rows="2">Why are California fitness customers abandoning their plans in week two, and may we segment results by plan difficulty, workout frequency, subscription tier, and recovery trend?</textarea>
        <div class="facts">
          ${fact('Jurisdiction', 'California')}
          ${fact('Output class', 'Aggregate')}
          ${fact('Sources', 'Awaiting discovery')}
        </div>
      </div>`;
  }
  const intent = current.analysis_intent;
  return `
    <div class="scene">
      <p class="kicker">Intent resolved</p>
      <h1>Does this use have a right to exist?</h1>
      <p class="lede">${esc(intent.approved_purpose)}</p>
      <div class="facts">
        ${fact('Jurisdiction', intent.jurisdiction)}
        ${fact('Output class', intent.requested_output_class)}
        ${fact('Sources discovered', current.assets?.length || 0)}
      </div>
    </div>`;
}

function renderPlan() {
  if (!current?.plan) {
    const unsupported = current?.unsupported_dimensions || [];
    return `
      <div class="scene">
        <p class="kicker status-pending">Plan unavailable</p>
        <h1>${unsupported.length ? 'The fixed compiler does not support this question.' : 'No governed plan exists yet.'}</h1>
        <p class="lede">${unsupported.length ? esc(unsupported.join(', ')) : 'Resolve intent and approved context first.'}</p>
      </div>`;
  }
  const challenge = current.state === 'PLAN_APPROVED'
    ? '<button class="secondary-action" data-action="drift" type="button">Challenge this approval with policy drift</button>'
    : '';
  return `
    <div class="scene">
      <p class="kicker">Purpose-bound plan</p>
      <h1>Only what the question needs.</h1>
      <p class="lede">Three controls define the boundary; the complete field matrix and plan hash stay in Evidence.</p>
      <div class="controls-grid">
        <div class="control-card" data-tone="verified"><span>Email</span><strong>Tokenized</strong></div>
        <div class="control-card" data-tone="pending"><span>Biometrics</span><strong>Secure-only</strong></div>
        <div class="control-card" data-tone="invalid"><span>Raw output</span><strong>Denied</strong></div>
      </div>
      <div class="facts">
        ${fact('Native profile fields', (current.metadata_evidence || []).filter(item => item.profile?.source === 'datasetProfile').length)}
        ${fact('Profile health', (current.metadata_evidence || []).some(item => item.profile?.status === 'STALE') ? 'Blocked' : 'Current')}
        ${fact('Drift binding', 'Aspect-level')}
      </div>
      ${challenge}
    </div>`;
}

function renderExecution() {
  if (!current?.query_preview) {
    return `
      <div class="scene">
        <p class="kicker status-pending">Compiler waiting</p>
        <h1>Execution has no authority yet.</h1>
        <p class="lede">A human-approved plan is required before the fixed query can exist.</p>
        <div class="facts">
          ${fact('Template', 'Fixed')}
          ${fact('Arbitrary SQL', 'Disabled')}
          ${fact('Data access', 'Not started')}
        </div>
      </div>`;
  }
  if (!current.result) {
    return `
      <div class="scene">
        <p class="kicker status-pending">Compiler ready</p>
        <h1>The protected run is fully specified.</h1>
        <p class="lede">Metadata, context, and permissions will be checked again at execution time.</p>
        <div class="facts">
          ${fact('Engine', 'DuckDB')}
          ${fact('Query', short(current.query_preview.query_hash))}
          ${fact('Arbitrary SQL', 'Disabled')}
        </div>
      </div>`;
  }
  const result = current.result;
  return `
    <div class="scene">
      <p class="kicker status-verified">Deterministic finding</p>
      <h1>${esc(result.finding.metric_value)}</h1>
      <p class="lede">${esc(result.finding.recommendation)}</p>
      <div class="facts">
        ${fact('Permission exclusions', current.execution?.permission_exclusion_count ?? 0)}
        ${fact('Suppressed groups', result.suppression_count ?? 0)}
        ${fact('Execution', current.execution?.status || 'SUCCEEDED')}
      </div>
    </div>`;
}

function renderPublication() {
  const publication = current?.publication;
  if (!publication) {
    return `
      <div class="scene">
        <p class="kicker status-pending">Publication</p>
        <h1>Nothing leaves the application early.</h1>
        <p class="lede">A reviewed aggregate result is required before DataHub receives lineage or documentation.</p>
        <div class="facts">
          ${fact('Lineage edges', 0)}
          ${fact('Context Document', 'Not published')}
          ${fact('DataHub writes', 'None')}
        </div>
      </div>`;
  }
  const receipt = publication.receipt;
  const links = publication.datahub_links || {};
  return `
    <div class="scene">
      <p class="kicker status-verified">Published</p>
      <h1>Five edges. One readable record.</h1>
      <p class="lede">DataHub read-back confirms the fixed job, aggregate dataset, lineage, and approved Context Document.</p>
      <div class="facts">
        ${fact('Status', 'Published')}
        ${fact('Lineage edges', receipt.verified_lineage_edges?.length || 0)}
        ${fact('Read-back', 'Verified')}
      </div>
      <div class="scene-links">
        ${links.context_document ? `<a href="${safeUrl(links.context_document)}" target="_blank" rel="noopener">Open publication in DataHub ↗</a>` : ''}
      </div>
    </div>`;
}

function renderTrust() {
  const trust = current?.trust_receipt;
  if (!trust) {
    return `
      <div class="scene">
        <p class="kicker status-pending">Fresh verification</p>
        <h1>${current?.publication ? 'Ready for an independent read-back.' : 'Trust must be earned from published evidence.'}</h1>
        <p class="lede">${current?.publication ? 'A separate graph read will check schema, lineage, and every integrity anchor.' : 'Publish the approved result before issuing a receipt.'}</p>
        <div class="facts">
          ${fact('Sensitive fields released', 0)}
          ${fact('Expected lineage', current?.publication ? 5 : 0)}
          ${fact('MCP status', 'External only')}
        </div>
      </div>`;
  }
  const verified = trust.status === 'VERIFIED';
  return `
    <div class="scene ${verified ? '' : 'fail-closed'}">
      <p class="kicker ${verified ? 'status-verified' : 'status-invalid'}">Deterministic trust receipt</p>
      <h1 class="${verified ? 'verified-word' : ''}">${esc(trust.status)}</h1>
      <p class="lede">${verified ? 'Fresh DataHub state matches the approved result and its integrity anchors.' : esc((trust.failure_reasons || []).join(' · '))}</p>
      <div class="facts">
        ${fact('Sensitive fields released', trust.raw_sensitive_fields_released)}
        ${fact('Lineage edges', trust.verified_lineage_edges?.length || 0)}
        ${fact('Receipt hash', short(trust.receipt_hash))}
      </div>
    </div>`;
}

function renderControls() {
  const label = $('#next-action-label');
  const controls = $('#controls');
  if (!current) {
    label.textContent = 'Submit the governed question';
    controls.innerHTML = '<button class="primary" data-action="start" type="button">Start analysis <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'PLAN_AWAITING_REVIEW' && current.plan) {
    label.textContent = 'Approve the purpose-bound plan';
    controls.innerHTML = '<button class="primary" data-dialog="plan-dialog" type="button">Review plan <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'PLAN_APPROVED') {
    label.textContent = 'Run the fixed compiler';
    controls.innerHTML = '<button class="primary" data-action="execute" type="button">Execute restricted analysis <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'RESULT_AWAITING_REVIEW') {
    label.textContent = 'Approve the aggregate result';
    controls.innerHTML = '<button class="primary" data-dialog="result-dialog" type="button">Review result <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'RESULT_APPROVED') {
    label.textContent = 'Publish approved evidence';
    controls.innerHTML = '<button class="primary" data-dialog="publication-dialog" type="button">Prepare publication <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'PUBLISHED' && !current.trust_receipt) {
    label.textContent = 'Issue a fresh trust receipt';
    controls.innerHTML = '<button class="primary" data-action="verify" type="button">Verify fresh DataHub state <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'APPROVAL_INVALIDATED') {
    label.textContent = 'Restore baseline and require a fresh plan';
    controls.innerHTML = '<button class="primary" data-action="reset" type="button">Reset governance baseline <span aria-hidden="true">→</span></button>';
  } else if (current.trust_receipt) {
    label.textContent = 'Evidence complete · external MCP corroboration is optional';
    controls.innerHTML = '';
  } else {
    label.textContent = 'Start a new supported analysis';
    controls.innerHTML = '<button class="primary" data-action="new" type="button">New analysis <span aria-hidden="true">→</span></button>';
  }
}

function evidenceShell() {
  const sections = [
    ['connections', 'Connections and authority'],
    ['sources', 'Sources, context & URNs'],
    ['plan', 'Field decisions & plan hash'],
    ['execution', 'SQL & execution attestation'],
    ['publication', 'Published lineage & read-back'],
    ['trust', 'Integrity anchors & MCP Handoff'],
  ];
  return sections.map(([key, title]) =>
    `<details data-evidence="${key}"><summary>${title}</summary></details>`
  ).join('');
}

function evidenceContent(key) {
  if (key === 'connections') {
    if (!systemStatus) return '<div class="evidence-body"><p>Runtime status is unavailable.</p></div>';
    return `
      <div class="evidence-body">
        <div class="evidence-item"><strong>Runtime</strong><p>${esc(systemStatus.mode)}</p></div>
        <div class="evidence-item"><strong>DataHub SDK authentication</strong><p>${esc(systemStatus.gms?.authentication || 'UNKNOWN')}</p></div>
        <div class="evidence-item"><strong>Navigation provider</strong><p>${esc(systemStatus.agent_provider || 'UNKNOWN')}</p></div>
        <div class="evidence-item"><strong>MCP verifier</strong><p>External and read-only. Its connection is not inspectable from this browser.</p></div>
      </div>`;
  }
  if (!current) return '<div class="evidence-body"><p>No analysis has started.</p></div>';
  if (key === 'sources') {
    const assets = (current.assets || []).map(asset => `
      <div class="evidence-item">
        <strong>${esc(asset.name)}</strong>
        <code>${esc(asset.urn)}</code><br>
        <a href="${safeUrl(asset.datahub_url)}" target="_blank" rel="noopener">Open dataset ↗</a>
      </div>`).join('');
    const contexts = (current.approved_contexts || []).map(context => `
      <div class="evidence-item">
        <strong>${esc(context.title)}</strong>
        <p>${esc(context.approval_status)} · ${esc(context.context_kind)}</p>
        <code>${esc(context.urn)}</code>
        ${hashRow('Snapshot hash', context.snapshot_hash)}
        <a href="${safeUrl(context.datahub_url)}" target="_blank" rel="noopener">Open document ↗</a>
      </div>`).join('');
    return `<div class="evidence-body"><h3>Discovered datasets</h3>${assets || '<p>None discovered.</p>'}<h3>Approved Context Documents</h3>${contexts || '<p>None approved.</p>'}</div>`;
  }
  if (key === 'plan') {
    if (!current.plan) return '<div class="evidence-body"><p>No governed plan exists.</p></div>';
    const rows = (current.field_matrix || []).map(row => `
      <tr>
        <td><code>${esc(row.field)}</code></td>
        <td>${esc((row.statuses || []).join(', '))}</td>
        <td>${esc(row.transformation || '—')}</td>
        <td>${esc((row.reason_codes || []).join(', '))}</td>
      </tr>`).join('');
    const metadata = (current.metadata_evidence || []).map(item => `
      <div class="evidence-item">
        <strong>${esc(item.field)}</strong>
        <p>${esc(item.profile?.source || 'unknown')} · ${esc(item.profile?.status || 'unknown')} · quality ${esc(item.profile?.quality_score)} · ${esc(item.profile?.observed_at || '')}</p>
        ${hashRow('Passport snapshot', item.metadata_snapshot_hash)}
        <pre>${esc(JSON.stringify(item.aspect_fingerprints || [], null, 2))}</pre>
      </div>`).join('');
    const drift = (current.governance_drift?.changes || []).map(item => `
      <div class="evidence-item"><strong>${esc(item.reason_code)}</strong><p>${esc(item.field)} · ${esc(item.component)}</p></div>`
    ).join('');
    return `
      <div class="evidence-body">
        ${hashRow('Plan hash', current.plan.plan_hash)}
        <p><strong>Minimum cohort:</strong> ${esc(current.plan.minimum_cohort_size)}</p>
        <p><strong>Output schema:</strong> ${esc((current.plan.output_schema || []).join(' · '))}</p>
        <table><thead><tr><th>Field</th><th>Decision</th><th>Transform</th><th>Reason</th></tr></thead><tbody>${rows}</tbody></table>
        <h3>DataHub metadata evidence</h3>${metadata || '<p>No metadata evidence is available.</p>'}
        ${drift ? `<h3>Governance drift</h3>${drift}` : ''}
      </div>`;
  }
  if (key === 'execution') {
    if (!current.query_preview) return '<div class="evidence-body"><p>The fixed query does not exist before plan approval.</p></div>';
    const execution = current.execution || {};
    const snapshots = (execution.source_snapshots || []).map(snapshot => `
      <div class="evidence-item"><strong>${esc(snapshot.asset_urn)}</strong><p>${esc(snapshot.row_count)} rows</p><code>${esc(snapshot.content_hash)}</code></div>`
    ).join('');
    return `
      <div class="evidence-body">
        ${hashRow('Compiled query hash', current.query_preview.query_hash)}
        <h3>Fixed SQL</h3><pre>${esc(current.query_preview.sql)}</pre>
        ${hashRow('Execution attestation', execution.attestation_hash)}
        ${hashRow('Permission snapshot', execution.permission_snapshot_hash)}
        <h3>Source snapshots</h3>${snapshots || '<p>Execution has not run.</p>'}
      </div>`;
  }
  if (key === 'publication') {
    const publication = current.publication;
    if (!publication) return '<div class="evidence-body"><p>No evidence has been published.</p></div>';
    const receipt = publication.receipt;
    const urns = [...(receipt.created_urns || []), ...(receipt.updated_urns || [])]
      .map(urn => `<div class="evidence-item"><code>${esc(urn)}</code></div>`).join('');
    const edges = (receipt.verified_lineage_edges || []).map(edge => `
      <div class="evidence-item"><code>${esc(edge[0])}</code><p>→</p><code>${esc(edge[1])}</code></div>`
    ).join('');
    const links = Object.entries(publication.datahub_links || {}).map(([name, url]) =>
      `<a href="${safeUrl(url)}" target="_blank" rel="noopener">${esc(name.replaceAll('_', ' '))} ↗</a>`
    ).join('');
    const fieldLineage = (current.field_lineage || []).map(item => `
      <div class="evidence-item"><strong>${esc(item.upstream_dataset_urn)}</strong><pre>${esc(JSON.stringify(item.column_lineage || {}, null, 2))}</pre></div>`
    ).join('');
    return `
      <div class="evidence-body">
        <h3>DataHub links</h3><div class="evidence-links">${links}</div>
        <h3>Published URNs</h3>${urns}
        <h3>Exactly five process-lineage edges</h3>${edges}
        ${hashRow('Document content hash', receipt.document_content_hash)}
        ${hashRow('Read-back fingerprint', receipt.read_back_fingerprint)}
        ${hashRow('Publication receipt', receipt.receipt_hash)}
        <h3>Field lineage</h3>${fieldLineage || '<p>No field lineage returned.</p>'}
      </div>`;
  }
  if (!current.trust_receipt && !handoff) {
    return '<div class="evidence-body"><p>Trust evidence appears after publication and fresh verification.</p></div>';
  }
  const trust = current.trust_receipt;
  return `
    <div class="evidence-body">
      ${trust ? `
        <h3 class="${trust.status === 'VERIFIED' ? 'status-verified' : 'status-invalid'}">${esc(trust.status)}</h3>
        ${hashRow('Trust receipt hash', trust.receipt_hash)}
        <p><strong>Released schema:</strong> ${esc((trust.output_schema || []).join(' · '))}</p>
        <p><strong>Sensitive fields released:</strong> ${esc(trust.raw_sensitive_fields_released)}</p>
      ` : '<p>A fresh application trust receipt has not been issued.</p>'}
      ${handoff ? `
        <h3>External read-only MCP verifier</h3>
        <p>RegLineage cannot inspect MCP connection status. This prompt is a safe handoff to a separately configured read-only session.</p>
        ${hashRow('Canonical bundle hash', handoff.canonical_bundle_hash)}
        <h3>Integrity anchors</h3><pre>${esc(JSON.stringify(handoff.integrity_anchors || {}, null, 2))}</pre>
        <h3>MCP verification prompt</h3><pre>${esc(handoff.generated_mcp_prompt)}</pre>
        <button class="copy-button" data-copy="${esc(handoff.generated_mcp_prompt)}" type="button">Copy verification prompt</button>
      ` : '<p>Preparing the post-publication MCP handoff…</p>'}
    </div>`;
}

function openEvidence() {
  $('#evidence-sections').innerHTML = evidenceShell();
  $('#evidence-sections').querySelectorAll('details').forEach(details => {
    details.addEventListener('toggle', () => {
      details.querySelector('.evidence-body')?.remove();
      if (details.open) details.insertAdjacentHTML('beforeend', evidenceContent(details.dataset.evidence));
    });
  });
  $('#open-evidence').setAttribute('aria-expanded', 'true');
  $('#evidence-drawer').showModal();
}

async function loadHandoff() {
  if (handoff || !sessionId) return;
  try {
    handoff = await api(`/api/sessions/${encodeURIComponent(sessionId)}/mcp-handoff`);
    const openTrust = $('#evidence-sections details[data-evidence="trust"][open]');
    if (openTrust) {
      openTrust.querySelector('.evidence-body')?.remove();
      openTrust.insertAdjacentHTML('beforeend', evidenceContent('trust'));
    }
  } catch (error) {
    console.warn('MCP handoff unavailable', error);
  }
}

async function act(path, body) {
  const buttons = document.querySelectorAll('[data-action], dialog button[type="submit"]');
  buttons.forEach(button => button.disabled = true);
  try {
    const session = await api(`/api/sessions/${encodeURIComponent(sessionId)}/${path}`, {
      method: 'POST',
      body: body ? JSON.stringify(body) : undefined,
    });
    document.querySelectorAll('dialog[open]').forEach(dialog => {
      if (dialog.id !== 'evidence-drawer') dialog.close();
    });
    render(session);
  } catch (error) {
    $('#error').textContent = error.message;
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}

async function start() {
  const question = $('#question');
  if (!question?.value.trim()) {
    $('#error').textContent = 'Enter the governed question.';
    question?.focus();
    return;
  }
  try {
    handoff = null;
    render(await api('/api/sessions', {
      method: 'POST',
      body: JSON.stringify({question: question.value}),
    }));
  } catch (error) {
    $('#error').textContent = error.message;
  }
}

function newAnalysis() {
  current = null;
  sessionId = null;
  handoff = null;
  activeTab = 'intent';
  localStorage.removeItem('reglineage_session');
  $('#analysis-id').textContent = 'No analysis started';
  renderState();
  renderTabs();
  renderStage();
  renderControls();
  preserveUrl();
  emitVisualState();
}

async function dispatch(action) {
  if (action === 'start') return start();
  if (action === 'new') return newAnalysis();
  if (action === 'execute') return act('execute');
  if (action === 'verify') return act('verify');
  if (action === 'drift') return act('simulate-governance-drift', mutation);
  if (action === 'reset') {
    try {
      await api('/api/demo/reset-governance', {method: 'POST', body: JSON.stringify(mutation)});
      newAnalysis();
      toast('Baseline restored. A fresh plan is required.');
    } catch (error) {
      $('#error').textContent = error.message;
    }
  }
}

function selectTab(tab, focus = true) {
  activeTab = tab;
  renderTabs();
  renderStage();
  preserveUrl();
  emitVisualState();
  if (focus) document.querySelector(`[data-tab="${tab}"]`)?.focus({preventScroll: true});
}

document.addEventListener('click', async event => {
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (action) return dispatch(action);
  const dialogId = event.target.closest('[data-dialog]')?.dataset.dialog;
  if (dialogId) {
    if (dialogId === 'plan-dialog') {
      $('#plan-reviewer').value = reviewer;
      $('#plan-rationale').value = 'Reviewed the governed plan and its limitations.';
    } else if (dialogId === 'result-dialog') {
      $('#result-reviewer').value = reviewer;
      $('#result-rationale').value = 'Reviewed the aggregate result and its limitations.';
    } else {
      $('#requester').value = reviewer;
    }
    return document.getElementById(dialogId).showModal();
  }
  const closeId = event.target.closest('[data-close]')?.dataset.close;
  if (closeId) return document.getElementById(closeId).close();
  const copy = event.target.closest('[data-copy]')?.dataset.copy;
  if (copy) {
    try {
      await navigator.clipboard.writeText(copy);
      toast('Copied');
    } catch {
      toast('Copy unavailable');
    }
  }
});

document.querySelectorAll('[role="tab"]').forEach((button, index) => {
  button.onclick = () => selectTab(button.dataset.tab, false);
  button.onkeydown = event => {
    let next = null;
    if (event.key === 'ArrowRight') next = (index + 1) % tabOrder.length;
    if (event.key === 'ArrowLeft') next = (index - 1 + tabOrder.length) % tabOrder.length;
    if (event.key === 'Home') next = 0;
    if (event.key === 'End') next = tabOrder.length - 1;
    if (next === null) return;
    event.preventDefault();
    selectTab(tabOrder[next]);
  };
});

$('#open-evidence').onclick = openEvidence;
$('#evidence-drawer').addEventListener('close', () => {
  $('#evidence-sections').replaceChildren();
  $('#open-evidence').setAttribute('aria-expanded', 'false');
});
$('#plan-form').onsubmit = event => {
  event.preventDefault();
  act('plan-approval', {reviewer: $('#plan-reviewer').value, rationale: $('#plan-rationale').value});
};
$('#result-form').onsubmit = event => {
  event.preventDefault();
  act('result-approval', {reviewer: $('#result-reviewer').value, rationale: $('#result-rationale').value});
};
$('#publication-form').onsubmit = event => {
  event.preventDefault();
  act('publish', {requester: $('#requester').value, idempotency_key: $('#idempotency-key').value});
};

renderTabs();
emitVisualState();
api('/api/system/status').then(data => {
  systemStatus = data;
  renderState();
}).catch(() => {
  $('#workflow-state').textContent = 'DataHub unavailable';
});
if (sessionId) {
  api(`/api/sessions/${encodeURIComponent(sessionId)}`)
    .then(session => render(session, !deepScene))
    .catch(() => newAnalysis());
}
