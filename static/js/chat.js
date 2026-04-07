/* ── Models ── */
const MODELS = [
  { id: 'gemini-2.0-flash',    name: 'Gemini Flash',     cost: '$0.10' },
  { id: 'gemini-2.0-flash-lite', name: 'Gemini Lite',    cost: '$0.075' },
  { id: 'gpt-4o-mini',         name: 'GPT-4o Mini',      cost: '$0.15' },
  { id: 'gpt-4o',              name: 'GPT-4o',           cost: '$2.50' },
  { id: 'claude-sonnet',       name: 'Claude Sonnet',    cost: '$3.00' },
  { id: 'claude-haiku',        name: 'Claude Haiku',     cost: '$0.80' },
  { id: 'qwen3-32b',           name: 'Qwen3-32B',       cost: '$0.08' },
  { id: 'qwen3-vl-32b-dgx',   name: 'Qwen3-VL (DGX)',  cost: '$0' },
  { id: 'qwen3.5-35b-dgx',  name: 'Qwen3.5-35B (DGX)', cost: '$0' },
];

const sel = document.getElementById('modelSelect');
MODELS.forEach(m => {
  const opt = document.createElement('option');
  opt.value = m.id;
  opt.textContent = `${m.name}  (${m.cost}/M)`;
  sel.appendChild(opt);
});

let sessions = {};
let compareMode = false;
// comparePanels: array of { id: unique, model: modelId }
let comparePanels = [];
let panelCounter = 0;

function sid(m) {
  if (!sessions[m]) sessions[m] = 's_' + Math.random().toString(36).substr(2, 9);
  return sessions[m];
}

function esc(t) {
  const d = document.createElement('div');
  d.textContent = t;
  return d.innerHTML;
}

function buildModelOptions(selectedId) {
  return MODELS.map(m =>
    `<option value="${m.id}" ${m.id === selectedId ? 'selected' : ''}>${m.name} (${m.cost}/M)</option>`
  ).join('');
}

/* ── Compare mode ── */
function toggleCompare() {
  compareMode = document.getElementById('optCompare').checked;
  const inputArea = document.getElementById('inputArea');
  if (compareMode) {
    inputArea.classList.add('compare-mode');
    if (comparePanels.length === 0) {
      const current = sel.value;
      const other = MODELS.find(m => m.id !== current);
      comparePanels = [
        { id: ++panelCounter, model: current },
        { id: ++panelCounter, model: other ? other.id : current },
      ];
    }
  } else {
    inputArea.classList.remove('compare-mode');
  }
  renderChat();
}

function addPanel() {
  // Pick first model not already used, or fallback to first model
  const usedModels = new Set(comparePanels.map(p => p.model));
  const available = MODELS.find(m => !usedModels.has(m.id));
  comparePanels.push({ id: ++panelCounter, model: available ? available.id : MODELS[0].id });
  renderChat();
}

function removePanel(panelId) {
  if (comparePanels.length <= 2) return;
  comparePanels = comparePanels.filter(p => p.id !== panelId);
  renderChat();
}

function changePanelModel(panelId, newModel) {
  const panel = comparePanels.find(p => p.id === panelId);
  if (panel) panel.model = newModel;
}

function renderChat() {
  const container = document.getElementById('chatContainer');
  if (compareMode) {
    let html = '<div class="chat-compare" id="chatCompare">';
    comparePanels.forEach(p => {
      html += `<div class="compare-panel" data-panel-id="${p.id}">
        <div class="compare-panel-header">
          <select onchange="changePanelModel(${p.id}, this.value)">${buildModelOptions(p.model)}</select>
          <button class="remove-panel" onclick="removePanel(${p.id})" title="패널 삭제">&times;</button>
        </div>
        <div class="messages" id="panel-${p.id}"></div>
      </div>`;
    });
    html += '<div class="compare-add-panel" onclick="addPanel()" title="패널 추가"><span class="add-icon">+</span><span class="add-label">추가</span></div>';
    html += '</div>';
    container.innerHTML = html;
  } else {
    container.innerHTML = '<div class="chat-single" id="chatSingle"><div class="messages" id="msgArea"><div class="empty-state"><div class="icon">&#128172;</div><p>질문을 입력하면 RAG 기반 답변을 생성합니다</p></div></div></div>';
  }
}

/* ── Add message ── */
function addMsg(target, role, text, extra = {}) {
  const body = document.getElementById(target);
  if (!body) return null;

  const empty = body.querySelector('.empty-state');
  if (empty) empty.remove();

  const div = document.createElement('div');
  div.className = `message ${role}`;

  if (role === 'user') {
    div.innerHTML = `<div class="bubble">${esc(text)}</div>`;
  } else {
    const modelId = extra.model || '';

    let badges = '';
    if (extra.cached) badges += '<span class="badge cached">CACHE</span>';
    if (extra.confidence) badges += `<span class="badge ${extra.confidence.level}">${extra.confidence.label}</span>`;
    if (extra.stats?.verified === true) badges += '<span class="badge high">검증됨</span>';
    else if (extra.stats?.verified === false) badges += '<span class="badge low">검증 실패</span>';

    let srcHtml = '';
    if (extra.sources?.length) {
      srcHtml = '<div class="sources"><div class="sources-title">출처</div>';
      extra.sources.forEach(s => {
        const pg = s.page_range ? `<span class="page">p.${s.page_range}</span> ` : '';
        srcHtml += `<div class="source-item">${pg}${esc(s.header || s.chunk_id)}</div>`;
      });
      srcHtml += '</div>';
    }

    let metaHtml = '<div class="msg-meta">';
    if (badges) metaHtml += badges;
    if (extra.stats) {
      const s = extra.stats;
      metaHtml += `<span class="stats-row"><span>${s.input_tokens || 0}+${s.output_tokens || 0} tok</span><span>$${(s.cost || 0).toFixed(5)}</span><span>${s.latency || 0}ms</span></span>`;
    }
    metaHtml += `<span class="feedback-btns"><button onclick="fb(this,'${modelId}','positive')">&#9650; 도움됨</button><button onclick="fb(this,'${modelId}','negative')">&#9660; 개선필요</button></span>`;
    metaHtml += '</div>';

    div.innerHTML = `<div class="bubble">${marked.parse(text)}${srcHtml}</div>${metaHtml}`;
  }

  body.appendChild(div);
  body.scrollTop = body.scrollHeight;
  return div;
}

/* ── Send Query ── */
async function sendQuery() {
  const inp = document.getElementById('queryInput');
  const q = inp.value.trim();
  if (!q) return;

  const btn = document.getElementById('sendBtn');
  btn.disabled = true;
  inp.value = '';

  const cache = document.getElementById('optCache').checked;
  const stream = document.getElementById('optStream').checked;
  const cypher = document.getElementById('optCypher').checked;

  if (compareMode) {
    comparePanels.forEach(p => addMsg(`panel-${p.id}`, 'user', q));
    await Promise.all(comparePanels.map(p =>
      stream
        ? streamChat(`panel-${p.id}`, p.model, q, cache, cypher)
        : normalChat(`panel-${p.id}`, p.model, q, cache, cypher)
    ));
  } else {
    const m = sel.value;
    addMsg('msgArea', 'user', q);
    if (stream) {
      await streamChat('msgArea', m, q, cache, cypher);
    } else {
      await normalChat('msgArea', m, q, cache, cypher);
    }
  }

  btn.disabled = false;
  inp.focus();
}

async function normalChat(target, m, q, cache, cypher) {
  const body = document.getElementById(target);
  body.insertAdjacentHTML('beforeend', '<div class="loading">응답 생성 중...</div>');
  try {
    const r = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: q, model: m, use_cache: cache, use_cypher: cypher, session_id: sid(m) })
    });
    const d = await r.json();
    body.querySelector('.loading')?.remove();
    addMsg(target, 'assistant', d.answer || d.error || 'Error', {
      model: m, confidence: d.confidence, sources: d.sources,
      stats: d.stats, cached: d.stats?.cached
    });
  } catch (e) {
    body.querySelector('.loading')?.remove();
    addMsg(target, 'assistant', '오류: ' + e.message, { model: m });
  }
}

async function streamChat(target, m, q, cache, cypher) {
  const body = document.getElementById(target);
  const div = document.createElement('div');
  div.className = 'message assistant';
  div.innerHTML = '<div class="bubble"><span class="streaming-cursor"></span></div>';
  body.appendChild(div);
  const bubble = div.querySelector('.bubble');
  let full = '', sources = [];

  try {
    const r = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: q, model: m, use_cache: cache, use_cypher: cypher, session_id: sid(m) })
    });
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        try {
          const d = JSON.parse(line.slice(6));
          if (d.type === 'chunk') {
            full += d.text;
            bubble.innerHTML = marked.parse(full) + '<span class="streaming-cursor"></span>';
          } else if (d.type === 'sources') {
            sources = d.sources || [];
          } else if (d.type === 'done') {
            let srcHtml = '';
            if (sources.length) {
              srcHtml = '<div class="sources"><div class="sources-title">출처</div>';
              sources.forEach(s => {
                const pg = s.page_range ? `<span class="page">p.${s.page_range}</span> ` : '';
                srcHtml += `<div class="source-item">${pg}${esc(s.header || s.chunk_id)}</div>`;
              });
              srcHtml += '</div>';
            }
            bubble.innerHTML = marked.parse(full) + srcHtml;

            let metaHtml = '<div class="msg-meta">';
            if (d.verified === true) metaHtml += '<span class="badge high">검증됨</span>';
            else if (d.verified === false) metaHtml += '<span class="badge low">검증 실패</span>';
            metaHtml += `<span class="feedback-btns"><button onclick="fb(this,'${m}','positive')">&#9650; 도움됨</button><button onclick="fb(this,'${m}','negative')">&#9660; 개선필요</button></span>`;
            metaHtml += '</div>';
            div.insertAdjacentHTML('beforeend', metaHtml);
          }
        } catch (e) {}
      }
      body.scrollTop = body.scrollHeight;
    }
  } catch (e) {
    bubble.innerHTML = `<span style="color:var(--red)">오류: ${e.message}</span>`;
  }
}

/* ── Feedback ── */
async function fb(btn, m, type) {
  btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  try {
    await fetch('/api/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: '', answer: '', model: m, feedback: type, comment: '' })
    });
  } catch (e) {}
}

/* ── Server Restart ── */
async function restartServer() {
  if (!confirm('서버를 재시작할까요?')) return;
  try {
    await fetch('/api/restart', { method: 'POST' });
    setTimeout(() => location.reload(), 2000);
  } catch (e) {
    setTimeout(() => location.reload(), 2000);
  }
}

/* ── Cache ── */
async function clearCache() {
  if (!confirm('캐시를 초기화할까요?')) return;
  await fetch('/api/cache', { method: 'DELETE' });
  loadCacheInfo();
}

async function loadCacheInfo() {
  try {
    const r = await fetch('/api/cache/stats'), d = await r.json();
    document.getElementById('cacheInfo').textContent = `캐시 ${d.total_entries || 0}건 | HIT ${d.total_hits || 0} | 절약 $${(d.total_saved || 0).toFixed(4)}`;
  } catch (e) {}
}

loadCacheInfo();
