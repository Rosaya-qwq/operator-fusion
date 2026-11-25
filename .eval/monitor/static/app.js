
const fmt = t => t ? new Date(t*1000).toLocaleString('zh-CN',{hour12:false}) : '-';
const num = v => (v===null||v===undefined) ? '-' : v.toFixed(3);
const expandedDevices = new Set();   // 展开详情的设备
const healthCache = {};             // device -> 自检详情
const HEALTH_LABEL = {ok:'正常', warn:'有异常', fail:'不可用', absent:'无 NPU', unknown:'检查中'};
const HEALTH_COLOR = {ok:'#11663d', warn:'#8a4b16', fail:'#93212b', absent:'#57606a', unknown:'#8b949e'};
function renderHealth(all, backend){
  const scope = backend ? all.filter(d => d.backend === backend) : all;
  document.getElementById('hc-scope').textContent =
    backend ? ('当前关卡类型：' + backend + '（' + scope.length + ' 台）') : '';
  const box = document.getElementById('hc-list');
  if(!scope.length){
    box.innerHTML = '<div class="muted">当前关卡没有在线设备</div>';
    return;
  }
  box.innerHTML = scope.map(d => {
    const st = d.health || 'unknown';
    const color = HEALTH_COLOR[st] || '#57606a';
    const label = HEALTH_LABEL[st] || st;
    const studentNotes = {warn:'设备报告告警。如执行失败，请联系助教。', fail:'设备暂不可用，请联系助教。', absent:'设备未就绪，请联系助教。', unknown:'正在检查设备状态。', ok:'设备可用。'};
    const note = studentNotes[st] || '';
    const open = expandedDevices.has(d.device);
    return `<div style="padding:6px 0;border-bottom:1px solid #f0f2f4">
      <div><b>${d.device}</b>
        <span style="color:${color};font-weight:600">${label}</span>
        <span class="muted">队列 ${d.queued}</span>
        <span style="float:right;font-size:12px">
          <a href="#" data-check="${d.device}" style="color:#1f6feb;text-decoration:none">${open ? '收起' : '详情'}</a>
        </span></div>
      <div class="muted" style="font-size:12px;line-height:1.4">${note || '—'}</div>
      <div id="detail-${d.device}" style="display:${open ? 'block' : 'none'};font-size:12px;margin-top:6px"></div>
    </div>`;
  }).join('');
  // 重建 DOM 后恢复已展开设备的内容
  scope.forEach(d => {
    if(expandedDevices.has(d.device) && healthCache[d.device]){
      renderDetail(d.device, healthCache[d.device]);
    }
  });
}
function renderDevices(all, backend){
  const list = backend ? all.filter(d => d.backend === backend) : all;
  document.getElementById('d-scope').textContent =
    backend ? ('当前关卡需要 ' + backend) : '';
  const full = list.filter(d => d.queued + Number(d.running) >= d.capacity).length;
  const idle = list.filter(d => d.queued === 0 && !d.running).length;
  document.getElementById('d-total').textContent = list.length;
  document.getElementById('d-idle').textContent = idle;
  document.getElementById('d-busy').textContent = list.length - idle;
  document.getElementById('d-full').textContent = full;
  const unhealthy = list.filter(d => d.health === 'fail').length;
  const unhealthyEl = document.getElementById('d-unhealthy');
  unhealthyEl.textContent = unhealthy ? ('异常 ' + unhealthy + ' 台（npu_check 排查）') : '';
  unhealthyEl.style.color = unhealthy ? '#b41f28' : '#8b949e';
  const by = {};
  list.forEach(d => { (by[d.backend] = by[d.backend] || []).push(d); });
  document.getElementById('d-bybackend').textContent = Object.keys(by).sort().map(b => {
    const arr = by[b];
    const id = arr.filter(x => x.queued === 0 && !x.running).length;
    return b + ' ' + arr.length + ' 台（空闲 ' + id + '）';
  }).join('   ·   ');
}
const STATUS_LABEL = {
  OK: '成功', QUEUED: '排队中', RUNNING: '运行中',
  BUILD_ERROR: '编译失败', RUNTIME_ERROR: '运行失败', TIMEOUT: '执行超时',
  QUEUE_TIMEOUT: '排队超时', QUEUE_FULL: '设备已满', JOB_CONFLICT: '重复任务',
  FETCH_INVALID: '仓库地址无效', FETCH_AUTH: '仓库认证失败',
  FETCH_NOTFOUND: '仓库不存在', FETCH_TIMEOUT: '拉取超时', FETCH_SIZE: '仓库过大',
  SOURCE_INVALID: '源码文件缺失', INVALID_REQUEST: '请求无效',
  COMPILE_TIMEOUT: '编译超时', ERROR: '执行错误',
};
const STATUS_COLOR = {
  OK: '#3fb950', BUILD_ERROR: '#f85149', RUNTIME_ERROR: '#f85149',
  TIMEOUT: '#d29922', QUEUE_TIMEOUT: '#d29922', QUEUE_FULL: '#d29922',
  FETCH_AUTH: '#f85149', FETCH_INVALID: '#f85149', FETCH_NOTFOUND: '#f85149',
  FETCH_TIMEOUT: '#d29922', FETCH_SIZE: '#d29922', SOURCE_INVALID: '#f85149',
  COMPILE_TIMEOUT: '#d29922', ERROR: '#f85149',
};
function statusLabel(status){ return STATUS_LABEL[status] || status || '-'; }

const seenJobs = new Set();
const seenStages = new Set();
function termLine(text, color){
  const el = document.getElementById('terminal');
  if(!el) return;
  const span = document.createElement('span');
  if(color) span.style.color = color;
  span.textContent = text + '\n';
  el.appendChild(span);
  el.scrollTop = el.scrollHeight;
  while(el.childNodes.length > 800) el.removeChild(el.firstChild);
}
function stamp(){
  return new Date().toLocaleTimeString('zh-CN', {hour12:false});
}
function renderTerminal(d){
  const out = d.result_output;
  if(out && out.job_id){
    const key = 'out:' + out.job_id + ':' + String(out.logs || '').length;
    if(!seenStages.has(key)){
      seenStages.add(key);
      termLine('[' + stamp() + '] ── 执行输出 ──');
      // 过滤掉纯数值行（矩阵结果会是一大串数字），只留有意义的输出
      const lines = (out.logs || '').split('\n')
        .filter(l => l.trim() && !/^[\s\d.,\-eE+]+$/.test(l.trim()));
      if(!lines.length){
        termLine('    （容器只输出了矩阵数值，无其他日志）', '#8b949e');
      }
      lines.slice(0, 40).forEach(line => {
        const shown = line.length > 200 ? line.slice(0, 200) + ' …' : line;
        termLine('    ' + shown, '#8b949e');
      });
      if(lines.length > 40) termLine('    …（共 ' + lines.length + ' 行，已截断）', '#8b949e');
      termLine('[' + stamp() + '] ── 输出结束 ──');
    }
  }
  (d.stage_events || []).forEach(e => {
    const key = (e.job_id || '') + ':' + (e.stage || '') + ':' + (e.message || '');
    if(seenStages.has(key)) return;
    seenStages.add(key);
    termLine('[' + stamp() + '] ' + (e.message || e.stage), '#8b949e');
  });
  (d.jobs || []).forEach(j => {
    const key = (j.job_id || '') + ':' + (j.status || '');
    if(seenJobs.has(key)) return;
    seenJobs.add(key);
    if(!j.status) return;
    const label = statusLabel(j.status);
    let line = '[' + stamp() + '] ' + (j.device || '-') + '  ' + label;
    if(label !== j.status) line += '(' + j.status + ')';
    if(j.wait_s !== null && j.wait_s !== undefined) line += '  排队 ' + j.wait_s + 's';
    if(j.run_s !== null && j.run_s !== undefined) line += '  执行 ' + j.run_s + 's';
    if(j.message) line += '\n    ' + String(j.message).split('\n')[0].slice(0, 200);
    termLine(line, STATUS_COLOR[j.status]);
  });
}
document.getElementById('term-clear').addEventListener('click', (ev) => {
  ev.preventDefault();
  document.getElementById('terminal').innerHTML = '';
  // 只清显示：把当前已有事件标记为已见，避免下一帧把它们重放回来
  if(typeof lastFrame === 'object' && lastFrame){
    (lastFrame.jobs || []).forEach(j => {
      seenJobs.add((j.job_id || '') + ':' + (j.status || ''));
    });
    (lastFrame.stage_events || []).forEach(e => {
      seenStages.add((e.job_id || '') + ':' + (e.stage || '') + ':' + (e.message || ''));
    });
  }
});
function renderTiming(jobs){
  const box = document.getElementById('timing-chart');
  if(!box) return;
  const data = jobs.filter(j => j.run_s !== null && j.run_s !== undefined).slice(0, 8);
  if(!data.length) return;
  const max = Math.max(1, ...data.map(j => (j.wait_s || 0) + (j.run_s || 0)));
  box.replaceChildren();
  data.forEach(j => {
    const row = document.createElement('div'); row.style.marginBottom='8px';
    const label = document.createElement('div'); label.style.fontSize='12px';
    const kernel = (j.timings || {}).kernel_sync_us;
    label.textContent = `${j.device} · ${statusLabel(j.status)} · 排队 ${num(j.wait_s)}s / 执行 ${num(j.run_s)}s` + (kernel === undefined ? '' : ` · 内核提交+同步 ${kernel.toFixed(2)}μs`);
    const bars = document.createElement('div');bars.style.cssText='display:flex;height:12px;background:#f0f2f4;border-radius:3px;overflow:hidden';
    [[j.wait_s,'#d29922'],[j.run_s,'#1f6feb']].forEach(([value,color]) => {
      const bar=document.createElement('span');bar.style.background=color;bar.style.width=(100*Math.max(0,value||0)/max)+'%';bars.appendChild(bar);
    });
    row.append(label,bars);box.appendChild(row);
  });
}
function render(d){
  lastFrame = d;
  const s = d.state || {};
  document.getElementById('dot').className = 'dot ' + (s.connected?'on':'off');
  document.getElementById('conn').textContent = s.connected?'已连接':'未连接';
  document.getElementById('src').textContent = s.connected ? '远端评测服务' : '等待连接';
  document.getElementById('msgs').textContent = s.messages || 0;
  document.getElementById('upd').textContent = new Date().toLocaleTimeString('zh-CN',{hour12:false});
  document.getElementById('err').textContent = s.last_error && !s.connected ? ('最后错误：'+s.last_error) : '';
  renderDevices(d.devices || [], currentBackend);
  renderHealth(d.devices || [], currentBackend);
  Object.keys(d.health_details || {}).forEach(dev => {
    healthCache[dev] = d.health_details[dev];
    if(expandedDevices.has(dev)) renderDetail(dev, d.health_details[dev]);
  });
  if(d.initial){
    // 新连接的首帧：服务端已有的历史只标记为已见，不打印
    (d.jobs || []).forEach(j => seenJobs.add((j.job_id || '') + ':' + (j.status || '')));
    (d.stage_events || []).forEach(e => {
      seenStages.add((e.job_id || '') + ':' + (e.stage || '') + ':' + (e.message || ''));
    });
    const first = d.result_output;
    if(first && first.job_id){
      renderTerminal({result_output:first});
    }
  }else{
    renderTerminal(d);
  }
  const jobs = d.jobs || [];
  renderTiming(jobs);
  const countEl = document.getElementById('history-count');
  if(countEl) countEl.textContent = jobs.length ? '（' + jobs.length + ' 条）' : '';
  const activeJob = d.active_job || null;
  if(activeJob && myJob !== activeJob){
    // 刷新页面后前端没有内存状态，靠后端告知恢复"进行中"
    myJob = activeJob;
    setBusy(true, '任务 ' + activeJob.slice(0,8) + ' 进行中…');
  } else if(!activeJob && myJob){
    const mine = jobs.find(x => x.job_id === myJob);
    if(mine && mine.status && mine.status !== 'QUEUED' && mine.status !== 'RUNNING'){
      myJob = null;
      setBusy(false, '上次任务完成：' + mine.status);
    } else if(!mine){
      myJob = null;
      setBusy(false, '');
    }
  }
  if(activeJob){
    const active = jobs.find(j => j.job_id === activeJob);
    const phase = active && active.status === 'QUEUED' ? '排队中' : '执行中';
    setBusy(true, '任务 ' + activeJob.slice(0,8) + ' · ' + phase + '…');
  }
  const b = document.getElementById('rows');
  if(!jobs.length){ b.innerHTML = '<tr><td colspan="8" class="muted">暂无数据</td></tr>'; return; }
  b.innerHTML = jobs.map(j => `<tr>
    <td>${j.seq===null?'-':j.seq}</td><td>${j.backend||'-'}</td><td>${j.device||'-'}</td>
    <td><span class="st ${j.status||''}" title="${j.status||''}">${statusLabel(j.status)}</span></td>
    <td>${num(j.wait_s)}</td><td>${num(j.run_s)}</td>
    <td>${fmt(j.finished_at)}</td><td class="muted">${(j.message||'').slice(0,60)}</td></tr>`).join('');
}
let myJob = null;
function setBusy(busy, text){
  const go = document.getElementById('go');
  go.disabled = busy;
  go.style.opacity = busy ? 0.55 : 1;
  go.style.cursor = busy ? 'not-allowed' : 'pointer';
  if (text !== undefined) document.getElementById('tip').textContent = text;
}
let currentBackend = null;
let lastFrame = null;
async function loadChallenges(){
  const sel = document.getElementById('challenge');
  try{
    const r = await fetch('api/challenges',{cache:'no-store'});
    const d = await r.json();
    if(!r.ok){ sel.innerHTML = '<option>无法读取关卡配置</option>'; return; }
    window.__challenges = d.challenges;
    sel.innerHTML = d.challenges.map(c =>
      `<option value="${c.id}">${c.id} · ${c.title}（${c.backend}）</option>`).join('');
    syncBackend();
  }catch(e){ sel.innerHTML = '<option>无法读取关卡配置</option>'; }
}
function syncBackend(){
  const sel = document.getElementById('challenge');
  const chosen = (window.__challenges || []).find(c => c.id === sel.value);
  currentBackend = chosen ? chosen.backend : null;
  if(lastFrame){
    renderDevices(lastFrame.devices || [], currentBackend);
    renderHealth(lastFrame.devices || [], currentBackend);
  }
}
document.getElementById('challenge').addEventListener('change', syncBackend);
document.getElementById('go').addEventListener('click', async () => {
  const tip = document.getElementById('tip');
  const value = document.getElementById('challenge').value;
  if(!value){ tip.textContent = '没有可用关卡'; return; }
  tip.textContent = '提交中…';
  try{
    const r = await fetch('api/submit',{method:'POST',headers:{'Content-Type':'application/json'},
      body: JSON.stringify({challenge: value})});
    const d = await r.json();
    if (r.ok){
      myJob = d.job_id;
      setBusy(true, '已提交 ' + d.job_id.slice(0,8) + ' → ' + d.device + '，等待结果…');
    }else{
      setBusy(false, '提交失败：' + (d.message || d.error || r.status));
    }
  }catch(e){ setBusy(false, '提交失败：' + e); }
});
async function loadRepo(){
  const el = document.getElementById('repo-info');
  try{
    const r = await fetch('api/repo', {cache:'no-store'});
    const d = await r.json();
    if(!d.repo){ el.textContent = '仓库：未配置'; return; }
    const short = d.repo.replace(/^https?:\/\//, '').replace(/\.git$/, '');
    const tag = d.source === 'env' ? '（环境变量）' : (d.source === 'workspace' ? '' : '（未配置）');
    el.innerHTML = '仓库：<b>' + short + '</b> @ <b>' + d.branch + '</b>' + tag;
    el.title = d.repo;
  }catch(e){ el.textContent = '仓库：读取失败'; }
}

loadChallenges();
loadRepo();
document.getElementById('hc-list').addEventListener('click', async (ev) => {
  const check = ev.target.closest('[data-check]');
  if(check){
    ev.preventDefault();
    const device = check.getAttribute('data-check');
    if(expandedDevices.has(device)){
      expandedDevices.delete(device);
      const box = document.getElementById('detail-' + device);
      if(box) box.style.display = 'none';
      check.textContent = '详情';
      return;
    }
    expandedDevices.add(device);
    check.textContent = '收起';
    const box = document.getElementById('detail-' + device);
    if(box) box.style.display = 'block';
    if(healthCache[device]){
      renderDetail(device, healthCache[device]);
      return;
    }
    try{
      const r = await fetch('api/device-check', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({device})});
      if(!r.ok){ check.textContent = '失败'; expandedDevices.delete(device); }
    }catch(e){ check.textContent = '失败'; expandedDevices.delete(device); }
    return;
  }
});

function renderDetail(device, detail){
  if(detail) healthCache[device] = detail;
  const box = document.getElementById('detail-' + device);
  if(!box || !detail) return;
  const rows = (detail.checks || []).map(c =>
    `<div><span style="color:${c.ok ? '#11663d' : '#b41f28'}">${c.ok ? '✓' : '✗'}</span>
     ${c.name}：${String(c.detail).slice(0,60)}</div>`).join('');
  const advice = (detail.advice || []).map(a =>
    `<div style="color:#8a4b16;margin-top:4px">建议：${a}</div>`).join('');
  box.innerHTML = `<div class="muted">${detail.summary || ''}</div>${rows}${advice}`;
}

const es = new EventSource('api/stream');
es.onmessage = e => {
  try{ render(JSON.parse(e.data)); }
  catch(err){ document.getElementById('err').textContent = '渲染错误：' + err; }
};
es.onopen = () => { document.getElementById('conn').textContent = '已连接（等待数据）'; };
es.onerror = () => {
  document.getElementById('conn').textContent = '推送中断，重连中…';
  document.getElementById('dot').className = 'dot off';
};
