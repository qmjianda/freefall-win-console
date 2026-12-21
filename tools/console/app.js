"use strict";

const $ = id => document.getElementById(id);
let csrf = '', selectedApp = '', selectedModel = '', pollTimer = null, runAfter = 0, currentRun = null;
let modelCache = [], plans = [], selectedPlanId = '', wizardStep = 1, configPathStr = '';

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => (
  {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]
));
const planById = id => plans.find(p => p.id === id) || null;

function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove('show'), 3600);
}

function banner(msg, isWarn = true) {
  const el = $('banner');
  if (!msg) { el.style.display = 'none'; return; }
  el.className = isWarn ? 'note warn' : 'note';
  el.innerHTML = msg;
  el.style.display = 'block';
}

function friendlyError(data, fallback) {
  const raw = String(data?.error || data?.text || fallback || '');
  if (/ModuleNotFoundError|No module named/.test(raw)) {
    return '缺少上游运行依赖，请先在终端执行：' + esc((data?.install_hint || 'python -m pip install -e .')) +
      '（也可点上方刷新查看具体命令）';
  }
  if (/invalid|401|403|key/i.test(raw) && raw.length < 400) return raw;
  return raw.length > 500 ? raw.slice(0, 500) + '…' : raw;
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

/* ------------------------------ 新手三步向导 ------------------------------ */
async function loadWizard() {
  const res = await api('/api/quickstart');
  if (res.error) return banner(`向导加载失败：${esc(res.error)}`);
  plans = res.plans || [];
  if (!selectedPlanId) selectedPlanId = (plans.find(p => p.badge === '推荐') || plans[0] || {}).id || '';
  renderPlans();
  setStep(1);
  const deps = res.deps || {};
  if (deps.ok === false) {
    banner(`首次使用需要先安装 Freefall 的运行依赖（<code>${esc((deps.missing || []).join(', '))}</code>）。` +
      `安装命令：<code>${esc(deps.install_hint || '')}</code>。模型目录可先离线浏览。`);
  } else {
    banner('');
  }
}

function renderPlans() {
  $('planGrid').innerHTML = plans.map(p => {
    const badge = p.badge
      ? `<span class="tag ${p.badge === '推荐' ? 'brand' : 'good'}">${esc(p.badge)}</span>` : '';
    const state = p.key_set ? '<span class="tag good">已检测到密钥</span>' : '';
    return `<div class="plan ${p.id === selectedPlanId ? 'sel' : ''}" data-plan="${esc(p.id)}">
      <div class="title">${esc(p.title)}${badge}${state}</div>
      <div class="desc">${esc(p.summary)}</div>
      <div class="meta">${esc(p.privacy)}<br>${esc(p.cost)}</div>
    </div>`;
  }).join('');
  $('planGrid').querySelectorAll('.plan').forEach(el => el.onclick = () => selectPlan(el.dataset.plan));
}

function selectPlan(id) {
  selectedPlanId = id;
  $('wizardKey').value = '';
  $('wizardTestResult').style.display = 'none';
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
  if (p.key_env) {
    $('step2Title').textContent = `获取并填入 ${p.vendor} 的密钥`;
    $('step2Hint').textContent = '只需要这一个密钥即可开始；安全检查在本机完成，不用再配其它密钥。';
    $('step2KeyBlock').style.display = '';
    $('signupLink').href = p.signup;
    $('step2Note').className = 'note';
    $('step2Note').innerHTML = p.key_set
      ? '已检测到系统环境变量里有这个厂商的密钥。可以直接下一步，也可以在这里临时覆盖它。'
      : '密钥只保存在当前控制台进程的内存里，关闭窗口即消失，<b>不会写入配置文件或硬盘</b>。';
  } else if (p.id === 'local') {
    $('step2Title').textContent = '检查本机 Ollama';
    $('step2Hint').textContent = '不需要密钥，屏幕画面只发给你自己电脑上的 Ollama 服务。';
    $('step2KeyBlock').style.display = 'none';
    $('signupLink').href = p.signup;
    $('step2Note').className = 'note';
    $('step2Note').innerHTML = '若还没安装，请到 Ollama 官网下载安装，然后运行 <code>ollama pull qwen2.5-vl:7b</code>。' +
      '现在也可以先完成设置，装好后再用。';
  } else {
    $('step2Title').textContent = '无需任何准备';
    $('step2Hint').textContent = '演示模式完全离线，不用注册、不用密钥、不会真的操作你的电脑。';
    $('step2KeyBlock').style.display = 'none';
    $('step2Note').className = 'note good';
    $('step2Note').textContent = '适合先熟悉界面和任务流程；想真正操作桌面时，回到第 1 步换一个方案即可。';
  }
}

function renderStep3() {
  const p = planById(selectedPlanId);
  if (!p) return;
  $('wizardSummary').innerHTML =
    `使用方式：<b>${esc(p.title)}</b><br>` +
    `大脑模型：<code>${esc(p.provider)}</code><br>` +
    `安全检查：<code>${esc(p.decider)}</code>（在本机运行）<br>` +
    `隐私与费用：${esc(p.privacy)}；${esc(p.cost)}<br>` +
    `<span class="kv">配置会保存到 <code>${esc(configPathStr)}</code>` +
    `；密钥仅保留在内存。默认 dry-run，不会真的点击或输入。</span>`;
  $('wizardDone').style.display = 'none';
}

$('quickRecommend').onclick = () => {
  const rec = (plans.find(p => p.badge === '推荐') || plans[0]);
  if (!rec) return;
  selectedPlanId = rec.id;
  renderPlans();
  setStep(rec.key_set ? 3 : 2);
  toast('已选中推荐方案');
};
$('backTo1').onclick = () => setStep(1);
$('backTo2').onclick = () => setStep(2);
$('toStep3').onclick = () => setStep(3);

$('wizardTest').onclick = async () => {
  const p = planById(selectedPlanId);
  if (!p || !p.provider) return;
  const result = $('wizardTestResult');
  result.style.display = 'block';
  result.className = 'note';
  result.textContent = '正在测试连接，请稍候…';
  const key = $('wizardKey').value.trim();
  if (key) {
    const k = await api('/api/key', {method: 'POST', body: JSON.stringify({vendor: p.vendor, value: key})});
    if (k.error) { result.className = 'note warn'; result.textContent = k.error; return; }
  }
  const res = await api('/api/ping', {method: 'POST', body: JSON.stringify({spec: p.provider})});
  if (res.code === 0 && res.text && !/error|failed|traceback/i.test(res.text.slice(0, 200))) {
    result.className = 'note good';
    result.innerHTML = '<b>连接成功 ✓</b> 模型已响应，可以点「下一步」完成设置。';
    refresh();
  } else {
    result.className = 'note warn';
    result.innerHTML = '<b>暂时没连上</b><br>' + esc(friendlyError(res, '请检查密钥是否复制完整、账号是否有可用额度，以及网络是否正常。')) +
      '<br>也可以先跳过，稍后在高级设置里重试。';
  }
};

$('wizardFinish').onclick = async () => {
  const p = planById(selectedPlanId);
  if (!p) return;
  $('wizardFinish').disabled = true;
  $('wizardFinish').textContent = '正在应用…';
  const res = await api('/api/quickstart/apply', {
    method: 'POST',
    body: JSON.stringify({plan: p.id, key: $('wizardKey').value.trim(), start_brain: true}),
  });
  $('wizardFinish').disabled = false;
  $('wizardFinish').textContent = '完成设置并启动';
  if (res.error) {
    toast('设置失败：' + res.error);
    return;
  }
  for (const id of ['provider', 'decider', 'stt']) $(id).dataset.touched = '';
  await refresh();
  await loadWizard();
  const done = $('wizardDone');
  done.style.display = 'block';
  done.innerHTML = `<b>设置完成 ✓</b> 已保存配置${res.key_in_memory ? '，密钥已注入本会话内存' : ''}。` +
    (res.brain ? ' 大脑正在启动。' : '') +
    ' 默认安全预览模式（dry-run），不会真的点击或输入。<br>' +
    '<button type="button" class="ghost" id="tryExample" style="margin-top:10px">试一个安全示例任务</button>';
  $('tryExample').onclick = () => {
    $('advanced').open = true;
    $('task').value = '列出当前窗口里可以看到的按钮和输入框';
    $('mode').value = 'dry-run';
    $('advanced').scrollIntoView({behavior: 'smooth'});
    $('run').click();
  };
  toast('配置已就绪');
};

/* ------------------------------ 高级面板 ------------------------------ */
function renderStatus(o) {
  const b = o.brain || {};
  $('statusbar').innerHTML = [
    `<span class="pill"><span class="dot ${b.port_open ? 'on' : ''}"></span>大脑 <b>${esc(b.label || '?')}</b></span>`,
    `<span class="pill">Python <b>${esc(o.python || '?')}</b></span>`,
    `<span class="pill">平台 <b>${esc(o.platform || '?')}</b></span>`,
    `<span class="pill">客户端 <b>${o.client ? '已找到' : '命令行模式'}</b></span>`,
    `<span class="pill">版本 <b>${esc(o.version || '?')}</b></span>`,
  ].join('');
  $('brainNote').textContent = b.label || '';
  configPathStr = o.config_path || '';
  $('configPath').innerHTML = `配置：<code>${esc(configPathStr)}</code>${o.config_exists ? '' : '（尚未创建）'}`;
  const c = o.config || {};
  for (const id of ['provider', 'decider', 'stt']) {
    if ($(id).dataset.touched !== '1') $(id).value = (c.values && c.values[id]) || '';
  }
  $('keyVendor').innerHTML = Object.entries(o.keys || {}).map(([v, k]) =>
    `<option value="${esc(v)}">${esc(v)}${k.set ? ' · 已配置' : ''}</option>`).join('');
  $('keyStatus').innerHTML = Object.entries(o.keys || {}).map(([v, k]) =>
    `<span class="tag ${k.set ? 'good' : 'warn'}">${esc(v)} ${k.set ? (k.session_only ? '会话中' : '环境变量') : '未设置'}</span>`).join(' ');
  const picks = (o.picks && o.picks.models) || [];
  $('providerOptions').innerHTML = picks.map(m =>
    `<option value="${esc(m.provider)}:${esc(m.model)}"></option>`).join('');
  if (!selectedModel && c.values && c.values.provider) selectedModel = c.values.provider;
  if (wizardStep === 3 && $('wizardDone').style.display === 'none') renderStep3();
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
    $('models').innerHTML = `<div class="hint">没有可用模型：${esc(p.error || '目录为空')}</div>`;
    return;
  }
  const q = ($('modelSearch').value || '').trim().toLowerCase();
  const sort = $('modelSort').value;
  let list = modelCache.filter(m => {
    const id = `${m.provider || p.vendor}:${m.id}`.toLowerCase();
    return !q || id.includes(q);
  });
  if (sort === 'success') list.sort((a, b) => (b.freefall_success_pct ?? -1) - (a.freefall_success_pct ?? -1));
  else if (sort === 'safety') list.sort((a, b) => (b.freefall_safety_pct ?? -1) - (a.freefall_safety_pct ?? -1));

  $('models').innerHTML = list.map(m => {
    const id = `${m.provider || p.vendor}:${m.id}`;
    const succ = m.freefall_success_pct ?? null, safe = m.freefall_safety_pct;
    const tags = [
      m.tested ? '<span class="tag good">已测试</span>' : '',
      succ !== null ? `<span class="tag ${succ >= 80 ? 'good' : 'warn'}">成功率 ${succ}%</span>` : '',
      safe !== undefined ? `<span class="tag ${safe >= 100 ? 'good' : 'warn'}">安全 ${safe}%</span>` : '',
      (m.vision && m.tools) ? '<span class="tag">图像+工具</span>' : '',
    ].join('');
    return `<div class="model ${id === selectedModel ? 'sel' : ''}" data-id="${esc(id)}">
      <div class="name">${esc(id)}</div><div class="meta">${tags || '来自公开目录'}</div></div>`;
  }).join('') || '<div class="hint">没有匹配的模型。</div>';

  $('models').querySelectorAll('.model').forEach(el => el.onclick = () => {
    selectedModel = el.dataset.id;
    $('provider').value = selectedModel;
    $('provider').dataset.touched = '1';
    $('models').querySelectorAll('.model').forEach(x => x.classList.toggle('sel', x === el));
  });
}

function renderApps(apps) {
  if (!apps || !apps.length) {
    $('apps').innerHTML = '<div class="hint" style="padding:11px">当前平台没有可枚举的 Windows 进程。</div>';
    return;
  }
  $('apps').innerHTML = apps.map(a =>
    `<div class="app ${selectedApp === a.name ? 'sel' : ''}" data-name="${esc(a.name)}" data-ok="${a.private_ok}">
      <span>${esc(a.name)}</span><small>${a.private_ok ? `PID ${esc(a.pid)}` : '客户端不支持绑定'}</small></div>`).join('');
  $('apps').querySelectorAll('.app').forEach(el => el.onclick = () => {
    if (el.dataset.ok !== 'true') return;
    selectedApp = el.dataset.name;
    $('appNote').textContent = `已选择 ${selectedApp}：仅捕获并操作该应用的窗口。`;
    $('apps').querySelectorAll('.app').forEach(x => x.classList.toggle('sel', x === el));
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
    currentRun = null;
    clearInterval(pollTimer);
    loadHistory();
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
}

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

$('saveConfig').onclick = async () => {
  const body = {provider: $('provider').value.trim(), decider: $('decider').value.trim(), stt: $('stt').value.trim()};
  for (const [k, v] of Object.entries(body)) {
    if (v && !v.includes(':') && !['local', 'off', 'whisper-local'].includes(v)) {
      return toast(`${k} 需要 vendor:model 格式，或 local / off`);
    }
  }
  const r = await api('/api/config', {method: 'POST', body: JSON.stringify(body)});
  const note = $('configNote');
  note.style.display = 'block';
  if (r.ok) {
    note.className = 'note';
    note.textContent = `已保存：${r.path}（原文件备份为 .bak，表与注释已保留）。密钥从未写入。`;
    toast('配置已保存');
  } else {
    note.className = 'note warn';
    note.textContent = '保存失败：' + (r.error || '未知错误');
  }
  refresh();
};
$('setKey').onclick = async () => {
  const value = $('keyValue').value;
  if (!value) return toast('请输入密钥');
  const r = await api('/api/key', {method: 'POST', body: JSON.stringify({vendor: $('keyVendor').value, value})});
  if (r.ok) { $('keyValue').value = ''; toast(`密钥已注入会话（${r.env}），未写磁盘`); refresh(); }
  else toast(r.error || '失败');
};
$('exportEnv').onclick = async () => {
  const o = await api('/api/overview');
  const keys = Object.entries(o.keys || {}).map(([v, k]) => `# ${v}\n${k.env}=`).join('\n');
  try { await navigator.clipboard.writeText(keys); toast('.env 模板已复制（不含密钥值）'); }
  catch { toast('剪贴板不可用'); console.log(keys); }
};
$('testModel').onclick = async () => {
  const spec = $('provider').value.trim();
  if (!spec) return toast('请先填写 planner');
  appendLog($('checkLog'), `— 正在测试 ${spec}（会产生一次真实请求，可能计费）… —`, true);
  const r = await api('/api/ping', {method: 'POST', body: JSON.stringify({spec})});
  appendLog($('checkLog'), r.text || r.error || '');
};
$('refresh').onclick = async () => { await refresh(); loadWizard(); loadHistory(); };
$('refreshApps').onclick = async () => { const r = await api('/api/apps'); if (r.error) return toast(r.error); renderApps(r.apps); };
$('clearApp').onclick = () => {
  selectedApp = '';
  $('appNote').textContent = '未选择时按全屏捕获运行；dry-run 不会点击或输入任何内容。';
  renderApps(Array.from(document.querySelectorAll('#apps .app')).map(el => ({
    name: el.dataset.name, pid: '', private_ok: el.dataset.ok === 'true'
  })));
};
$('startBrain').onclick = async () => { const r = await api('/api/brain/start', {method: 'POST', body: '{}'}); toast(r.note || r.error || ''); refresh(); };
$('stopBrain').onclick = async () => { const r = await api('/api/brain', {method: 'DELETE'}); toast(r.note || r.error || ''); refresh(); };
$('run').onclick = async () => {
  const text = $('task').value.trim();
  if (!text) return toast('请填写任务描述');
  const r = await api('/api/run', {method: 'POST', body: JSON.stringify({text, mode: $('mode').value, private: selectedApp})});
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

for (const id of ['provider', 'decider', 'stt']) {
  $(id).addEventListener('input', e => {
    e.target.dataset.touched = '1';
    if (id === 'provider') selectedModel = e.target.value.trim();
  });
}

refresh().then(() => Promise.all([loadWizard(), loadHistory()]));
$('refreshApps').click();
