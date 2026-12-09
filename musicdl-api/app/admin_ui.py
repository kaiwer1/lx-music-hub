"""Self-contained dark-mode Admin Console HTML for musicdl-api (works at /admin and /musicdl/admin)."""

ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MusicDL 自主音源控制台</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --card-2: #0b1220;
      --border: #334155;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
      --ok: #22c55e;
      --warn: #f59e0b;
      --err: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .wrap { max-width: 1080px; margin: 0 auto; padding: 20px 16px 48px; }
    header {
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 12px; margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid var(--border);
    }
    h1 { font-size: 20px; margin: 0; display: flex; align-items: center; gap: 10px; }
    .badge {
      display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px;
      background: rgba(56,189,248,.15); color: var(--accent); border: 1px solid rgba(56,189,248,.35);
    }
    .badge.ok { background: rgba(34,197,94,.15); color: var(--ok); border-color: rgba(34,197,94,.35); }
    .badge.err { background: rgba(239,68,68,.15); color: var(--err); border-color: rgba(239,68,68,.35); }
    .badge.warn { background: rgba(245,158,11,.15); color: var(--warn); border-color: rgba(245,158,11,.35); }
    .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
    .tab-btn {
      background: var(--card); color: var(--muted); border: 1px solid var(--border);
      padding: 8px 14px; border-radius: 8px; cursor: pointer; font-size: 14px;
    }
    .tab-btn.active {
      background: var(--accent); color: #082f49; border-color: var(--accent); font-weight: 600;
    }
    .panel { display: none; }
    .panel.active { display: block; }
    .card {
      background: var(--card); border: 1px solid var(--border); border-radius: 12px;
      padding: 16px; margin-bottom: 16px;
    }
    .card h2 { font-size: 16px; margin: 0 0 12px; }
    .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; }
    .field { display: flex; flex-direction: column; gap: 4px; flex: 1 1 180px; }
    label { font-size: 12px; color: var(--muted); }
    input, select, textarea {
      background: var(--card-2); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 8px 10px; font-size: 14px; width: 100%;
    }
    input:focus, select:focus, textarea:focus { outline: none; border-color: var(--accent); }
    button {
      background: var(--accent); color: #082f49; border: none; border-radius: 8px;
      padding: 9px 14px; font-size: 14px; font-weight: 600; cursor: pointer;
    }
    button:hover { background: var(--accent-hover); }
    button.secondary {
      background: var(--card-2); color: var(--text); border: 1px solid var(--border); font-weight: 500;
    }
    button.danger { background: rgba(239,68,68,.2); color: #fca5a5; border: 1px solid rgba(239,68,68,.4); }
    button:disabled { opacity: .6; cursor: not-allowed; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 9px 8px; border-bottom: 1px solid var(--border); vertical-align: middle; }
    th { color: var(--muted); font-weight: 500; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; word-break: break-all; }
    .muted { color: var(--muted); font-size: 12px; }
    .toast {
      position: fixed; right: 16px; bottom: 16px; background: #0b1220; border: 1px solid var(--accent);
      color: var(--text); padding: 10px 14px; border-radius: 10px; font-size: 13px; z-index: 99;
      display: none; max-width: 360px; box-shadow: 0 8px 24px rgba(0,0,0,.45);
    }
    .login-box { max-width: 420px; margin: 72px auto; }
    audio { width: 100%; margin-top: 10px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div id="loginView" class="card login-box" style="display:none;">
      <h2>登录 MusicDL 自主音源后台</h2>
      <p class="muted">请输入环境变量中设置的 <code>API_KEY</code>，仅保存在当前浏览器会话。</p>
      <div class="field" style="margin-bottom:12px;">
        <label>API_KEY</label>
        <input id="loginKeyInput" type="password" placeholder="输入 API_KEY" />
      </div>
      <button onclick="doLogin()">进入控制台</button>
      <p id="loginErr" class="muted" style="color:var(--err);margin-top:8px;"></p>
    </div>

    <div id="appView" style="display:none;">
      <header>
        <h1>MusicDL 自主音源控制台 <span id="healthBadge" class="badge">加载中...</span></h1>
        <div style="display:flex;gap:8px;align-items:center;">
          <button class="secondary" onclick="loadState()">刷新状态</button>
          <button id="logoutBtn" class="secondary" onclick="doLogout()" style="display:none;">退出</button>
        </div>
      </header>

      <div class="tabs">
        <button class="tab-btn active" onclick="switchTab('test', this)">在线测歌</button>
        <button class="tab-btn" onclick="switchTab('providers', this)">音源与体检</button>
        <button class="tab-btn" onclick="switchTab('custom', this)">自定义 HTTP 源</button>
        <button class="tab-btn" onclick="switchTab('overrides', this)">单曲修复 &amp; 本地接管</button>
        <button class="tab-btn" onclick="switchTab('cookies', this)">Cookie 与日志</button>
      </div>

      <!-- Tab 1: Test -->
      <div id="tab-test" class="panel active">
        <div class="card">
          <h2>在线试听与测歌</h2>
          <div class="row">
            <div class="field" style="max-width:140px;">
              <label>来源平台</label>
              <select id="testSource">
                <option value="tx">QQ音乐 (tx)</option>
                <option value="wy">网易云 (wy)</option>
                <option value="kw">酷我 (kw)</option>
                <option value="kg">酷狗 (kg)</option>
                <option value="mg">咪咕 (mg)</option>
              </select>
            </div>
            <div class="field">
              <label>歌名</label>
              <input id="testName" placeholder="例如：晴天" value="晴天" />
            </div>
            <div class="field">
              <label>歌手（可选）</label>
              <input id="testSinger" placeholder="例如：周杰伦" value="周杰伦" />
            </div>
            <div class="field" style="max-width:130px;">
              <label>请求音质</label>
              <select id="testQuality">
                <option value="flac">FLAC 无损</option>
                <option value="320k" selected>320k</option>
                <option value="128k">128k</option>
              </select>
            </div>
            <button id="testRunBtn" onclick="runTrackTest()">测试解析</button>
          </div>
          <div id="testResult" style="margin-top:14px;"></div>
        </div>
        <div class="card">
          <h2>手机落雪在线导入链接</h2>
          <p class="muted">将下方链接复制到落雪音乐「设置 → 音乐来源 → 自定义源管理 → 在线导入」：</p>
          <div class="mono" id="importUrlBox" style="padding:10px;background:var(--card-2);border-radius:8px;border:1px solid var(--border);"></div>
        </div>
      </div>

      <!-- Tab 2: Builtin Providers & Healthcheck -->
      <div id="tab-providers" class="panel">
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
            <h2 style="margin:0;">内置解析管道开关与优先级</h2>
            <div style="display:flex;gap:8px;">
              <button class="secondary" id="checkBtn" onclick="runHealthChecks()">一键体检</button>
              <button onclick="saveBuiltinProviders()">保存配置</button>
            </div>
          </div>
          <p class="muted">数字越小越优先执行；你可以随时关闭 <code>musicdl_fallback</code>，完全只走自己的直连/自定义/本地源。</p>
          <table>
            <thead>
              <tr><th>启用</th><th>数据源</th><th>优先级</th><th>体检结果</th></tr>
            </thead>
            <tbody id="builtinTbody"></tbody>
          </table>
        </div>
      </div>

      <!-- Tab 3: Custom HTTP Providers -->
      <div id="tab-custom" class="panel">
        <div class="card">
          <h2>添加自定义 HTTP 音源（免改代码）</h2>
          <p class="muted">支持模板变量：<code>{source}</code> <code>{id}</code> <code>{name}</code> <code>{singer}</code> <code>{quality}</code> <code>{keyword}</code></p>
          <div class="row" style="margin-bottom:10px;">
            <div class="field"><label>名称</label><input id="cpName" placeholder="例如：我的聚合接口" /></div>
            <div class="field" style="max-width:110px;"><label>优先级</label><input id="cpPriority" type="number" value="15" /></div>
            <div class="field"><label>支持平台（逗号分隔）</label><input id="cpSources" value="tx,wy,kw,kg,mg" /></div>
          </div>
          <div class="row" style="margin-bottom:10px;">
            <div class="field" style="flex:2 1 360px;"><label>接口 URL 模板</label><input id="cpUrl" placeholder="https://api.example.com/song?source={source}&id={id}&br={quality}" /></div>
            <div class="field"><label>JSON 直链字段路径</label><input id="cpJsonPath" value="data.url" placeholder="例如 data.url 或 url" /></div>
            <button onclick="addCustomProvider()">添加/保存</button>
          </div>
        </div>
        <div class="card">
          <h2>已配置的自定义 HTTP 源</h2>
          <table>
            <thead><tr><th>名称</th><th>优先级</th><th>平台</th><th>URL 模板</th><th>路径</th><th>操作</th></tr></thead>
            <tbody id="customTbody"></tbody>
          </table>
        </div>
      </div>

      <!-- Tab 4: Single-Track Overrides & Local Upload -->
      <div id="tab-overrides" class="panel">
        <div class="card">
          <h2>新增单曲永久修复 / 本地无损接管</h2>
          <div class="row" style="margin-bottom:10px;">
            <div class="field" style="max-width:130px;">
              <label>原平台（可选）</label>
              <select id="ovSource">
                <option value="">任意平台</option>
                <option value="tx">QQ音乐 (tx)</option>
                <option value="wy">网易云 (wy)</option>
                <option value="kw">酷我 (kw)</option>
                <option value="kg">酷狗 (kg)</option>
                <option value="mg">咪咕 (mg)</option>
              </select>
            </div>
            <div class="field"><label>歌曲 ID（可选）</label><input id="ovId" placeholder="songmid / id" /></div>
            <div class="field"><label>歌名（必填或填 ID）</label><input id="ovName" placeholder="例如：晴天" /></div>
            <div class="field"><label>歌手（可选）</label><input id="ovSinger" placeholder="例如：周杰伦" /></div>
          </div>
          <div class="row" style="margin-bottom:10px;">
            <div class="field" style="max-width:170px;">
              <label>修复方式</label>
              <select id="ovMode" onchange="toggleOverrideMode()">
                <option value="local_file">NAS 本地音频文件</option>
                <option value="url">固定音频直链 URL</option>
                <option value="keyword">改写搜索关键词</option>
              </select>
            </div>
            <div class="field" style="flex:2 1 320px;">
              <label id="ovValueLabel">本地相对路径（或先选/上传下方文件）</label>
              <input id="ovValue" placeholder="例如 overrides/晴天 - 周杰伦.flac" />
            </div>
            <div class="field" id="ovLocalPickerWrap" style="max-width:240px;">
              <label>从 NAS 本地曲库选取</label>
              <select id="ovLocalPicker" onchange="pickLocalFile()"><option value="">-- 选择已有文件 --</option></select>
            </div>
            <button onclick="addOverride()">保存单曲修复</button>
          </div>
          <div class="row" style="padding-top:10px;border-top:1px dashed var(--border);">
            <div class="field" style="max-width:340px;">
              <label>上传本地 FLAC / MP3 到 NAS（自动填入路径）</label>
              <input id="uploadFileInput" type="file" accept=".mp3,.flac,.m4a,.wav,.ogg,.aac,.opus" />
            </div>
            <button class="secondary" onclick="uploadOverrideAudio()">上传到 NAS</button>
          </div>
        </div>
        <div class="card">
          <h2>已生效的单曲修复规则</h2>
          <table>
            <thead><tr><th>匹配条件</th><th>方式</th><th>目标值</th><th>操作</th></tr></thead>
            <tbody id="overridesTbody"></tbody>
          </table>
        </div>
      </div>

      <!-- Tab 5: Cookies & History -->
      <div id="tab-cookies" class="panel">
        <div class="card">
          <h2>平台会员 Cookie 配置（留空不修改，点清除可删除）</h2>
          <div id="cookieForm" class="row"></div>
          <div style="margin-top:12px;"><button onclick="saveCookies()">保存 Cookie</button></div>
        </div>
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <h2 style="margin:0;">最近 50 条解析日志</h2>
            <button class="secondary" onclick="loadHistory()">刷新日志</button>
          </div>
          <table>
            <thead><tr><th>时间 (UTC)</th><th>请求</th><th>状态</th><th>命中源 / 匹配</th><th>耗时</th></tr></thead>
            <tbody id="historyTbody"></tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
  <div id="toast" class="toast"></div>

<script>
const API_PREFIX = window.location.pathname.replace(/\/admin\/?$/, '');
const STORAGE_KEY = 'musicdl_admin_api_key';
let stateCache = null;
let authRequired = true;

function getKey() { return sessionStorage.getItem(STORAGE_KEY) || ''; }
function setKey(k) { sessionStorage.setItem(STORAGE_KEY, k); }

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.display = 'block';
  setTimeout(() => { el.style.display = 'none'; }, 3200);
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function apiFetch(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  const k = getKey();
  if (k) headers['X-API-Key'] = k;
  const resp = await fetch(`${API_PREFIX}${path}`, Object.assign({}, opts, { headers }));
  if (resp.status === 401) {
    showLogin('API_KEY 无效或已过期，请重新输入');
    throw new Error('Unauthorized');
  }
  const text = await resp.text();
  let data = text;
  try { data = JSON.parse(text); } catch (_) {}
  if (!resp.ok) {
    throw new Error((data && data.detail) ? data.detail : `HTTP ${resp.status}`);
  }
  return data;
}

function showLogin(errMsg = '') {
  document.getElementById('loginView').style.display = 'block';
  document.getElementById('appView').style.display = 'none';
  document.getElementById('loginErr').textContent = errMsg;
}

async function doLogin() {
  const val = document.getElementById('loginKeyInput').value.trim();
  setKey(val);
  try {
    await initApp();
  } catch (e) {
    document.getElementById('loginErr').textContent = e.message || '登录失败';
  }
}

function doLogout() {
  sessionStorage.removeItem(STORAGE_KEY);
  showLogin();
}

function switchTab(name, btn) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  if (btn) btn.classList.add('active');
  if (name === 'cookies') loadHistory();
  if (name === 'overrides') loadLocalFiles();
}

async function initApp() {
  const health = await fetch(`${API_PREFIX}/health`).then(r => r.json());
  authRequired = !!health.auth_enabled;
  document.getElementById('logoutBtn').style.display = authRequired ? 'inline-block' : 'none';
  document.getElementById('healthBadge').textContent =
    `musicdl ${health.musicdl_version} · ${health.available_clients.length} 客户端`;

  if (authRequired && !getKey()) {
    showLogin();
    return;
  }

  await loadState();
  document.getElementById('loginView').style.display = 'none';
  document.getElementById('appView').style.display = 'block';
  const k = getKey();
  const originPrefix = `${window.location.origin}${API_PREFIX}`;
  document.getElementById('importUrlBox').textContent = k
    ? `${originPrefix}/s/${encodeURIComponent(k)}/musicdl-lx-source.js`
    : `${originPrefix}/source.js`;
}

async function loadState() {
  stateCache = await apiFetch('/api/admin/state');
  renderBuiltinProviders();
  renderCustomProviders();
  renderOverrides();
  renderCookies();
}

function renderBuiltinProviders(healthMap = {}) {
  const tbody = document.getElementById('builtinTbody');
  const entries = Object.entries(stateCache.providers || {}).sort((a, b) => a[1].priority - b[1].priority);
  tbody.innerHTML = entries.map(([pid, cfg]) => {
    const h = healthMap[pid];
    const hHtml = h
      ? `<span class="badge ${h.ok ? 'ok' : 'err'}">${h.ok ? '正常' : '异常'} ${h.latency_ms}ms</span> <span class="muted">${escapeHtml(h.detail)}</span>`
      : '<span class="muted">未检测</span>';
    return `<tr>
      <td><input type="checkbox" id="bp_en_${pid}" ${cfg.enabled ? 'checked' : ''} style="width:auto;" /></td>
      <td><b>${escapeHtml(cfg.label || pid)}</b><div class="mono muted">${escapeHtml(pid)}</div></td>
      <td style="width:110px;"><input type="number" id="bp_pr_${pid}" value="${cfg.priority}" /></td>
      <td>${hHtml}</td>
    </tr>`;
  }).join('');
}

async function saveBuiltinProviders() {
  const updates = {};
  for (const pid of Object.keys(stateCache.providers || {})) {
    updates[pid] = {
      enabled: document.getElementById(`bp_en_${pid}`).checked,
      priority: Number(document.getElementById(`bp_pr_${pid}`).value || 50),
    };
  }
  await apiFetch('/api/admin/providers', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ providers: updates }),
  });
  showToast('已保存内置音源配置');
  await loadState();
}

async function runHealthChecks() {
  const btn = document.getElementById('checkBtn');
  btn.disabled = true; btn.textContent = '体检中...';
  try {
    const res = await apiFetch('/api/admin/providers/check', { method: 'POST' });
    const map = {};
    (res.results || []).forEach(r => { map[r.id] = r; });
    renderBuiltinProviders(map);
    renderCustomProviders(map);
    showToast('体检完成');
  } catch (e) {
    showToast('体检失败: ' + e.message);
  } finally {
    btn.disabled = false; btn.textContent = '一键体检';
  }
}

function renderCustomProviders(healthMap = {}) {
  const tbody = document.getElementById('customTbody');
  const list = stateCache.custom_providers || [];
  if (!list.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="muted">暂无自定义 HTTP 源</td></tr>';
    return;
  }
  tbody.innerHTML = list.map(cp => {
    const h = healthMap[cp.id];
    const hBadge = h ? `<div><span class="badge ${h.ok ? 'ok' : 'err'}">${h.ok ? '正常' : '异常'} ${h.latency_ms}ms</span></div>` : '';
    return `<tr>
      <td><b>${escapeHtml(cp.name)}</b>${hBadge}</td>
      <td>${cp.priority}</td>
      <td class="mono">${escapeHtml((cp.sources || []).join(','))}</td>
      <td class="mono">${escapeHtml(cp.url_template)}</td>
      <td class="mono">${escapeHtml(cp.json_path)}</td>
      <td><button class="danger" onclick="deleteCustomProvider('${escapeHtml(cp.id)}')">删除</button></td>
    </tr>`;
  }).join('');
}

async function addCustomProvider() {
  const payload = {
    name: document.getElementById('cpName').value.trim(),
    priority: Number(document.getElementById('cpPriority').value || 15),
    sources: document.getElementById('cpSources').value.split(',').map(s => s.trim()).filter(Boolean),
    url_template: document.getElementById('cpUrl').value.trim(),
    json_path: document.getElementById('cpJsonPath').value.trim() || 'data.url',
    enabled: true,
  };
  try {
    await apiFetch('/api/admin/custom-providers', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    document.getElementById('cpName').value = '';
    document.getElementById('cpUrl').value = '';
    showToast('已添加自定义 HTTP 源');
    await loadState();
  } catch (e) { showToast('添加失败: ' + e.message); }
}

async function deleteCustomProvider(id) {
  await apiFetch(`/api/admin/custom-providers/${encodeURIComponent(id)}`, { method: 'DELETE' });
  showToast('已删除');
  await loadState();
}

function toggleOverrideMode() {
  const mode = document.getElementById('ovMode').value;
  const lbl = document.getElementById('ovValueLabel');
  const wrap = document.getElementById('ovLocalPickerWrap');
  if (mode === 'local_file') {
    lbl.textContent = '本地相对路径（或先选/上传下方文件）';
    wrap.style.display = 'flex';
  } else if (mode === 'url') {
    lbl.textContent = '固定音频直链 URL (http/https)';
    wrap.style.display = 'none';
  } else {
    lbl.textContent = '改写后的搜索关键词（例如：晴天 周杰伦）';
    wrap.style.display = 'none';
  }
}

async function loadLocalFiles() {
  try {
    const res = await apiFetch('/api/admin/local-files');
    const sel = document.getElementById('ovLocalPicker');
    sel.innerHTML = '<option value="">-- 选择已有文件 --</option>' +
      (res.files || []).map(f => `<option value="${escapeHtml(f.rel_path)}">${escapeHtml(f.rel_path)}</option>`).join('');
  } catch (_) {}
}

function pickLocalFile() {
  const v = document.getElementById('ovLocalPicker').value;
  if (v) document.getElementById('ovValue').value = v;
}

async function uploadOverrideAudio() {
  const inp = document.getElementById('uploadFileInput');
  const file = inp.files && inp.files[0];
  if (!file) { showToast('请先选择音频文件'); return; }
  try {
    const res = await apiFetch(`/api/admin/overrides/upload?filename=${encodeURIComponent(file.name)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file,
    });
    document.getElementById('ovMode').value = 'local_file';
    toggleOverrideMode();
    document.getElementById('ovValue').value = res.rel_path;
    showToast('上传成功：' + res.rel_path);
    await loadLocalFiles();
  } catch (e) { showToast('上传失败: ' + e.message); }
}

async function addOverride() {
  const payload = {
    match_source: document.getElementById('ovSource').value,
    match_id: document.getElementById('ovId').value.trim(),
    match_name: document.getElementById('ovName').value.trim(),
    match_singer: document.getElementById('ovSinger').value.trim(),
    mode: document.getElementById('ovMode').value,
    value: document.getElementById('ovValue').value.trim(),
  };
  try {
    await apiFetch('/api/admin/overrides', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    showToast('单曲修复规则已保存');
    await loadState();
  } catch (e) { showToast('保存失败: ' + e.message); }
}

function renderOverrides() {
  const tbody = document.getElementById('overridesTbody');
  const list = stateCache.overrides || [];
  if (!list.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="muted">暂无单曲修复规则</td></tr>';
    return;
  }
  tbody.innerHTML = list.map(o => `<tr>
    <td><b>${escapeHtml(o.match_name || o.match_id)}</b> <span class="muted">${escapeHtml(o.match_singer)} (${escapeHtml(o.match_source || '任意')})</span></td>
    <td><span class="badge">${escapeHtml(o.mode)}</span></td>
    <td class="mono">${escapeHtml(o.value)}</td>
    <td><button class="danger" onclick="deleteOverride('${escapeHtml(o.id)}')">删除</button></td>
  </tr>`).join('');
}

async function deleteOverride(id) {
  await apiFetch(`/api/admin/overrides/${encodeURIComponent(id)}`, { method: 'DELETE' });
  showToast('已删除修复规则');
  await loadState();
}

function renderCookies() {
  const labels = { tx: 'QQ音乐 (tx)', wy: '网易云 (wy)', kw: '酷我 (kw)', kg: '酷狗 (kg)', mg: '咪咕 (mg)' };
  const cookies = stateCache.cookies || {};
  document.getElementById('cookieForm').innerHTML = Object.keys(labels).map(src => {
    const info = cookies[src] || {};
    const status = info.set ? `<span class="badge ok">已配置 ${escapeHtml(info.preview)}</span>` : '<span class="muted">未配置</span>';
    return `<div class="field" style="flex:1 1 280px;">
      <label>${labels[src]} ${status}</label>
      <div style="display:flex;gap:6px;">
        <input id="ck_${src}" type="password" placeholder="粘贴新 Cookie（留空则保持不变）" />
        <button class="secondary" onclick="clearCookie('${src}')">清除</button>
      </div>
    </div>`;
  }).join('');
}

async function saveCookies() {
  const updates = {};
  for (const src of ['tx','wy','kw','kg','mg']) {
    const v = document.getElementById(`ck_${src}`).value.trim();
    if (v) updates[src] = v;
  }
  if (!Object.keys(updates).length) { showToast('未填写新 Cookie'); return; }
  await apiFetch('/api/admin/cookies', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cookies: updates }),
  });
  showToast('Cookie 已更新');
  await loadState();
}

async function clearCookie(src) {
  await apiFetch('/api/admin/cookies', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cookies: { [src]: '' } }),
  });
  showToast(`已清除 ${src} Cookie`);
  await loadState();
}

async function runTrackTest() {
  const btn = document.getElementById('testRunBtn');
  const out = document.getElementById('testResult');
  const src = document.getElementById('testSource').value;
  const name = document.getElementById('testName').value.trim();
  const singer = document.getElementById('testSinger').value.trim();
  const quality = document.getElementById('testQuality').value;
  btn.disabled = true; btn.textContent = '解析中...';
  const t0 = performance.now();
  try {
    const qs = new URLSearchParams({ source: src, name, singer, quality }).toString();
    const res = await apiFetch(`/api/v1/url?${qs}`);
    const ms = Math.round(performance.now() - t0);
    out.innerHTML = `
      <div style="padding:12px;background:var(--card-2);border:1px solid var(--border);border-radius:8px;">
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px;">
          <span class="badge ok">成功 ${ms}ms</span>
          <span class="badge">${escapeHtml(res.matched_source)}</span>
          <span class="badge">${escapeHtml(res.ext || 'audio')}</span>
          ${res.fallback_used ? '<span class="badge warn">已跨平台换源</span>' : '<span class="badge ok">原平台命中</span>'}
          <button class="secondary" style="margin-left:auto;padding:4px 10px;font-size:12px;" onclick="prefillOverride('${escapeHtml(src)}','${escapeHtml(name)}','${escapeHtml(singer)}')">为此歌添加修复</button>
        </div>
        <div class="muted">${escapeHtml(res.matched_name)} - ${escapeHtml(res.matched_singer)}</div>
        <div class="mono" style="margin-top:6px;">${escapeHtml(res.url)}</div>
        <audio controls src="${escapeHtml(res.url)}"></audio>
      </div>`;
  } catch (e) {
    out.innerHTML = `<span class="badge err">解析失败</span> <span class="muted">${escapeHtml(e.message)}</span>`;
  } finally {
    btn.disabled = false; btn.textContent = '测试解析';
  }
}

function prefillOverride(src, name, singer) {
  document.getElementById('ovSource').value = src;
  document.getElementById('ovName').value = name;
  document.getElementById('ovSinger').value = singer;
  switchTab('overrides', document.querySelectorAll('.tab-btn')[3]);
}

async function loadHistory() {
  try {
    const res = await apiFetch('/api/admin/history');
    const tbody = document.getElementById('historyTbody');
    const list = res.history || [];
    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="muted">暂无解析记录</td></tr>';
      return;
    }
    tbody.innerHTML = list.map(h => `<tr>
      <td class="mono muted">${escapeHtml(h.ts)}</td>
      <td><b>${escapeHtml(h.name || h.id)}</b> <span class="muted">${escapeHtml(h.singer)} (${escapeHtml(h.source)}/${escapeHtml(h.quality)})</span></td>
      <td><span class="badge ${h.status === 'ok' ? 'ok' : 'err'}">${h.status === 'ok' ? '成功' : '失败'}</span></td>
      <td class="mono">${escapeHtml(h.provider || h.error)} ${h.ext ? `[${escapeHtml(h.ext)}]` : ''}</td>
      <td>${h.elapsed_ms}ms</td>
    </tr>`).join('');
  } catch (_) {}
}

initApp();
</script>
</body>
</html>
"""
