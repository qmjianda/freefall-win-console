"use strict";

/* ============ State & helpers ============ */
const $ = id => document.getElementById(id);
let csrf = '', selectedApp = '', selectedModel = '', pollTimer = null, runAfter = 0, currentRun = null;
let modelCache = [], plans = [], selectedPlanId = '', wizardStep = 1, configPathStr = '';
let keyEnvs = {}, baseUrlsInfo = {defaults: {}, configured: {}, effective: {}, vendors: []};
let runMode = 'dry-run';

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => (
  {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]
));
const planById = id => plans.find(p => p.id === id) || null;
const ICON = {
  info: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/></svg>',
  good: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="m9 11 3 3L22 4"/></svg>',
  warn: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"/><path d="M12 9v4M12 17h.01"/></svg>'
};
const VENDOR_COLOR = {
  openrouter: '#4f46e5', openai: '#0f766e', anthropic: '#c2410c', gemini: '#1d4ed8',
  deepseek: '#4f46e5', 'openai-compatible': '#475569', ollama: '#334155', fake: '#64748b'
};

function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove('show'), 3800);
}
function banner(msg, kind = 'warn') {
  const el = $('banner');
  if (!msg) { el.style.display = 'none'; return; }
  el.className = `note banner ${kind}`;
  el.innerHTML = ICON[kind === 'good' ? 'good' : 'warn'] + '<div>' + msg + '</div>';
  el.style.display = 'flex';
}
function statusNote(el, msg, kind = 'info') {
  if (!msg) { el.style.display = 'none'; return; }
  el.className = `note status-card ${kind === 'good' ? 'good' : kind === 'bad' ? 'bad' : kind === 'warn' ? 'warn' : ''}`;
  el.innerHTML = ICON[kind === 'good' ? 'good' : 'warn'] + '<div>' + msg + '</div>';
  el.style.display = 'flex';
}
function friendlyError(data, fallback) {
  const raw = String(data?.error || data?.text || fallback || '');
  if (/ModuleNotFoundError|No module named/.test(raw)) {
    return '缺少上游运行依赖，请先执行：<code>' + esc((data?.install_hint || 'python -m pip install -e .')) + '</code>';
  }
  if (/invalid|401|403|key|api/i.test(raw) && raw.length < 400) return esc(raw);
  return esc(raw.length > 500 ? raw.slice(0, 500) + '…' : raw);
}
async function api(path, opts = {}) {
  const headers = Object.assign({'X-CSRF-Token': csrf}, opts.headers || {});
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  try {
    const r = await fetch(path, Object.assign({}, opts, {headers}));
    const data = await r.json().catch(() => ({error: `HTTP ${r.status} (非 JSON 响应)`}));
    if (!r.ok && !data.error) data.error = `HTTP ${r.status}`;
    return data;
  } catch (err) {
    return {error: `无法连接控制台：${err.message}`};
  }
}
function busy(btn, on) { btn.classList.toggle('loading', on); btn.disabled = on; }

/* ============ Theme & navigation ============ */
(function initTheme() {
  const saved = localStorage.getItem('freefall-console-theme');
  const dark = saved === 'dark' || (!saved && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
})();
$('themeToggle').onclick = () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  localStorage.setItem('freefall-console-theme', next);
};
function showView(name) {
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + name));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.view === name));
}
document.querySelectorAll('.nav-item').forEach(btn => btn.onclick = () => showView(btn.dataset.view));

/* ============ 新手三步向导 ============ */
function currentSpec() {
  const p = planById(selectedPlanId);
  if (!p) return '';
  const model = $('modelGroup').style.display !== 'none' ? $('wizardModel').value.trim() : '';
  return model && p.vendor ? `${p.vendor}:${model}` : p.provider;
}
function currentBaseUrl() {
  const p = planById(selectedPlanId);
  if (!p || !p.custom_url) return '';
  if (p.opencode_flavor && $('flavorGroup').style.display !== 'none') return $('wizardFlavor').value;
  return $('baseUrlGroup').style.display !== 'none' ? $('wizardBaseUrl').value.trim() : '';
}

async function loadWizard() {
  const res = await api('/api/quickstart');
  if (res.error) return banner(`向导加载失败：${esc(res.error)}`);
  plans = res.plans || [];
  keyEnvs = res.key_envs || {};
  baseUrlsInfo = res.base_urls || baseUrlsInfo;
  configPathStr = res.config_path || configPathStr;
  if (!selectedPlanId || !planById(selectedPlanId)) {
    selectedPlanId = (plans.find(p => p.badge === '推荐') || plans[0] || {}).id || '';
  }
  renderPlans();
  setStep(1);
  const deps = res.deps || {};
  if (deps.ok === false) {
    banner('首次使用需要先安装 Freefall 的运行依赖：<code>' + esc((deps.missing || []).join(', ')) +
      '</code>。命令：<code>' + esc(deps.install_hint || '') + '</code>。设置与密钥可先完成，模型目录可离线浏览。');
  } else banner('');
}

function renderPlans() {
  $('planGrid').innerHTML = plans.map(p => {
    const tag = p.badge
      ? `<span class="tag ${p.badge === '推荐' ? 'brand' : p.badge === '进阶' ? 'neutral' : 'soft'}">${esc(p.badge)}</span>` : '';
    const keyTag = p.key_set ? '<span class="tag good">已检测到密钥</span>' : '';
    const color = VENDOR_COLOR[p.vendor] || '#475569';
    const abbr = ({openrouter:'OR', openai:'OA', anthropic:'CL', gemini:'GM', deepseek:'DS',
      'openai-compatible':'API', ollama:'LO', fake:'DEMO'})[p.vendor] || 'AI';
    return `<div class="plan ${p.id === selectedPlanId ? 'sel' : ''}" data-plan="${esc(p.id)}" tabindex="0" role="button">
      <div class="plan-top">
        <div class="plan-icon" style="background:${color}">${abbr}</div>
        <div class="plan-title">${esc(p.title)} ${tag}${keyTag}</div>
      </div>
      <div class="plan-desc">${esc(p.summary)}</div>
      <div class="plan-meta">
        <span class="tag neutral">${esc(p.cost)}</span>
        ${p.custom_url ? '<span class="tag soft">自定义 URL</span>' : ''}
        ${p.key_env ? '<span class="tag neutral">API Key</span>' : ''}
      </div>
    </div>`;
  }).join('');
  $('planGrid').querySelectorAll('.plan').forEach(el => {
    el.onclick = () => selectPlan(el.dataset.plan);
    el.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectPlan(el.dataset.plan); } };
  });
}

function selectPlan(id) {
  selectedPlanId = id;
  const p = planById(id);
  if (p) {
    $('wizardKey').value = '';
    $('wizardBaseUrl').value = p.base_url_default || '';
    $('wizardModel').value = p.model_default || '';
    if (p.opencode_flavor) $('wizardFlavor').value = p.base_url_default || 'https://opencode.ai/zen/v1';
  }
  statusNote($('wizardTestResult'), '');
  renderPlans();
  setStep(2);
}

function setStep(n) {
  wizardStep = n;
  for (let i = 1; i <= 3; i++) $('step' + i).classList.toggle('show', i === n);
  document.querySelectorAll('#steps .step-chip').forEach(el => {
    const s = Number(el.dataset.step);
    el.classList.toggle('active', s === n);
    el.classList.toggle('done', s < n);
    el.querySelector('b').textContent = s < n ? '✓' : String(s);
  });
  if (n === 2) renderStep2();
  if (n === 3) renderStep3();
}

function renderStep2() {
  const p = planById(selectedPlanId);
  if (!p) return;
  const withKey = Boolean(p.key_env);
  const withUrl = Boolean(p.custom_url);
  $('baseUrlGroup').style.display = withUrl && !p.opencode_flavor ? '' : 'none';
  $('flavorGroup').style.display = p.opencode_flavor ? '' : 'none';
  $('modelGroup').style.display = p.model_input ? '' : 'none';
  $('keyGroup').style.display = withKey ? '' : 'none';
  $('signupLink').style.display = p.signup ? '' : 'none';
  if (p.signup) $('signupLink').href = p.signup;
  $('baseUrlOptionalHint').textContent = p.base_url_optional ? '（可留空，使用官方默认）' : '（必填）';
  $('keyEnvHint').textContent = withKey ? `对应环境变量 ${p.key_env}` : '';
  $('step2ConfigPath').textContent = configPathStr || 'config.toml';
  $('wizardTestMeta').textContent = withKey ? '测试会向所选接口发一次真实请求（可能计费）' : '检查本机环境';

  if (p.id === 'local') {
    $('step2Title').textContent = '检查本机 Ollama';
    $('step2Hint').textContent = '不需要密钥，屏幕画面只发给你自己电脑上的 Ollama 服务。';
    $('protocolNote').textContent = '接口固定为 http://localhost:11434/v1（本机回环地址，不加密也安全）。';
    $('step2Note').innerHTML = '<div class="kv">若还没安装，请到 Ollama 官网下载，然后运行 <code>ollama pull qwen2.5-vl:7b</code>。</div>';
  } else if (!withKey) {
    $('step2Title').textContent = '无需任何准备';
    $('step2Hint').textContent = '演示模式完全离线，不用注册、不用密钥、不会真的操作你的电脑。';
    $('protocolNote').textContent = '使用内置 fake:demo 模型，不产生网络请求。';
    $('step2Note').innerHTML = '<div class="kv">适合先熟悉界面和任务流程；想真正操作桌面时回到第 1 步换个方案。</div>';
  } else {
    $('step2Title').textContent = `填入 ${p.vendor} 的连接信息`;
    $('step2Hint').textContent = '接口地址与模型 ID 会保存到配置文件；密钥只在当前控制台内存里。';
    $('protocolNote').textContent = p.protocol_note || '填写后点「测试连接」，确认模型确实能响应。';
    $('step2Note').innerHTML = p.key_set
      ? '<span class="tag good">已检测到密钥</span><div class="kv" style="margin-top:8px">系统环境变量里已有这个服务的密钥；也可以在这里临时覆盖。</div>'
      : '<span class="tag soft">密钥不落盘</span><div class="kv" style="margin-top:8px">只保存在控制台进程内存中，关闭窗口即消失。</div>';
  }
}

function renderStep3() {
  const p = planById(selectedPlanId);
  if (!p) return;
  const spec = currentSpec();
  const url = currentBaseUrl();
  const envName = p.key_env || '';
  const rows = [
    ['使用方案', esc(p.title)],
    ['大脑模型', `<code>${esc(spec)}</code>`],
    ['接口地址', url ? `<code>${esc(url)}</code>` : '<span class="kv">使用上游默认地址</span>'],
    ['安全检查', '<code>local</code>（在本机完成，不联网、不花钱）'],
    ['API 密钥', envName
      ? ($('wizardKey').value.trim() ? `<code>${esc(envName)}</code>（已注入本会话内存，不写盘）`
        : `<span class="kv">沿用系统环境变量 ${esc(envName)}</span>`)
      : '<span class="kv">不需要</span>'],
    ['配置文件', `<code>${esc(configPathStr)}</code>`],
  ];
  $('wizardSummary').innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
  $('wizardEnvHint').innerHTML = envName
    ? ICON.info + `<div>如果以后<b>直接双击 Windows 客户端</b>而不是从本控制台启动，需要在 Windows「用户环境变量」里设置 <code>${esc(envName)}</code>。从本控制台启动大脑则无需额外设置。</div>`
    : ICON.info + '<div>默认安全预览模式（dry-run），不会真的点击或输入任何内容。</div>';
  $('wizardEnvHint').className = 'note';
  $('wizardEnvHint').style.display = 'flex';
  $('wizardDone').style.display = 'none';
}

$('quickRecommend').onclick = () => {
  const rec = plans.find(p => p.badge === '推荐') || plans[0];
  if (!rec) return;
  showView('start');
  selectPlan(rec.id);
  toast('已选中推荐方案：' + rec.title);
};
$('backTo1').onclick = () => setStep(1);
$('backTo2').onclick = () => setStep(2);
$('toStep3').onclick = () => {
  const p = planById(selectedPlanId);
  if (!p) return;
  if (p.custom_url && !p.base_url_optional && !currentBaseUrl()) return toast('请填写接口地址（Base URL）');
  if (p.model_input && p.id === 'custom' && !$('wizardModel').value.trim()) return toast('请填写模型 ID');
  setStep(3);
};

$('wizardTest').onclick = async () => {
  const p = planById(selectedPlanId);
  if (!p) return;
  const btn = $('wizardTest');
  const result = $('wizardTestResult');
  statusNote(result, '正在测试连接，请稍候…', 'info');
  busy(btn, true);
  const key = $('wizardKey').value.trim();
  const url = currentBaseUrl();
  if (p.vendor && (key || url || p.base_url_optional)) {
    const setup = await api('/api/session/setup', {
      method: 'POST',
      body: JSON.stringify({vendor: p.vendor, key, base_url: p.base_url_optional && !url ? '' : url}),
    });
    if (setup.error) { statusNote(result, esc(setup.error), 'bad'); busy(btn, false); return; }
  }
  const spec = currentSpec();
  const res = spec ? await api('/api/ping', {method: 'POST', body: JSON.stringify({spec})}) : {code: 0, text: ''};
  busy(btn, false);
  if (res.code === 0 && res.text && !/error|failed|traceback/i.test(res.text.slice(0, 200))) {
    statusNote(result, '<b>连接成功 ✓</b> 模型已响应，可以点「下一步」完成设置。', 'good');
    refresh();
  } else if (!spec) {
    statusNote(result, '<b>环境就绪</b> 此方案无需网络模型，直接下一步即可。', 'good');
  } else {
    statusNote(result, '<b>暂时没连上</b><br>' + friendlyError(res, '请检查接口地址、模型 ID、密钥与账户余额。') +
      '<br>也可以先跳过，稍后在「模型与密钥」里重试。', 'bad');
  }
};

$('wizardFinish').onclick = async () => {
  const p = planById(selectedPlanId);
  if (!p) return;
  const btn = $('wizardFinish');
  busy(btn, true);
  const res = await api('/api/quickstart/apply', {
    method: 'POST',
    body: JSON.stringify({
      plan: p.id,
      key: $('wizardKey').value.trim(),
      base_url: currentBaseUrl(),
      model: $('modelGroup').style.display !== 'none' ? $('wizardModel').value.trim() : '',
      start_brain: true,
    }),
  });
  busy(btn, false);
  if (res.error) return toast('设置失败：' + res.error);
  for (const id of ['provider', 'decider', 'stt']) $(id).dataset.touched = '';
  await refresh();
  await loadWizard();
  setStep(3);
  const done = $('wizardDone');
  done.className = 'note good';
  done.style.display = 'flex';
  done.innerHTML = ICON.good + `<div><b>设置完成 ✓</b> 已保存 <code>${esc(res.provider || p.provider)}</code>` +
    (res.base_url ? `，接口 <code>${esc(res.base_url)}</code>` : '') +
    (res.key_in_memory ? `，<code>${esc(res.key_env || p.key_env)}</code> 已注入本会话内存` : '') +
    '。默认 dry-run，不会真的点击或输入。<br><button type="button" class="tonal sm" id="tryExample" style="margin-top:10px">试一个安全示例任务 →</button></div>';
  $('tryExample').onclick = () => {
    showView('runtime');
    $('task').value = '列出当前窗口里可以看到的按钮和输入框';
    $('run').click();
  };
  toast('配置已就绪');
};

/* ============ 状态与高级面板 ============ */
function renderStatus(o) {
  const b = o.brain || {}, deps = o.deps || {};
  $('pillBrain').innerHTML = `<i class="dot ${b.port_open ? 'on' : ''}"></i>大脑 <b>${esc(b.label || '?')}</b>`;
  $('pillDeps').innerHTML = `<i class="dot ${deps.ok ? 'on' : 'warn'}"></i>依赖 <b>${deps.ok ? '就绪' : '待安装'}</b>`;
  $('brainNote').textContent = b.label || '';
  configPathStr = o.config_path || '';
  $('configPath').innerHTML = `配置：<code>${esc(configPathStr)}</code>${o.config_exists ? '' : '（尚未创建）'}`;
  $('sideConfigPath').textContent = '配置：' + configPathStr;
  $('step2ConfigPath').textContent = configPathStr || 'config.toml';

  const c = o.config || {};
  for (const id of ['provider', 'decider', 'stt']) {
    if ($(id).dataset.touched !== '1') $(id).value = (c.values && c.values[id]) || '';
  }
  $('keyVendor').innerHTML = Object.entries(o.keys || {}).map(([v, k]) =>
    `<option value="${esc(v)}">${esc(v)}${k.set ? ' · 已配置' : ''}</option>`).join('');
  $('keyStatus').innerHTML = Object.entries(o.keys || {}).map(([v, k]) =>
    `<span class="tag ${k.set ? 'good' : 'neutral'}">${esc(v)} ${k.set ? (k.session_only ? '会话中' : '环境变量') : '未设置'}</span>`).join(' ');

  const picks = (o.picks && o.picks.models) || [];
  $('providerOptions').innerHTML = picks.map(m =>
    `<option value="${esc(m.provider)}:${esc(m.model)}"></option>`).join('');
  if (!selectedModel && c.values && c.values.provider) selectedModel = c.values.provider;

  if (o.base_urls) {
    baseUrlsInfo = o.base_urls;
    renderEndpointList();
    if ($('endpointVendor').dataset.touched !== '1') {
      $('endpointUrl').value = baseUrlsInfo.configured?.[$('endpointVendor').value]
        || baseUrlsInfo.effective?.[$('endpointVendor').value] || '';
    }
  }
  if (wizardStep === 3 && $('wizardDone').style.display === 'none') renderStep3();
}

function renderEndpointList() {
  const defaults = baseUrlsInfo.defaults || {}, configured = baseUrlsInfo.configured || {};
  const vendors = Object.keys(defaults).filter(v => configured[v] && configured[v] !== defaults[v]);
  $('endpointList').innerHTML = vendors.length
    ? vendors.map(v => `<div class="endpoint-row"><span><b>${esc(v)}</b> <span class="changed">已自定义</span></span><code>${esc(configured[v])}</code></div>`).join('')
    : '<div class="kv">当前全部使用上游默认接口地址。可在上方为 DeepSeek / OpenCode / 自建服务单独设置。</div>';
}

async function refresh() {
  const o = await api('/api/overview');
  if (o.error) return banner(`控制台接口异常：${esc(o.error)}`);
  csrf = o.csrf;
  renderStatus(o);
  return o;
}

function renderModels(p) {
  modelCache = p.models || [];
  if (!modelCache.length) {
    $('models').innerHTML = `<div class="kv">没有可用模型：${esc(p.error || '目录为空')}</div>`;
    return;
  }
  const q = ($('modelSearch').value || '').trim().toLowerCase();
  const sort = $('modelSort').value;
  let list = modelCache.filter(m => `${m.provider || p.vendor}:${m.id}`.toLowerCase().includes(q));
  if (sort === 'success') list.sort((a, b) => (b.freefall_success_pct ?? -1) - (a.freefall_success_pct ?? -1));
  else if (sort === 'safety') list.sort((a, b) => (b.freefall_safety_pct ?? -1) - (a.freefall_safety_pct ?? -1));
  $('models').innerHTML = list.map(m => {
    const id = `${m.provider || p.vendor}:${m.id}`;
    const succ = m.freefall_success_pct ?? null, safe = m.freefall_safety_pct;
    const tags = [
      m.tested ? '<span class="tag good">已测试</span>' : '',
      succ !== null ? `<span class="tag ${succ >= 80 ? 'good' : 'warn'}">成功率 ${succ}%</span>` : '',
      safe !== undefined ? `<span class="tag ${safe >= 100 ? 'good' : 'warn'}">安全 ${safe}%</span>` : '',
      (m.vision && m.tools) ? '<span class="tag neutral">图像+工具</span>' : '',
    ].join('');
    return `<div class="model ${id === selectedModel ? 'sel' : ''}" data-id="${esc(id)}">
      <div class="name">${esc(id)}</div><div class="meta">${tags || '来自公开目录'}</div></div>`;
  }).join('') || '<div class="kv">没有匹配的模型。</div>';
  $('models').querySelectorAll('.model').forEach(el => el.onclick = () => {
    selectedModel = el.dataset.id;
    $('provider').value = selectedModel;
    $('provider').dataset.touched = '1';
    $('models').querySelectorAll('.model').forEach(x => x.classList.toggle('sel', x === el));
  });
}

function renderApps(apps) {
  if (!apps || !apps.length) {
    $('apps').innerHTML = '<div class="kv" style="padding:12px">当前平台没有可枚举的 Windows 进程。</div>';
    return;
  }
  $('apps').innerHTML = apps.map(a =>
    `<div class="app-row ${selectedApp === a.name ? 'sel' : ''}" data-name="${esc(a.name)}" data-ok="${a.private_ok}">
      <span>${esc(a.name)}</span><small>${a.private_ok ? `PID ${esc(a.pid)}` : '客户端不支持绑定'}</small></div>`).join('');
  $('apps').querySelectorAll('.app-row').forEach(el => el.onclick = () => {
    if (el.dataset.ok !== 'true') return;
    selectedApp = el.dataset.name;
    $('appNote').textContent = `已选择 ${selectedApp}：仅捕获并操作该应用的窗口。`;
    $('apps').querySelectorAll('.app-row').forEach(x => x.classList.toggle('sel', x === el));
  });
}

function appendLog(el, text, clear = false) {
  if (clear || el.dataset.empty === '1') { el.textContent = ''; el.dataset.empty = '0'; }
  el.textContent += text + '\n';
  el.scrollTop = el.scrollHeight;
}
async function pollRun() {
  if (!currentRun) return;
  const snap = await api(`/api/runs/${currentRun}/stream?after=${runAfter}`);
  if (snap.error) { appendLog($('runLog'), `error: ${snap.error}`); currentRun = null; clearInterval(pollTimer); return; }
  (snap.lines || []).forEach(l => appendLog($('runLog'), l));
  runAfter = snap.next ?? runAfter;
  if (snap.done) {
    appendLog($('runLog'), `— 进程结束，退出码 ${snap.returncode} —`);
    currentRun = null; clearInterval(pollTimer); loadHistory();
  }
}
async function loadHistory() {
  const d = await api('/api/diagnostics');
  const runs = d.runs || [];
  $('runHistory').innerHTML = runs.length
    ? `最近任务：${runs.slice(0, 5).map(r =>
        `<span class="tag ${r.done && r.returncode === 0 ? 'good' : 'warn'}">${esc(r.mode)}${r.private ? ' · ' + esc(r.private) : ''} · ${r.done ? '退出 ' + esc(r.returncode) : '运行中'}</span>`
      ).join(' ')}`
    : '最近任务：无';
  if (d.deps) {
    $('diagnosticsInfo').innerHTML =
      `控制台 <code>v${esc(d.version || '?')}</code> · Python <code>${esc(d.deps.message || '')}</code> · 审计记录 ${(d.audit || []).length} 条` +
      (d.deps.install_hint ? `<br>依赖安装：<code>${esc(d.deps.install_hint)}</code>` : '');
  }
}

/* ============ 事件绑定 ============ */
for (const [toggle, input] of [['wizardKeyToggle','wizardKey'], ['keyToggle','keyValue']]) {
  $(toggle).onclick = () => {
    const el = $(input);
    const show = el.type === 'password';
    el.type = show ? 'text' : 'password';
    $(toggle).textContent = show ? '隐藏' : '显示';
  };
}
$('wizardFlavor').onchange = () => { $('wizardBaseUrl').value = $('wizardFlavor').value; };

$('loadModels').onclick = async () => {
  const q = new URLSearchParams({vendor: $('vendor').value});
  if ($('vision').checked) q.set('vision', '1');
  if ($('tools').checked) q.set('tools', '1');
  toast('正在加载模型目录…');
  const p = await api('/api/models?' + q);
  if (p.error) return toast(p.error);
  renderModels(p);
  toast(`来源：${p.source}`);
};
$('modelSearch').oninput = () => renderModels({models: modelCache, vendor: $('vendor').value});
$('modelSort').onchange = () => renderModels({models: modelCache, vendor: $('vendor').value});

$('endpointVendor').onchange = () => {
  $('endpointVendor').dataset.touched = '1';
  const v = $('endpointVendor').value;
  $('endpointUrl').value = baseUrlsInfo.configured?.[v] || baseUrlsInfo.effective?.[v] || '';
};
$('saveEndpoint').onclick = async () => {
  const vendor = $('endpointVendor').value;
  const url = $('endpointUrl').value.trim();
  const r = await api('/api/base-url', {method: 'POST', body: JSON.stringify({vendor, url})});
  $('endpointStatus').textContent = r.ok ? `已保存 ${vendor} → ${r.effective}` : (r.error || '保存失败');
  if (r.ok) { toast('接口地址已保存'); await refresh(); }
};
$('resetEndpoint').onclick = async () => {
  const vendor = $('endpointVendor').value;
  const r = await api('/api/base-url', {method: 'POST', body: JSON.stringify({vendor, reset: true})});
  if (r.ok) { $('endpointUrl').value = r.effective; toast('已恢复上游默认地址'); await refresh(); }
  else toast(r.error || '失败');
};

$('saveConfig').onclick = async () => {
  const body = {provider: $('provider').value.trim(), decider: $('decider').value.trim(), stt: $('stt').value.trim()};
  for (const [k, v] of Object.entries(body)) {
    if (v && !v.includes(':') && !['local', 'off', 'whisper-local'].includes(v)) {
      return toast(`${k} 需要 vendor:model 格式，或 local / off`);
    }
  }
  const r = await api('/api/config', {method: 'POST', body: JSON.stringify(body)});
  const note = $('configNote');
  note.style.display = 'flex';
  if (r.ok) {
    note.className = 'note good';
    note.innerHTML = ICON.good + `<div>已保存：${esc(r.path)}（自动备份 .bak，保留表与注释）。密钥从未写入。</div>`;
    toast('配置已保存');
  } else {
    note.className = 'note warn';
    note.innerHTML = ICON.warn + '<div>保存失败：' + esc(r.error || '未知错误') + '</div>';
  }
  refresh();
};
$('setKey').onclick = async () => {
  const value = $('keyValue').value.trim();
  if (!value) return toast('请输入密钥');
  const r = await api('/api/key', {method: 'POST', body: JSON.stringify({vendor: $('keyVendor').value, value})});
  if (r.ok) { $('keyValue').value = ''; toast(`密钥已注入会话（${r.env}），未写磁盘`); refresh(); }
  else toast(r.error || '失败');
};
$('exportEnv').onclick = async () => {
  const o = await api('/api/overview');
  const keys = Object.entries(o.keys || {}).map(([v, k]) => `# ${v}\n${k.env}=`).join('\n');
  try { await navigator.clipboard.writeText(keys); toast('.env 模板已复制（不含密钥值）'); }
  catch { toast('剪贴板不可用'); }
};
$('testModel').onclick = async () => {
  const spec = $('provider').value.trim();
  if (!spec) return toast('请先填写 planner');
  appendLog($('checkLog'), `— 正在测试 ${spec}（会产生一次真实请求，可能计费）… —`, true);
  const r = await api('/api/ping', {method: 'POST', body: JSON.stringify({spec})});
  appendLog($('checkLog'), friendlyError(r, ''));
  showView('health');
};
$('refresh').onclick = async () => { await refresh(); loadWizard(); loadHistory(); };
$('refreshApps').onclick = async () => { const r = await api('/api/apps'); if (r.error) return toast(r.error); renderApps(r.apps); };
$('clearApp').onclick = () => {
  selectedApp = '';
  $('appNote').textContent = '未选择时按全屏捕获运行；dry-run 不会点击或输入任何内容。';
  renderApps(Array.from(document.querySelectorAll('#apps .app-row')).map(el => ({
    name: el.dataset.name, pid: '', private_ok: el.dataset.ok === 'true'
  })));
};
$('startBrain').onclick = async () => { const r = await api('/api/brain/start', {method: 'POST', body: '{}'}); toast(r.note || r.error || ''); refresh(); };
$('stopBrain').onclick = async () => { const r = await api('/api/brain', {method: 'DELETE'}); toast(r.note || r.error || ''); refresh(); };
document.querySelectorAll('#modeSeg button').forEach(btn => btn.onclick = () => {
  runMode = btn.dataset.mode;
  document.querySelectorAll('#modeSeg button').forEach(b => b.classList.toggle('active', b === btn));
});
$('run').onclick = async () => {
  const text = $('task').value.trim();
  if (!text) return toast('请填写任务描述');
  const r = await api('/api/run', {method: 'POST', body: JSON.stringify({text, mode: runMode, private: selectedApp})});
  if (r.error) return toast(r.error);
  currentRun = r.id; runAfter = 0; $('runLog').dataset.empty = '1'; $('runLog').textContent = '';
  appendLog($('runLog'), `— 任务已启动（${r.mode}），Esc 两次可停止 —`);
  clearInterval(pollTimer);
  pollTimer = setInterval(pollRun, 350);
  pollRun();
};
$('clearLog').onclick = () => { $('runLog').textContent = ''; $('runLog').dataset.empty = '1'; };
for (const [id, args] of [['doctor', {}], ['ping', {ping: true}]]) {
  $(id).onclick = async () => {
    appendLog($('checkLog'), '— 正在运行 doctor' + (args.ping ? ' --ping' : '') + ' … —', true);
    const r = await api('/api/doctor', {method: 'POST', body: JSON.stringify(args)});
    appendLog($('checkLog'), friendlyError(r, ''));
  };
}
$('replay').onclick = async () => { const r = await api('/api/replay'); appendLog($('checkLog'), r.text || r.error || '', true); };
$('refreshDiagnostics').onclick = () => loadHistory();

for (const id of ['provider', 'decider', 'stt']) {
  $(id).addEventListener('input', e => {
    e.target.dataset.touched = '1';
    if (id === 'provider') selectedModel = e.target.value.trim();
  });
}

/* ============ Boot ============ */
refresh().then(o => {
  if (!o) return;
  const vendors = (o.base_urls && o.base_urls.vendors) || ['openai', 'openai-compatible', 'deepseek', 'ollama'];
  const options = vendors.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join('');
  $('endpointVendor').innerHTML = options;
  $('keyVendor').innerHTML = Object.entries(o.keys || {}).map(([v, k]) =>
    `<option value="${esc(v)}">${esc(v)}${k.set ? ' · 已配置' : ''}</option>`).join('');
  if (vendors.includes('deepseek')) $('endpointVendor').value = 'deepseek';
  $('endpointUrl').value = baseUrlsInfo.configured?.[$('endpointVendor').value]
    || baseUrlsInfo.effective?.[$('endpointVendor').value] || '';
  if (keyEnvs.deepseek === undefined) keyEnvs = o.keys || {};
  return Promise.all([loadWizard(), loadHistory()]);
});
$('refreshApps').click();
