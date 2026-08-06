const reviewer = 'urn:li:corpuser:reglineage_probe_privacy_owner';
const registeredQuestion = 'Which California fitness cohorts show different week-two abandonment across plan difficulty, workout frequency, subscription tier, and recovery trend, and should we design a randomized plan-experience test?';
const params = new URLSearchParams(location.search);
const presenter = params.get('demo') === '1';
const tabOrder = ['intent', 'plan', 'execution', 'publication'];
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
const cohortLabel = value => ({
  'HIGH/LOW/PREMIUM/ELEVATED': 'High-difficulty plan · low workout frequency · Premium subscription · elevated recovery trend',
  'MODERATE/ACTIVE/STANDARD/STABLE': 'Moderate-difficulty plan · active workout frequency · Standard subscription · stable recovery trend',
}[value] || 'Approved cohort');
const displayTime = value => value ? new Date(value).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'}) : '—';
const sourceGatewayObservation = () => {
  const value = current?.source_gateway_observation;
  const fields = ['gateway_invocation_attempts', 'source_open_attempts', 'successful_source_loads'];
  return value && fields.every(field => Number.isInteger(value[field]) && value[field] >= 0)
    ? value
    : null;
};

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
  $('#analysis-id').textContent = session.analysis_id || session.session_id;
  renderState();
  renderTabs();
  renderStage();
  renderControls();
  preserveUrl();
  emitVisualState();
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
    const beforeSourceAccess = !current.execution;
    const observation = sourceGatewayObservation();
    const zeroSourceAccess = beforeSourceAccess && observation
      && observation.gateway_invocation_attempts === 0
      && observation.source_open_attempts === 0
      && observation.successful_source_loads === 0;
    $('#stage').innerHTML = `
      <div class="scene fail-closed">
        <p class="kicker status-invalid">Approval invalidated</p>
        <h1>${zeroSourceAccess
          ? 'This analysis was approved. DataHub changed. RegLineage refused to touch the data.'
          : beforeSourceAccess
            ? 'DataHub changed. Approval invalidated before execution.'
            : 'DataHub changed. Result authority revoked.'}</h1>
        <p class="lede">${beforeSourceAccess
          ? 'Prior approval revoked. Fresh plan required.'
          : 'RegLineage found new governing evidence after execution. The prior result approval cannot be reused; a fresh plan is required.'}</p>
        <div class="facts">
          ${fact('Governance change', drift.join(', ') || 'Metadata drift')}
          ${observation
            ? fact('Source gateway calls · last execution attempt', observation.gateway_invocation_attempts)
              + fact('Source open attempts', observation.source_open_attempts)
              + fact('Successful source loads', observation.successful_source_loads)
            : fact('Source gateway telemetry', 'Unavailable · no zero-access claim')}
          ${fact('Recovery', 'Prior approval revoked · fresh plan required')}
        </div>
      </div>`;
    return;
  }
  const renderers = {
    intent: renderIntent,
    plan: renderPlan,
    execution: renderExecution,
    publication: renderPublication,
  };
  $('#stage').innerHTML = renderers[activeTab]();
}

function renderIntent() {
  if (!current?.analysis_intent) {
    return `
      <div class="scene">
        <p class="kicker">Registered analysis</p>
        <h1>California week-two retention</h1>
        <p class="lede">Choose whether a descriptive cohort gap warrants a governed experiment. RegLineage runs this fixed analysis only while its organization-approved governed use contract remains current in DataHub.</p>
        <div class="facts">
          ${fact('Jurisdiction', 'California')}
          ${fact('Decision', 'Propose a bounded experiment')}
          ${fact('Output', 'Aggregate Insight Brief')}
        </div>
      </div>`;
  }
  const intent = current.analysis_intent;
  return `
    <div class="scene">
      <p class="kicker">Registered analysis resolved</p>
      <h1>This registered scope satisfies the current governed use contract.</h1>
      <p class="lede">Organization-approved policy and human gates define allowed use. RegLineage owns the fixed template and execution; DataHub serves the policy and field evidence that constrains or invalidates it.</p>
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
  return `
    <div class="scene">
      <p class="kicker">Registered governed-use contract</p>
      <h1>Current governed evidence supports this fixed contract.</h1>
      <p class="lede">A human reviews this exact contract. Technical identifiers, hashes, SQL, and source anchors stay in Evidence.</p>
      <div class="controls-grid">
        <div class="control-card" data-tone="verified"><span>Sources and linkage</span><strong>${esc(current.plan.approved_datasets.length)} sources · ${esc(current.plan.selected_joins.length)} approved joins</strong><p>Join keys are tokenized and never projected.</p></div>
        <div class="control-card" data-tone="pending"><span>Sensitive processing</span><strong>Biometrics stay secure-only</strong><p>Permission-ineligible records are excluded inside the source boundary.</p></div>
        <div class="control-card" data-tone="invalid"><span>Release boundary</span><strong>Aggregates only · minimum 20</strong><p>Small cohorts are withheld; raw and customer-level output are denied.</p></div>
      </div>
      <div class="facts">
        ${fact('Approval expires', displayTime(current.plan.expires_at))}
        ${fact('Required review', 'Human workflow gate')}
        ${fact('Revalidation', 'Before source access')}
      </div>
    </div>`;
}

function briefData(result) {
  const [focus, comparison] = [...result.aggregate_outputs]
    .filter(output => !output.suppressed)
    .sort((left, right) => Number(Object.fromEntries(right.metrics).week_2_abandonment_rate) - Number(Object.fromEntries(left.metrics).week_2_abandonment_rate));
  const focusMetrics = Object.fromEntries(focus.metrics);
  const comparisonMetrics = Object.fromEntries(comparison.metrics);
  const focusRate = Number(focusMetrics.week_2_abandonment_rate) * 100;
  const comparisonRate = Number(comparisonMetrics.week_2_abandonment_rate) * 100;
  return {
    focus,
    comparison,
    focusMetrics,
    comparisonMetrics,
    focusRate: focusRate.toFixed(1),
    comparisonRate: comparisonRate.toFixed(1),
    gap: (focusRate - comparisonRate).toFixed(1),
    ratio: (focusRate / comparisonRate).toFixed(1),
  };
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
  const brief = briefData(result);
  const limitations = result.limitations || result.finding.limitations || [];
  const observation = sourceGatewayObservation();
  return `
    <div class="scene insight-brief">
      <p class="kicker status-verified">Insight Brief · descriptive synthetic evidence</p>
      <h1>The snapshot shows a ${esc(brief.gap)}-point gap. It does not isolate why.</h1>
      <p class="lede"><strong>${esc(cohortLabel(brief.focus.cohort))}:</strong> ${esc(brief.focusRate)}% abandoned (${esc(brief.focusMetrics.abandonment_count)} of ${esc(brief.focus.cohort_size)}), versus <strong>${esc(cohortLabel(brief.comparison.cohort))}:</strong> ${esc(brief.comparisonRate)}% (${esc(brief.comparisonMetrics.abandonment_count)} of ${esc(brief.comparison.cohort_size)}).</p>
      <div class="facts">
        ${fact('Observed gap', `+${brief.gap} points`, 'metric')}
        ${fact('Rate ratio', `${brief.ratio}×`, 'metric')}
      </div>
      <div class="brief-grid">
        <article><span>Candidate hypothesis</span><strong>${esc(result.finding.recommendation)}</strong><p>The visible cohorts differ across difficulty, workout frequency, subscription tier, and recovery trend. Any factor must be isolated through random assignment; do not target users or assign using biometric status.</p></article>
        <article><span>Permission and suppression</span><strong>${esc(current.execution?.permission_exclusion_count ?? 0)} records excluded · ${esc(result.suppression_count ?? 0)} cohort withheld</strong><p>Never estimate excluded outcomes. Suppressed dimensions and size stay hidden; no overall total is shown.</p></article>
        <article><span>Evidence judgment</span><strong>Large observed pattern; low causal confidence.</strong><p>Measurement integrity is strong for this deterministic snapshot. Causality and generalizability are low.</p></article>
        <article><span>Limitations and missing evidence</span><strong>No trend, persistence, revenue, or ROI evidence.</strong><p>${limitations.map(esc).join(' ')}</p></article>
        <article><span>Freshness</span><strong>Executed ${esc(displayTime(current.execution?.executed_at))}</strong><p>The registered contract was checked against DataHub policy and field governance immediately before source access. Revalidation is action-triggered, not continuous.</p></article>
        ${observation ? `<article><span>Source boundary · last execution attempt</span><strong>${esc(observation.gateway_invocation_attempts)} gateway invocation · ${esc(observation.source_open_attempts)} source open · ${esc(observation.successful_source_loads)} successful load</strong><p>Backend-derived gateway telemetry; no source rows or sensitive values are exposed.</p></article>` : ''}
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
      <h1>Governed result recorded in DataHub.</h1>
      <p class="lede">Fresh DataHub graph read-back verified the published entities, schema, lineage, approved Context Document, and persistence of the execution-time source-anchor hash. Current source tables were not reread.</p>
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

function renderControls() {
  const label = $('#next-action-label');
  const controls = $('#controls');
  if (!current) {
    label.textContent = 'Open the registered analysis';
    controls.innerHTML = '<button class="primary" data-action="start" type="button">Review permitted use <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'PLAN_AWAITING_REVIEW' && current.plan) {
    label.textContent = 'Approve the exact governed use contract';
    controls.innerHTML = '<button class="primary" data-dialog="plan-dialog" type="button">Review use contract <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'PLAN_APPROVED') {
    label.textContent = 'Run the fixed compiler';
    controls.innerHTML = '<button class="primary" data-action="execute" type="button">Execute restricted analysis <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'RESULT_AWAITING_REVIEW') {
    label.textContent = 'Review the bounded Insight Brief';
    controls.innerHTML = '<button class="primary" data-dialog="result-dialog" type="button">Review Insight Brief <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'RESULT_APPROVED') {
    label.textContent = 'Publish approved evidence';
    controls.innerHTML = '<button class="primary" data-dialog="publication-dialog" type="button">Prepare publication <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'APPROVAL_INVALIDATED') {
    label.textContent = 'Restore governance in DataHub, then require a fresh plan';
    controls.innerHTML = '<button class="primary" data-action="new" type="button">Start fresh plan <span aria-hidden="true">→</span></button>';
  } else if (current.state === 'PUBLISHED') {
    label.textContent = 'Published evidence is supporting material';
    controls.innerHTML = '<button class="primary" data-action="new" type="button">New analysis <span aria-hidden="true">→</span></button>';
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
        <div class="evidence-item"><strong>Guidance</strong><p>${systemStatus.agent_provider === 'OPENAI' ? 'An optional model is enabled for bounded intent/navigation only.' : 'The recorded demo uses deterministic guidance.'} It cannot authorize, author policy or SQL, execute, access source rows, approve, publish, mutate DataHub, or directly set or bypass workflow state.</p></div>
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
        <p><strong>Required reviewers:</strong> ${esc((current.plan.required_reviewers || []).join(' · '))}</p>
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
      <div class="evidence-item"><strong>${esc(snapshot.asset_urn)}</strong><code>${esc(snapshot.content_hash)}</code></div>`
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
  return '<div class="evidence-body"><p>No evidence is available for this section.</p></div>';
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

async function act(path, body) {
  const buttons = document.querySelectorAll('[data-action], dialog button[type="submit"]');
  buttons.forEach(button => button.disabled = true);
  const closeSheets = () => document.querySelectorAll('dialog[open]').forEach(dialog => {
    if (dialog.id !== 'evidence-drawer') dialog.close();
  });
  try {
    const session = await api(`/api/sessions/${encodeURIComponent(sessionId)}/${path}`, {
      method: 'POST',
      body: body ? JSON.stringify(body) : undefined,
    });
    closeSheets();
    render(session);
  } catch (error) {
    try {
      const persisted = await api(`/api/sessions/${encodeURIComponent(sessionId)}`);
      closeSheets();
      render(persisted);
    } catch {
      // Keep the original action error when the session cannot be refreshed.
    }
    $('#error').textContent = error.message;
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}

async function start() {
  try {
    render(await api('/api/sessions', {
      method: 'POST',
      body: JSON.stringify({question: registeredQuestion}),
    }));
  } catch (error) {
    $('#error').textContent = error.message;
  }
}

function newAnalysis() {
  current = null;
  sessionId = null;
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
      $('#plan-review-summary').textContent = `${current.plan.approved_datasets.length} approved sources · ${current.plan.selected_joins.length} tokenized joins · aggregate only · minimum cohort ${current.plan.minimum_cohort_size} · expires ${displayTime(current.plan.expires_at)}.`;
    } else if (dialogId === 'result-dialog') {
      const brief = briefData(current.result);
      $('#result-review-summary').textContent = `${brief.focusRate}% (${brief.focusMetrics.abandonment_count} of ${brief.focus.cohort_size}) versus ${brief.comparisonRate}% (${brief.comparisonMetrics.abandonment_count} of ${brief.comparison.cohort_size}); +${brief.gap} points and ${brief.ratio}×. This multifactor contrast identifies neither cause nor expected lift. ${current.result.suppression_count} cohort withheld; ${current.execution.permission_exclusion_count} records excluded.`;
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
  act('plan-approval', {reviewer, rationale: 'Reviewed the exact governed use contract and its limitations.'});
};
$('#result-form').onsubmit = event => {
  event.preventDefault();
  act('result-approval', {reviewer, rationale: 'Reviewed the descriptive Insight Brief, suppression, and limitations.'});
};
$('#publication-form').onsubmit = event => {
  event.preventDefault();
  act('publish', {requester: reviewer, idempotency_key: `reglineage-browser-${sessionId}`});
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
