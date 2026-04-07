/* ── State ── */
let currentPhase = 1;
let models = [];
let logSSE = null;

/* ── Phase Navigation ── */
function goPhase(n) {
  if (n === 4) { location.href = '/'; return; }
  currentPhase = n;
  document.querySelectorAll('.phase-content').forEach(el => el.classList.remove('active'));
  const target = document.getElementById(`phase-${n}`);
  if (target) target.classList.add('active');

  // Update pipeline dots
  for (let i = 1; i <= 4; i++) {
    const dot = document.getElementById(`dot-${i}`);
    const lbl = document.getElementById(`lbl-${i}`);
    if (i < n) { dot.className = 'step-dot done'; dot.textContent = '✓'; lbl.className = 'step-label'; }
    else if (i === n) { dot.className = 'step-dot active'; dot.textContent = i; lbl.className = 'step-label active'; }
    else { dot.className = 'step-dot wait'; dot.textContent = i; lbl.className = 'step-label'; }
    if (i < 4) {
      const conn = document.getElementById(`conn-${i}`);
      conn.className = i < n ? 'step-connector done' : 'step-connector';
    }
  }

  // Load phase-specific data
  if (n === 1) loadSetup();
  if (n === 3) loadVerify();
}

/* ── Phase 1: Setup ── */
async function loadSetup() {
  try {
    const [statsRes, configRes] = await Promise.all([
      fetch('/api/admin/index-stats'),
      fetch('/api/admin/config'),
    ]);
    const stats = await statsRes.json();
    const config = await configRes.json();

    // Models
    models = config.models || stats.available_models || [];
    populateModelSelects(models);

    // Config
    document.getElementById('cfgTopK').textContent = config.search?.SEARCH_TOP_K || '-';
    document.getElementById('cfgBm25').textContent = config.search?.HYBRID_KEYWORD_WEIGHT || '-';
    document.getElementById('cfgVec').textContent = config.search?.HYBRID_VECTOR_WEIGHT || '-';
    document.getElementById('cfgGraph').textContent = config.search?.HYBRID_GRAPH_WEIGHT || '-';

    // Stats
    document.getElementById('statChunks').textContent = stats.chromadb_count || 0;
    document.getElementById('statTriples').textContent = stats.graph_triples || 0;
    document.getElementById('statEntities').textContent = stats.neo4j?.entities || stats.graph_entities || 0;
    document.getElementById('statRelations').textContent = stats.neo4j?.relations || 0;

    // Connection status
    setStatus('vllm', stats.chromadb_count > 0, 'vLLM 확인 필요');
    setStatus('neo4j', stats.neo4j?.available !== false, `${stats.neo4j?.entities || 0} entities`);
    setStatus('chroma', stats.chromadb_count > 0, `${stats.chromadb_count || 0} chunks`);

  } catch (e) {
    console.error('loadSetup error:', e);
  }
}

function populateModelSelects(models) {
  ['chatModel', 'extractModel', 'graphModel', 'qaModel'].forEach(id => {
    const sel = document.getElementById(id);
    if (!sel || sel.options.length > 0) return;
    models.forEach(m => {
      const opt = document.createElement('option');
      opt.value = m; opt.textContent = m;
      sel.appendChild(opt);
    });
    // Defaults — DGX 모델 우선
    const dgx = models.includes('qwen3.5-35b-dgx') ? 'qwen3.5-35b-dgx' : models[0];
    if (id === 'chatModel') sel.value = dgx;
    if (id === 'extractModel' || id === 'graphModel') sel.value = dgx;
    if (id === 'qaModel') sel.value = dgx;
  });
}

function setStatus(key, ok, detail) {
  const dot = document.getElementById(`st-${key}`);
  const val = document.getElementById(`sv-${key}`);
  dot.className = 'status-dot ' + (ok ? 'ok' : 'err');
  val.textContent = detail || (ok ? '연결됨' : '연결 실패');
}

/* ── Phase 2: Ingest ── */
async function startIndex() {
  const mode = document.querySelector('input[name="indexMode"]:checked').value;
  const btn = document.getElementById('btnIndex');
  btn.disabled = true;

  try {
    const r = await fetch('/api/admin/build', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, from_meta: true }),
    });
    const d = await r.json();
    if (d.error) { alert(d.error); btn.disabled = false; return; }
    startLogStream();
  } catch (e) { alert('오류: ' + e.message); btn.disabled = false; }
}

async function startGraph() {
  const mode = document.querySelector('input[name="graphMode"]:checked').value;
  const model = document.getElementById('graphModel').value;
  const btn = document.getElementById('btnGraph');
  btn.disabled = true;

  let url, body;
  if (mode === 'retry') {
    url = '/api/admin/retry-failed';
    body = { graph_model: model };
  } else {
    url = '/api/admin/extract-graph';
    body = { graph_model: model };
  }

  try {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const d = await r.json();
    if (d.error) { alert(d.error); btn.disabled = false; return; }
    startLogStream();
  } catch (e) { alert('오류: ' + e.message); btn.disabled = false; }
}

async function loadNeo4j() {
  try {
    const r = await fetch('/api/admin/load-neo4j', { method: 'POST' });
    const d = await r.json();
    if (d.error) { alert(d.error); return; }
    startLogStream();
  } catch (e) { alert('오류: ' + e.message); }
}

async function cancelTask() {
  await fetch('/api/admin/task/cancel', { method: 'POST' });
}

function setTaskState(state, text) {
  const display = document.getElementById('taskStatusDisplay');
  const statusEl = document.getElementById('taskStatus');
  const iconEl = display.querySelector('.task-icon');
  display.className = 'task-status-display ' + state;
  statusEl.textContent = text;
  const icons = { '': '⏸', running: '⏳', success: '✓', error: '✕' };
  iconEl.textContent = icons[state] || '⏸';
}

function startLogStream() {
  const viewer = document.getElementById('logViewer');
  const emptyEl = document.getElementById('logEmpty');
  if (emptyEl) emptyEl.remove();
  setTaskState('running', '실행 중...');

  if (logSSE) logSSE.close();
  logSSE = new EventSource('/api/admin/task/logs');

  logSSE.onmessage = (e) => {
    const data = JSON.parse(e.data);
    const line = document.createElement('div');
    line.className = 'log-line' + (data.line?.includes('ERROR') ? ' error' : data.line?.includes('DONE') ? ' done' : '');
    line.textContent = data.line;
    viewer.appendChild(line);
    viewer.scrollTop = viewer.scrollHeight;
  };

  logSSE.addEventListener('done', (e) => {
    const data = JSON.parse(e.data);
    if (data.status === 'completed') {
      setTaskState('success', '완료');
    } else {
      setTaskState('error', '실패');
    }
    logSSE.close();
    logSSE = null;
    document.getElementById('btnIndex').disabled = false;
    document.getElementById('btnGraph').disabled = false;
  });

  logSSE.onerror = () => {
    setTaskState('error', '연결 끊김');
    logSSE.close();
    logSSE = null;
    document.getElementById('btnIndex').disabled = false;
    document.getElementById('btnGraph').disabled = false;
  };
}

function clearLog() {
  document.getElementById('logViewer').innerHTML = '';
}

/* ── Phase 3: Verify ── */
async function loadVerify() {
  try {
    const r = await fetch('/api/admin/index-stats');
    const stats = await r.json();

    document.getElementById('vEntities').textContent = stats.neo4j?.entities || 0;
    document.getElementById('vRelations').textContent = stats.neo4j?.relations || 0;
    document.getElementById('vChunks').textContent = stats.neo4j?.chunks || 0;
    document.getElementById('vModel').textContent = stats.graph_model || '-';
  } catch (e) { console.error(e); }
}

async function runSearchTest() {
  const q = document.getElementById('testQuery').value.trim();
  if (!q) return;

  const resultEl = document.getElementById('searchResult');
  resultEl.style.display = 'block';
  resultEl.innerHTML = '검색 + 답변 생성 중...';

  try {
    const startTime = performance.now();
    // 검색과 LLM 답변을 동시 호출
    const [searchRes, chatRes] = await Promise.all([
      fetch('/api/admin/search-test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: q, top_k: 5 }),
      }),
      fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: q, model: 'gemini-2.0-flash', use_cache: false }),
      }),
    ]);
    const d = await searchRes.json();
    const chat = await chatRes.json();

    const elapsed = ((performance.now() - startTime) / 1000).toFixed(1);

    // 1) LLM 최종 답변 (맨 위)
    let html = `<div style="margin-bottom:12px; padding:14px; background:var(--primary-light); border-radius:10px; border-left:4px solid var(--primary);">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
        <span style="font-weight:700; color:var(--primary); font-size:14px;">실제 Chatbot 답변</span>
        <span style="font-size:11px; color:var(--text-muted);">${elapsed}초</span>
      </div>
      <div style="font-size:13px; line-height:1.7; white-space:pre-wrap;">${chat.answer || chat.error || 'No answer'}</div>
    </div>`;

    // 2) 검색 모드 / 소스 배지
    const hasGraph = (d.rrf || []).some(r => r.graph_score > 0);
    const badges = [
      `<span style="display:inline-block; padding:2px 8px; border-radius:4px; font-size:11px; font-weight:600; background:#dbeafe; color:#1d4ed8;">BM25</span>`,
      `<span style="display:inline-block; padding:2px 8px; border-radius:4px; font-size:11px; font-weight:600; background:#ede9fe; color:#6d28d9;">Vector</span>`,
    ];
    if (hasGraph) badges.push(`<span style="display:inline-block; padding:2px 8px; border-radius:4px; font-size:11px; font-weight:600; background:${d.mode === '3way' ? '#dcfce7' : '#fee2e2'}; color:${d.mode === '3way' ? '#15803d' : '#b91c1c'};">Graph ${d.mode === '3way' ? 'ON' : 'OFF'}</span>`);
    else badges.push(`<span style="display:inline-block; padding:2px 8px; border-radius:4px; font-size:11px; font-weight:600; background:#f1f5f9; color:#94a3b8;">Graph OFF</span>`);

    html += `<div style="margin-bottom:8px; padding:8px 12px; background:var(--bg); border-radius:8px; font-size:12px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
      <strong>모드:</strong> ${d.mode} | <strong>엔티티:</strong> ${d.entities?.join(', ') || '없음'}
      <span style="margin-left:auto; display:flex; gap:4px;">${badges.join('')}</span>
    </div>`;

    // 3) RRF 결과
    html += '<div style="font-weight:600; margin:12px 0 4px; color:var(--primary); font-size:12px;">RRF 결과 (상위 5)</div>';
    (d.rrf || []).forEach((r, i) => {
      html += `<div style="padding:4px 0; border-bottom:1px solid var(--border); font-size:12px;">
        [${i+1}] <strong>${r.header_path}</strong>
        <span style="color:var(--text-muted)">score=${r.score.toFixed(5)}</span>
        <span style="color:var(--text-muted); font-size:11px;">(kw=${r.keyword_score.toFixed(4)} vec=${r.vector_score.toFixed(4)} graph=${r.graph_score.toFixed(4)})</span>
      </div>`;
    });

    // 4) Reranked 결과 (content_preview 포함)
    if (d.rrf_reranked?.length && !d.rrf_reranked[0].error) {
      html += '<div style="font-weight:600; margin:16px 0 4px; color:var(--green); font-size:12px;">Reranked 결과 (실제 서빙 순서)</div>';
      d.rrf_reranked.forEach((r, i) => {
        const score = r.rerank_score?.toFixed(4) || '-';
        const preview = r.content_preview || '';
        html += `<div style="padding:6px 0; border-bottom:1px solid var(--border); font-size:12px;">
          <div>[${i+1}] <strong>${r.header_path}</strong> <span style="color:var(--green); font-weight:600;">rerank=${score}</span></div>
          <div style="color:var(--text-secondary); font-size:11px; margin-top:2px; padding-left:20px; line-height:1.4;">${preview}</div>
        </div>`;
      });
    }

    resultEl.innerHTML = html;
  } catch (e) {
    resultEl.innerHTML = '<span style="color:var(--red)">오류: ' + e.message + '</span>';
  }
}

async function runQATest() {
  const model = document.getElementById('qaModel').value;
  const count = parseInt(document.getElementById('qaCount').value);
  const btn = document.getElementById('btnQA');
  const resultsEl = document.getElementById('qaResults');
  const progressEl = document.getElementById('qaProgress');
  const fillEl = document.getElementById('qaFill');
  const progressText = document.getElementById('qaProgressText');

  btn.disabled = true;
  resultsEl.innerHTML = '질문지 로드 중...';

  try {
    // 1. 질문 목록 로드
    const qRes = await fetch('/api/admin/qa-questions');
    const qData = await qRes.json();
    if (!qData.questions?.length) {
      resultsEl.innerHTML = '<span style="color:var(--red)">질문지.md를 찾을 수 없거나 질문이 없습니다</span>';
      btn.disabled = false;
      return;
    }

    // 2. 질문 수 제한: 각 홉에서 균등 추출
    let questionIds = null;
    const allQ = qData.questions;
    if (count < allQ.length) {
      const hops = {};
      allQ.forEach(q => {
        const hop = q.id.split('-')[0]; // "Q1", "Q2", ...
        if (!hops[hop]) hops[hop] = [];
        hops[hop].push(q.id);
      });
      const hopKeys = Object.keys(hops).sort();
      const perHop = Math.max(1, Math.round(count / hopKeys.length));
      questionIds = [];
      for (const hop of hopKeys) {
        questionIds.push(...hops[hop].slice(0, perHop));
        if (questionIds.length >= count) break;
      }
      questionIds = questionIds.slice(0, count);
    }

    const total = questionIds ? questionIds.length : allQ.length;
    progressEl.style.display = 'block';
    progressText.textContent = `0/${total}`;
    fillEl.style.width = '0%';
    resultsEl.innerHTML = `답변 생성 중... ${total}개 질문 (질문당 5~15초 소요)`;

    // 3. QA 테스트 실행
    const reqBody = { model };
    if (questionIds) reqBody.question_ids = questionIds;
    const r = await fetch('/api/admin/qa-test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(reqBody),
    });
    const d = await r.json();

    if (d.error) {
      resultsEl.innerHTML = `<span style="color:var(--red)">오류: ${d.error}</span>`;
      btn.disabled = false;
      return;
    }

    // 3. 결과 표시
    fillEl.style.width = '100%';
    progressText.textContent = `${d.total}/${d.total} 완료`;

    const avgLatency = d.results.length ? Math.round(d.results.reduce((s, r) => s + (r.latency || 0), 0) / d.results.length) : 0;
    let html = `<div style="margin-bottom:12px; padding:12px; background:var(--bg-secondary); border-radius:8px; display:flex; gap:16px; flex-wrap:wrap; align-items:center;">
      <span><strong>모델:</strong> ${d.model}</span>
      <span><strong>통과:</strong> <span style="color:${d.pass_rate >= 0.7 ? 'var(--green)' : 'var(--red)'}">${d.passed}/${d.total} (${Math.round(d.pass_rate * 100)}%)</span></span>
      <span><strong>비용:</strong> $${d.total_cost.toFixed(4)}</span>
      <span><strong>평균 응답:</strong> ${(avgLatency / 1000).toFixed(1)}초</span>
    </div>`;

    for (const r of d.results) {
      const icon = r.pass ? '✅' : '❌';
      const ratio = `${r.matched_keywords.length}/${r.total_keywords}`;
      const matchColor = r.match_ratio >= 0.7 ? 'var(--green)' : r.match_ratio >= 0.5 ? 'orange' : 'var(--red)';
      const latSec = r.latency ? (r.latency / 1000).toFixed(1) + '초' : '-';
      const borderColor = r.pass ? 'var(--green)' : 'var(--red)';
      html += `<div style="margin-bottom:8px; padding:10px; border-left:3px solid ${borderColor}; background:var(--bg-secondary); border-radius:4px;">
        <div style="display:flex; align-items:center; gap:8px; margin-bottom:6px;">
          <span>${icon}</span>
          <strong>${r.id}</strong>
          <span style="flex:1; color:var(--text-primary);">${r.question}</span>
          <span style="font-size:11px; color:${matchColor}; font-weight:600;">매칭 ${ratio} (${Math.round(r.match_ratio * 100)}%)</span>
          <span style="font-size:11px; color:var(--text-muted);">${latSec} | $${(r.cost || 0).toFixed(4)}</span>
        </div>
        <div style="font-size:12px; padding-left:24px;">
          <div style="margin-bottom:3px;"><span style="color:var(--text-muted);">기대:</span> ${r.expected}</div>
          <div style="margin-bottom:3px;"><span style="color:var(--text-muted);">답변:</span> ${r.answer.substring(0, 300)}${r.answer.length > 300 ? '...' : ''}</div>
          ${r.matched_keywords.length > 0 ? `<div style="color:var(--green); font-size:11px;"><strong>매칭 키워드:</strong> ${r.matched_keywords.join(', ')}</div>` : `<div style="color:var(--red); font-size:11px;">매칭 키워드 없음</div>`}
        </div>
      </div>`;
    }

    resultsEl.innerHTML = html;
  } catch (e) {
    resultsEl.innerHTML = '<span style="color:var(--red)">오류: ' + e.message + '</span>';
  }
  btn.disabled = false;
}

/* ── Server Restart ── */
async function restartServer() {
  if (!confirm('서버를 재시작할까요?')) return;
  try {
    await fetch('/api/restart', { method: 'POST' });
  } catch(e) {}
  setTimeout(() => location.reload(), 3000);
}

/* ── Init ── */
loadSetup();
