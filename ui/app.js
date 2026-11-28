'use strict';
/* Moor — 一个 AI 账号，一个出口。
   界面只有三个地方：账号、出口、设置。别再加第四个。 */

/* ── 字典 ─────────────────────────────────────────── */
const SERVICES = {
  anthropic:      { label: 'Claude',     glyph: 'A', hue: '#D97757' },
  openai:         { label: 'ChatGPT',    glyph: 'G', hue: '#10A37F' },
  'google-gemini':{ label: 'Gemini',     glyph: '◆', hue: '#4285F4' },
  xai:            { label: 'Grok',       glyph: 'X', hue: '#1D1D1F' },
  perplexity:     { label: 'Perplexity', glyph: 'P', hue: '#20808D' },
  cursor:         { label: 'Cursor',     glyph: 'C', hue: '#1D1D1F' },
  custom:         { label: '自定义',      glyph: '·', hue: '#6E6E73' },
};

/* 探测六态。文案即结论，别让用户去猜色块什么意思。 */
const PROBE = {
  ok:             ['可用', 'ok'],
  challenge:      ['需过人机验证', 'warn'],
  region_blocked: ['地区封锁', 'bad'],
  rate_limited:   ['被限流', 'warn'],
  tls_blocked:    ['TLS 被阻断', 'bad'],
  unreachable:    ['连不上', 'bad'],
};

/* ── 样例数据（后端未接时用它，界面右下角会标出来） ── */
const MOCK = {
  sticky: true,
  view: 'simple',
  exit: { ip: '203.0.113.7', loc: 'SG', v6: false },
  exitmap: { exists: true, built_at: Math.floor(Date.now() / 1000) - 7300, exits: 12, nodes_ok: 55, failed: 0, v6_nodes: 4, stale: false },
  pools: [
    { ip: '203.0.113.7',        loc: 'SG', count: 3, nodes: ['🇸🇬新加坡2 | 高速专线-hy2', '🇸🇬AWS新加坡05', '🇯🇵日本07'] },
    { ip: '198.51.100.24',      loc: 'US', count: 1, nodes: ['🇺🇸圣何塞04 | 中转'] },
    { ip: '2605:8340:0:4d::2',  loc: 'US', count: 2, nodes: ['🇺🇸美国02-0.1倍', '🇺🇸美国07'] },
    { ip: '203.0.113.88',       loc: 'JP', count: 7, nodes: ['🇯🇵东京01', '🇯🇵大阪02', '🇸🇬新加坡3', '…'] },
  ],
  profiles: [
    { id: 'claude-main', name: 'Claude 主号', service: 'anthropic', locked_ip: '203.0.113.7', loc: 'SG',
      pool: 3, bind_node: '🇸🇬新加坡2 | 高速专线-hy2', drift_30d: 2, probe: { anthropic: 'ok' },
      consist: { score: 74, items: [
        { key: 'tz', level: 'warn', title: '系统时区与出口国差 11 小时', action: 'align_tz' },
        { key: 'base_url', level: 'info', title: '上游是官方域名' },
      ] } },
    { id: 'claude-work', name: 'Claude 工作号', service: 'anthropic', locked_ip: '', loc: '',
      pool: 0, bind_node: '', drift_30d: 0, probe: { anthropic: 'challenge' } },
    { id: 'gpt-plus', name: 'GPT Plus', service: 'openai', locked_ip: '198.51.100.24', loc: 'US',
      pool: 1, bind_node: '🇺🇸圣何塞04 | 中转', drift_30d: 0, probe: { openai: 'ok' } },
    { id: 'gemini', name: 'Gemini', service: 'google-gemini', locked_ip: '2605:8340:0:4d::2', loc: 'US',
      pool: 2, bind_node: '🇺🇸美国02-0.1倍', drift_30d: 5, probe: { 'google-gemini': 'region_blocked' } },
  ],
};

/* ── 状态 ─────────────────────────────────────────── */
let S = null;          // 后端 /api/state 的 state 字段
let route = 'accounts';// accounts | detail | exits | settings
let active = '';       // 详情页当前账号
let view = 'simple';   // simple | pro
let sample = false;    // 是否在用样例数据

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const isV6 = (ip) => !!ip && ip.indexOf(':') >= 0;

function hexa(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
}
function ago(ts) {
  if (!ts) return '—';
  const d = Math.max(0, Math.floor(Date.now() / 1000) - ts);
  if (d < 60) return '刚刚';
  if (d < 3600) return Math.floor(d / 60) + ' 分钟前';
  if (d < 86400) return Math.floor(d / 3600) + ' 小时前';
  return Math.floor(d / 86400) + ' 天前';
}

/* ── 小零件 ───────────────────────────────────────── */
function ipChip(ip) {
  if (!ip) return '<span class="ip unset">未系泊</span>';
  const v6 = isV6(ip);
  return '<span class="ip' + (v6 ? ' v6' : '') + '">' + esc(ip) +
         (v6 ? '<i style="font-style:normal;color:var(--warn);font-size:10.5px"> v6</i>' : '') + '</span>';
}
function probeOf(p) {
  const map = p.probe || {};
  const st = map[p.service] || Object.values(map)[0] || '';
  const hit = PROBE[st];
  return { key: st, text: hit ? hit[0] : '', cls: hit ? hit[1] : '' };
}
function group(title, rows) {
  return '<div class="group">' + (title ? '<div class="gh">' + esc(title) + '</div>' : '') + rows + '</div>';
}
function row(k, v, sub) {
  return '<div class="grow"><span class="k">' + esc(k) +
         (sub ? '<small>' + esc(sub) + '</small>' : '') + '</span><span class="v">' + v + '</span></div>';
}
function seg() {
  return '<div class="seg" role="tablist">' +
    [['simple', '简单'], ['pro', '专业']].map(([v, t]) =>
      '<button role="tab" data-act="view" data-v="' + v + '" aria-selected="' + (view === v) + '">' + t + '</button>'
    ).join('') + '</div>';
}
function toast(msg) {
  let el = $('.toast');
  if (!el) { el = document.createElement('div'); el.className = 'toast'; document.body.appendChild(el); }
  el.textContent = msg;
  requestAnimationFrame(() => el.classList.add('on'));
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove('on'), 2200);
}

/* ── 左栏 ─────────────────────────────────────────── */
const NAV = [
  { k: 'accounts', t: '账号', ico: '<circle cx="8" cy="5.4" r="2.5"/><path d="M2.9 13.7c0-2.7 2.3-4.3 5.1-4.3s5.1 1.6 5.1 4.3"/>' },
  { k: 'exits', t: '出口', ico: '<path d="M2.6 8h9.6"/><path d="M8.8 4.4 12.4 8l-3.6 3.6"/>' },
  { k: 'settings', t: '设置', ico: '<path d="M2.6 5.6h10.8M2.6 10.4h10.8"/><circle cx="6" cy="5.6" r="1.7" fill="currentColor" stroke="none"/><circle cx="10.6" cy="10.4" r="1.7" fill="currentColor" stroke="none"/>' },
];
function renderNav() {
  const n = S && S.profiles ? S.profiles.length : 0;
  $('#nav').innerHTML = NAV.map((it) =>
    '<button data-nav="' + it.k + '" aria-current="' + (route === it.k || (route === 'detail' && it.k === 'accounts')) + '">' +
    '<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + it.ico + '</svg>' +
    '<span>' + it.t + '</span>' +
    (it.k === 'accounts' && n ? '<span class="count">' + n + '</span>' : '') + '</button>').join('');
}
function renderGuard() {
  const on = !!(S && S.sticky);
  $('#guard').innerHTML =
    '<span class="t"><b>守护</b><span>' + (on ? '换节点只换同一出口' : '已关掉，出口会被换掉') + '</span></span>' +
    '<button class="switch" role="switch" aria-checked="' + on + '" data-act="toggle" data-k="sticky" aria-label="守护"></button>';
}

/* ── 视图：账号 ───────────────────────────────────── */
function card(p) {
  const svc = SERVICES[p.service] || SERVICES.custom;
  const st = probeOf(p);
  const locked = !!p.locked_ip;
  const drift = p.drift_30d > 0;
  const meta = locked
    ? (p.pool > 1 ? '可换 ' + p.pool + ' 个节点' : '没有同出口备选')
    : '换节点就等于换 IP';
  return '<button class="card" data-act="open" data-id="' + esc(p.id) + '">' +
    '<div class="row1">' +
      '<span class="badge" style="background:' + hexa(svc.hue, .12) + ';color:' + svc.hue + '">' + esc(svc.glyph) + '</span>' +
      '<span class="nm">' + esc(p.name || p.id) + '</span>' +
      (st.text ? '<span class="st"><i class="dot ' + st.cls + '"></i>' + esc(st.text) + '</span>' : '') +
    '</div>' +
    '<div class="cableRow">' +
      '<span class="cable' + (locked ? '' : ' broken') + (locked && drift ? ' drift warn' : '') + '"></span>' +
      ipChip(p.locked_ip) +
    '</div>' +
    '<div class="meta"><span>' + esc(meta) + '</span><span class="sep">·</span>' +
      '<span class="' + (drift ? 'hot' : '') + '">' + (drift ? '漂移 ' + p.drift_30d + ' 次 / 30 天' : '没有漂移') + '</span></div>' +
  '</button>';
}
function proTable(ps) {
  return '<div class="tcard"><table class="table"><thead><tr>' +
    '<th>账号</th><th>服务</th><th>出口</th><th>池</th><th>绑定节点</th><th>漂移</th></tr></thead><tbody>' +
    ps.map((p) => {
      const svc = SERVICES[p.service] || SERVICES.custom;
      const st = probeOf(p);
      return '<tr data-act="open" data-id="' + esc(p.id) + '">' +
        '<td>' + esc(p.name || p.id) + (st.text ? ' <span class="dim">· ' + esc(st.text) + '</span>' : '') + '</td>' +
        '<td class="dim">' + esc(svc.label) + '</td>' +
        '<td class="mono">' + (p.locked_ip ? esc(p.locked_ip) : '<span class="dim">未系泊</span>') + '</td>' +
        '<td class="mono dim">' + (p.locked_ip ? (p.pool || 0) : '—') + '</td>' +
        '<td class="dim">' + (p.bind_node ? esc(p.bind_node) : '—') + '</td>' +
        '<td class="mono ' + (p.drift_30d ? '' : 'dim') + '">' + (p.drift_30d || 0) + '</td></tr>';
    }).join('') + '</tbody></table></div>';
}
function emptyState() {
  return '<div class="page"><div class="head"><div><h1>账号</h1>' +
    '<p class="say">还没有账号。一个账号系一个出口，从这里开始。</p></div></div>' +
    '<div class="empty"><h2>三步就能用</h2>' +
    '<p>Moor 不内置机场，也不碰你的登录态。它只做一件事：让同一个账号每次出网都走同一个 IP。</p>' +
    '<div class="steps">' +
      '<div class="step"><div class="n">01</div><b>导入订阅</b><span>粘一条机场订阅链接，Clash / 分享链接 / base64 都认。</span></div>' +
      '<div class="step"><div class="n">02</div><b>测绘出口</b><span>逐个节点探一次出口 IP，把共用同一台落地机的节点归成一池。</span></div>' +
      '<div class="step"><div class="n">03</div><b>系泊账号</b><span>给账号锁定一个出口，之后换节点只在池内换，IP 不变。</span></div>' +
    '</div>' +
    '<div class="acts" style="justify-content:center"><button class="btn" data-act="build">开始测绘出口</button></div>' +
    '</div></div>';
}
function viewAccounts() {
  const ps = (S && S.profiles) || [];
  if (!ps.length) return emptyState();
  const locked = ps.filter((p) => p.locked_ip).length;
  return '<div class="page">' +
    '<div class="head"><div><h1>账号</h1><p class="say">' + ps.length + ' 个账号 · ' + locked + ' 个已系泊</p></div>' +
    '<div class="aside">' + seg() + '</div></div>' +
    (view === 'pro' ? proTable(ps) : '<div class="cards">' + ps.map(card).join('') + '</div>') +
    '<div class="acts"><button class="btn" data-act="new">新建账号</button>' +
    '<button class="btn ghost" data-act="build">重建出口画像</button></div>' +
  '</div>';
}

/* ── 视图：账号详情 ───────────────────────────────── */
function viewDetail(id) {
  const p = ((S && S.profiles) || []).find((x) => x.id === id);
  if (!p) { route = 'accounts'; return viewAccounts(); }
  const svc = SERVICES[p.service] || SERVICES.custom;
  const st = probeOf(p);
  const c = p.consist;
  const consistRows = c && c.items && c.items.length
    ? c.items.map((it) => row(
        it.title,
        '<span><i class="dot ' + (it.level === 'block' ? 'bad' : it.level === 'warn' ? 'warn' : 'ok') + '"></i>' +
        (it.level === 'block' ? '必改' : it.level === 'warn' ? '建议' : '没问题') + '</span>'
      )).join('')
    : row('环境检查', '<button class="btn ghost" data-act="consist">检查一遍</button>');

  return '<div class="page detail">' +
    '<button class="back" data-act="back">' +
      '<svg viewBox="0 0 7 12" fill="none" aria-hidden="true"><path d="M6 1 1.6 6 6 11" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>账号</button>' +
    '<div class="head"><div><h1>' + esc(p.name || p.id) + '</h1>' +
      '<p class="say">' + esc(svc.label) + (st.text ? ' · ' + esc(st.text) : '') + '</p></div>' +
      (st.text ? '<div class="aside"><span class="st"><i class="dot ' + st.cls + '"></i>' + esc(st.text) + '</span></div>' : '') +
    '</div>' +
    '<div class="stat">' +
      '<div><b>' + (p.locked_ip ? esc(p.locked_ip) : '—') + '</b><span>系泊出口</span></div>' +
      '<div><b>' + (p.locked_ip ? (p.pool || 0) : 0) + '</b><span>同出口节点</span></div>' +
      '<div><b>' + (p.drift_30d || 0) + '</b><span>30 天漂移</span></div>' +
    '</div>' +
    (p.locked_ip && p.pool <= 1
      ? '<div class="hintbar"><i class="dot warn"></i><span>这个出口只有它自己一个节点。换节点就等于换 IP，漂移提醒会一直亮着。</span></div>'
      : '') +
    group('出口', [
      row('锁定地址', ipChip(p.locked_ip), '服务端认的是 IP，不是节点名'),
      row('地区', p.locked_ip ? esc(p.loc || '—') : '—'),
      row('绑定节点', p.bind_node ? esc(p.bind_node) : '<span class="dim">未指定</span>'),
    ].join('')) +
    group('可用性', row(svc.label, st.text
      ? '<span><i class="dot ' + st.cls + '"></i>' + esc(st.text) + '</span>'
      : '<span class="dim">还没探测</span>', '探针不带任何凭据')) +
    group('环境', consistRows) +
    '<div class="acts">' +
      (p.locked_ip
        ? '<button class="btn ghost" data-act="unlock" data-id="' + esc(p.id) + '">解锁</button>'
        : '<button class="btn" data-act="lock" data-id="' + esc(p.id) + '">锁定当前出口</button>') +
      '<button class="btn ghost" data-act="build">重建出口画像</button>' +
      '<button class="btn danger" data-act="del" data-id="' + esc(p.id) + '" style="margin-left:auto">删除</button>' +
    '</div>' +
  '</div>';
}

/* ── 视图：出口 ───────────────────────────────────── */
function viewExits() {
  const m = (S && S.exitmap) || {};
  const pools = (S && S.pools) || [];
  const rows = pools.length
    ? pools.map((g) => '<tr>' +
        '<td class="mono">' + esc(g.ip) + (isV6(g.ip) ? ' <span style="color:var(--warn);font-size:10.5px">v6</span>' : '') + '</td>' +
        '<td class="dim">' + esc(g.loc || '—') + '</td>' +
        '<td class="mono ' + (g.count > 1 ? '' : 'dim') + '">' + g.count + '</td>' +
        '<td class="dim">' + esc((g.nodes || []).slice(0, 2).join('、')) + ((g.nodes || []).length > 2 ? ' 等' : '') + '</td></tr>').join('')
    : '<tr><td colspan="4" class="dim" style="padding:26px 10px">还没有画像。点右上角「重建画像」，它会逐个节点测一次出口。</td></tr>';

  return '<div class="page">' +
    '<div class="head"><div><h1>出口</h1>' +
      '<p class="say">' + (m.exits || 0) + ' 个不同出口 · ' + (m.nodes_ok || 0) + ' 个节点已测</p></div>' +
      '<div class="aside"><button class="btn" data-act="build">重建画像</button></div></div>' +
    (m.stale ? '<div class="hintbar"><i class="dot warn"></i><span>画像建于 ' + ago(m.built_at) + '。订阅换过之后池子会失真，建议重测一遍。</span></div>' : '') +
    '<div class="stat">' +
      '<div><b>' + (m.exits || 0) + '</b><span>不同出口</span></div>' +
      '<div><b>' + (m.nodes_ok || 0) + '</b><span>节点已测</span></div>' +
      '<div><b>' + (m.v6_nodes || 0) + '</b><span>IPv6 出口</span></div>' +
      '<div><b>' + ago(m.built_at) + '</b><span>测绘时间</span></div>' +
    '</div>' +
    '<div class="tcard"><table class="table"><thead><tr>' +
      '<th>出口</th><th>地区</th><th>节点</th><th>共用</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
    '<div class="foot"><span>测绘时 Moor 会独占内核，期间不要切节点。</span>' +
      '<span>IPv6 出口不进 AI 池，地址族变化等同于换国家。</span></div>' +
  '</div>';
}

/* ── 视图：设置 ───────────────────────────────────── */
function viewSettings() {
  const m = (S && S.exitmap) || {};
  return '<div class="page">' +
    '<div class="head"><div><h1>设置</h1><p class="say">只有一个原则：能不碰就不碰。</p></div></div>' +
    group('守护', [
      '<div class="grow"><span class="k">出口锁定<small>换节点时只允许换同一出口的节点</small></span>' +
        '<button class="switch" role="switch" aria-checked="' + !!S.sticky + '" data-act="toggle" data-k="sticky" aria-label="出口锁定"></button></div>',
      row('巡检间隔', '10 分钟', '发现漂移的检查周期'),
      row('出口信誉门槛', '60 分', '低于这个分的出口不进 AI 池'),
      '<div class="grow"><span class="k">漂移提醒<small>出口 IP 变了，立刻告诉你</small></span>' +
        '<button class="switch" role="switch" aria-checked="true" data-act="toggle" data-k="alert" aria-label="漂移提醒"></button></div>',
    ].join('')) +
    group('订阅', [
      row('已导入', '2 条'),
      row('出口画像', m.exists ? '建于 ' + ago(m.built_at) : '<span class="dim">还没建</span>'),
    ].join('')) +
    group('关于', [
      row('版本', '0.1.0'),
      row('数据', '全部在本机 <span class="v dim">data/</span>'),
      row('遥测', '零'),
    ].join('')) +
    '<div class="foot"><a href="https://github.com/ayuanjc/moor">源码</a><a href="PRIVACY.md">隐私</a><span>MIT</span></div>' +
  '</div>';
}

/* ── 渲染 ─────────────────────────────────────────── */
function viewLoading() {
  return '<div class="page"><div class="head"><div><h1>&nbsp;</h1></div></div></div>';
}
function renderMain() {
  const el = $('#main');
  let h;
  if (!S) h = viewLoading();
  else if (route === 'detail') h = viewDetail(active);
  else if (route === 'exits') h = viewExits();
  else if (route === 'settings') h = viewSettings();
  else h = viewAccounts();
  el.innerHTML = h;
  el.scrollTop = 0;
  if (sample) {
    if (!document.getElementById('sampleTag')) {
      const t = document.createElement('div');
      t.id = 'sampleTag'; t.className = 'toast on';
      t.style.cssText = 'bottom:30px;left:auto;right:26px;transform:none;opacity:.72;font-size:11.5px;padding:7px 12px';
      t.textContent = '样例数据';
      document.body.appendChild(t);
      setTimeout(() => { t.style.opacity = '0'; }, 2600);
    }
  }
}
function render() { renderNav(); renderGuard(); renderMain(); }

/* ── 动作 ─────────────────────────────────────────── */
function go(r) { route = r; if (r !== 'detail') active = ''; render(); }
function findProfile(id) { return ((S && S.profiles) || []).find((p) => p.id === id); }

function doLock(id) {
  const p = findProfile(id); if (!p) return;
  const ip = (S.exit && S.exit.ip) || '';
  const pool = ((S.pools || []).find((g) => g.ip === ip) || {}).count || 0;
  p.locked_ip = ip; p.loc = (S.exit && S.exit.loc) || ''; p.pool = pool;
  p.bind_node = p.bind_node || ((S.pools || []).find((g) => g.ip === ip) || {}).nodes?.[0] || '';
  toast(ip ? '已系泊到 ' + ip : '当前没有可用出口');
  render();
}
function doUnlock(id) {
  const p = findProfile(id); if (!p) return;
  p.locked_ip = ''; p.loc = ''; p.pool = 0; p.bind_node = '';
  toast('已解锁，之后换节点会换 IP');
  render();
}
function doBuild() {
  toast('正在测绘出口…（每个节点探一次，约 2 分钟）');
  if (S.exitmap) { S.exitmap.built_at = Math.floor(Date.now() / 1000); S.exitmap.stale = false; }
}
function doNew() {
  const n = ((S && S.profiles) || []).length + 1;
  S.profiles.push({
    id: 'account-' + n, name: '新账号 ' + n, service: 'anthropic',
    locked_ip: '', loc: '', pool: 0, bind_node: '', drift_30d: 0, probe: {},
  });
  toast('已新建，去详情里锁定出口');
  render();
}
function doDel(id) {
  S.profiles = S.profiles.filter((p) => p.id !== id);
  toast('已删除');
  go('accounts');
}
function doConsist(id) {
  const p = findProfile(id); if (!p) return;
  p.consist = { score: 88, items: [
    { key: 'tz', level: 'warn', title: '系统时区与出口国差 11 小时', action: 'align_tz' },
    { key: 'fonts', level: 'info', title: '装了中文无衬线字体' },
    { key: 'base_url', level: 'info', title: '上游是官方域名' },
  ] };
  toast('检查完成');
  render();
}

/* ── 事件 ─────────────────────────────────────────── */
document.addEventListener('click', (e) => {
  const nav = e.target.closest('[data-nav]');
  if (nav) { go(nav.getAttribute('data-nav')); return; }

  const el = e.target.closest('[data-act]');
  if (!el) return;
  const act = el.getAttribute('data-act');
  const id = el.getAttribute('data-id') || '';

  if (act === 'open')   { active = id; route = 'detail'; render(); }
  else if (act === 'back')    go('accounts');
  else if (act === 'view')    { view = el.getAttribute('data-v'); if (S) S.view = view; renderMain(); }
  else if (act === 'lock')    doLock(id);
  else if (act === 'unlock')  doUnlock(id);
  else if (act === 'build')   doBuild();
  else if (act === 'new')     doNew();
  else if (act === 'del')     doDel(id);
  else if (act === 'consist') doConsist(id || active);
  else if (act === 'toggle') {
    const k = el.getAttribute('data-k');
    if (k === 'sticky') { S.sticky = !S.sticky; renderGuard(); }
    else { el.setAttribute('aria-checked', el.getAttribute('aria-checked') === 'true' ? 'false' : 'true'); }
  }
});

/* ── 启动 ─────────────────────────────────────────── */
async function boot() {
  try {
    const r = await fetch('/api/state', { cache: 'no-store' });
    if (!r.ok) throw new Error('http ' + r.status);
    const j = await r.json();
    S = j.state || j;
    if (S && S.view) view = S.view;
  } catch (err) {
    S = JSON.parse(JSON.stringify(MOCK));
    view = S.view;
    sample = true;
  }
  render();
}
boot();
