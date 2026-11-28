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
const SERVICE_KEYS = ['anthropic', 'openai', 'google-gemini', 'xai', 'perplexity', 'cursor'];

/* 探测六态。文案即结论，别让用户去猜色块什么意思。 */
const PROBE = {
  ok:             ['可用', 'ok'],
  challenge:      ['需过人机验证', 'warn'],
  region_blocked: ['地区封锁', 'bad'],
  rate_limited:   ['被限流', 'warn'],
  tls_blocked:    ['TLS 被阻断', 'bad'],
  unreachable:    ['连不上', 'bad'],
};

/* 后端没起来时用它，界面右下角会标「样例数据」。 */
const MOCK = {
  sticky: true, view: 'simple', version: '0.2.0',
  kernel: { running: false, port: 17891, ui_port: 7900 },
  sub: { url: '', ua: 'clash.meta', nodes: 0 },
  exit: { ip: '203.0.113.7', loc: 'SG', v6: false },
  exitmap: { exists: true, built_at: Math.floor(Date.now() / 1000) - 7300, exits: 12, nodes_ok: 55, failed: 0, v6_nodes: 4, stale: false },
  pools: [
    { ip: '203.0.113.7', loc: 'SG', count: 3, nodes: ['新加坡2 | 高速专线', 'AWS新加坡05', '日本07'] },
    { ip: '203.0.113.88', loc: 'JP', count: 7, nodes: ['东京01', '大阪02'] },
  ],
  profiles: [
    { id: 'claude-main', name: 'Claude 主号', service: 'anthropic', locked_ip: '203.0.113.7', loc: 'SG',
      pool: 3, bind_node: '新加坡2 | 高速专线', drift_30d: 2, port: 17891,
      probe: { anthropic: { state: 'ok' } },
      consist: { score: 74, items: [
        { key: 'tz', level: 'warn', title: '系统时区与出口国差 11 小时', action: 'align_tz' },
        { key: 'base_url', level: 'info', title: '上游是官方域名' },
      ] } },
  ],
  settings: { probe_interval: 600, purity_floor: 60, drift_alert: true, port_base: 17891 },
};

/* ── 状态 ─────────────────────────────────────────── */
let S = null;            // /api/state 的 state
let route = 'accounts';  // accounts | detail | exits | settings
let active = '';         // 详情页当前账号
let view = 'simple';     // simple | pro
let sample = false;
let busy = false;        // 有动作在飞
let sheet = null;        // { kind, id, name, service, text }
let timer = null;

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* 节点名里的国旗字符一律不显示：它是机场的营销装饰，不是信息。 */
function clean(s) {
  return String(s == null ? '' : s)
    .replace(/[\u{1F1E6}-\u{1F1FF}]/gu, '')
    .replace(/[\uFE0F\u200D]/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
}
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
  const map = (p && p.probe) || {};
  let raw = map[p.service];
  if (raw === undefined) { const vs = Object.values(map); raw = vs.length ? vs[0] : ''; }
  const st = typeof raw === 'string' ? raw : ((raw && raw.state) || '');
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
  el._t = setTimeout(() => el.classList.remove('on'), 2400);
}

/* ── 后端 ─────────────────────────────────────────── */
async function post(path, body) {
  const r = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  let j = null;
  try { j = await r.json(); } catch (e) { j = null; }
  if (!r.ok || !j || j.ok === false) {
    throw new Error((j && (j.error || j.warning)) || ('HTTP ' + r.status));
  }
  if (j.state) { S = j.state; if (S.view) view = S.view; }
  return j;
}
function act(fn, okText) {
  if (busy) return;
  busy = true;
  fn().then(() => { busy = false; if (okText) toast(okText); render(); })
      .catch((e) => { busy = false; toast(e.message || '没成功'); render(); });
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
    '<th>账号</th><th>服务</th><th>出口</th><th>池</th><th>端口</th><th>绑定节点</th><th>漂移</th></tr></thead><tbody>' +
    ps.map((p) => {
      const svc = SERVICES[p.service] || SERVICES.custom;
      const st = probeOf(p);
      return '<tr data-act="open" data-id="' + esc(p.id) + '">' +
        '<td>' + esc(p.name || p.id) + (st.text ? ' <span class="dim">· ' + esc(st.text) + '</span>' : '') + '</td>' +
        '<td class="dim">' + esc(svc.label) + '</td>' +
        '<td class="mono">' + (p.locked_ip ? esc(p.locked_ip) : '<span class="dim">未系泊</span>') + '</td>' +
        '<td class="mono dim">' + (p.locked_ip ? (p.pool || 0) : '—') + '</td>' +
        '<td class="mono dim">' + (p.locked_ip ? esc(p.port) : '—') + '</td>' +
        '<td class="dim">' + (p.bind_node ? esc(clean(p.bind_node)) : '—') + '</td>' +
        '<td class="mono ' + (p.drift_30d ? '' : 'dim') + '">' + (p.drift_30d || 0) + '</td></tr>';
    }).join('') + '</tbody></table></div>';
}
function emptyState() {
  const nodes = (S && S.sub && S.sub.nodes) || 0;
  const built = !!(S && S.exitmap && S.exitmap.exists);
  if (!nodes) {
    return '<div class="page"><div class="head"><div><h1>账号</h1>' +
      '<p class="say">还没有节点。先导入一条机场订阅。</p></div></div>' +
      '<div class="empty"><h2>从这里开始</h2>' +
      '<p>Moor 不内置机场，也不碰你的登录态。它只做一件事：让同一个账号每次出网都走同一个 IP。</p>' +
      '<div class="steps">' +
        '<div class="step"><div class="n">01</div><b>导入订阅</b><span>粘一条订阅链接，Clash / base64 / 分享链接都认。</span></div>' +
        '<div class="step"><div class="n">02</div><b>测绘出口</b><span>逐个节点探一次出口 IP，把共用一台落地机的节点归成一池。</span></div>' +
        '<div class="step"><div class="n">03</div><b>系泊账号</b><span>给账号锁定一个出口，之后换节点只在池内换，IP 不变。</span></div>' +
      '</div>' +
      '<div class="acts" style="justify-content:center">' +
        '<button class="btn" data-act="import">导入订阅</button></div>' +
      '</div></div>';
  }
  if (!built) {
    return '<div class="page"><div class="head"><div><h1>账号</h1>' +
      '<p class="say">已有 ' + nodes + ' 个节点。先测一遍每个节点从哪儿出去。</p></div></div>' +
      '<div class="empty"><h2>还没测绘出口</h2>' +
      '<p>测绘会逐个节点发一次请求，问服务器「我看到的 IP 是多少」。同一台落地机上的节点会归成一池 —— 池内换节点，IP 不变。</p>' +
      '<div class="acts" style="justify-content:center">' +
        '<button class="btn" data-act="build">开始测绘</button>' +
        '<button class="btn ghost" data-act="import">换一条订阅</button></div>' +
      '</div></div>';
  }
  return '<div class="page"><div class="head"><div><h1>账号</h1>' +
    '<p class="say">出口画像就绪，' + ((S.exitmap && S.exitmap.exits) || 0) + ' 个出口。现在可以系泊了。</p></div></div>' +
    '<div class="empty"><h2>还没有账号</h2>' +
    '<p>一个账号一条缆绳。系泊之后，只有同一出口里的节点能换。</p>' +
    '<div class="acts" style="justify-content:center">' +
      '<button class="btn" data-act="new">新建账号</button></div></div></div>';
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
        (it.level === 'block' ? '必改' : it.level === 'warn' ? '建议' : '没问题') + '</span>' +
        (it.action ? ' <button class="btn ghost" style="height:26px;font-size:12px" data-act="fix" data-id="' + esc(p.id) + '" data-a="' + esc(it.action) + '">处理</button>' : '')
      )).join('')
    : row('环境检查', '<button class="btn ghost" data-act="consist" data-id="' + esc(p.id) + '">检查一遍</button>');

  return '<div class="page detail">' +
    '<button class="back" data-act="back">' +
      '<svg viewBox="0 0 7 12" fill="none" aria-hidden="true"><path d="M6 1 1.6 6 6 11" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>账号</button>' +
    '<div class="head"><div><h1>' + esc(p.name || p.id) + '</h1>' +
      '<p class="say">' + esc(svc.label) + (st.text ? ' · ' + esc(st.text) : '') + '</p></div>' +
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
      row('绑定节点', p.bind_node ? esc(clean(p.bind_node)) : '<span class="dim">未指定</span>'),
    ].join('')) +
    group('入口', [
      row('本地端口', '<span class="portRow">' + esc(p.port || '—') +
        (p.locked_ip ? ' <button class="copyPill" data-act="copy" data-t="' + esc(p.port) + '">复制</button>' : '') + '</span>',
        '把工具的 HTTPS_PROXY 指向它，流量就走这个出口'),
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
        '<td class="dim">' + esc(clean((g.nodes || []).slice(0, 2).join('、'))) + ((g.nodes || []).length > 2 ? ' 等' : '') + '</td></tr>').join('')
    : '<tr><td colspan="4" class="dim" style="padding:26px 10px">' +
      ((S && S.sub && S.sub.nodes) ? '还没有画像。点右上角「重建画像」，它会逐个节点测一次出口。' : '还没有节点。先去设置里导入一条订阅。') +
      '</td></tr>';

  return '<div class="page">' +
    '<div class="head"><div><h1>出口</h1>' +
      '<p class="say">' + (m.exits || 0) + ' 个不同出口 · ' + (m.nodes_ok || 0) + ' 个节点已测</p></div>' +
      '<div class="aside"><button class="btn"' + ((S && S.sub && S.sub.nodes) ? '' : ' disabled style="opacity:.4"') +
        ' data-act="build">重建画像</button></div></div>' +
    (m.stale && m.exists ? '<div class="hintbar"><i class="dot warn"></i><span>画像建于 ' + ago(m.built_at) + '。订阅换过之后池子会失真，建议重测一遍。</span></div>' : '') +
    '<div class="stat">' +
      '<div><b>' + (m.exits || 0) + '</b><span>不同出口</span></div>' +
      '<div><b>' + (m.nodes_ok || 0) + '</b><span>节点已测</span></div>' +
      '<div><b>' + (m.v6_nodes || 0) + '</b><span>IPv6 出口</span></div>' +
      '<div><b>' + ago(m.built_at) + '</b><span>测绘时间</span></div>' +
    '</div>' +
    '<div class="tcard"><table class="table"><thead><tr>' +
      '<th>出口</th><th>地区</th><th>节点</th><th>共用</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
    '<div class="foot"><span>测绘时 Moor 独占内核，期间不要切节点。</span>' +
      '<span>IPv6 出口不进 AI 池，地址族变化等同于换国家。</span></div>' +
  '</div>';
}

/* ── 视图：设置 ───────────────────────────────────── */
function viewSettings() {
  const m = (S && S.exitmap) || {};
  const st = (S && S.settings) || {};
  const k = (S && S.kernel) || {};
  const sub = (S && S.sub) || {};
  const mins = Math.round((st.probe_interval || 600) / 60);
  return '<div class="page">' +
    '<div class="head"><div><h1>设置</h1><p class="say">只有一个原则：能不碰就不碰。</p></div></div>' +
    group('订阅', [
      row('节点', (sub.nodes || 0) + ' 个', sub.ua ? '识别方式 ' + esc(sub.ua) : ''),
      row('导入', '<button class="btn ghost" data-act="import">导入 / 更换</button>', 'Clash YAML、base64、分享链接都认'),
      row('出口画像', m.exists ? '建于 ' + ago(m.built_at) : '<span class="dim">还没建</span>'),
    ].join('')) +
    group('内核', [
      '<div class="grow"><span class="k">mihomo<small>' +
        (k.running ? '运行中 · 混合代理 ' + esc(k.port) : '未启动') + '</small></span>' +
        '<button class="switch" role="switch" aria-checked="' + !!k.running + '" data-act="toggle" data-k="kernel" aria-label="内核"></button></div>',
    ].join('')) +
    group('守护', [
      '<div class="grow"><span class="k">出口锁定<small>换节点时只允许换同一出口的节点</small></span>' +
        '<button class="switch" role="switch" aria-checked="' + !!S.sticky + '" data-act="toggle" data-k="sticky" aria-label="出口锁定"></button></div>',
      row('巡检间隔', mins + ' 分钟', '发现漂移的检查周期'),
      row('出口信誉门槛', (st.purity_floor || 60) + ' 分', '低于这个分的出口不进 AI 池'),
      row('漂移提醒', st.drift_alert ? '开' : '关', '出口 IP 变了，立刻告诉你'),
    ].join('')) +
    group('关于', [
      row('版本', esc((S && S.version) || '0.2.0')),
      row('数据', '全部在本机 <span class="v dim">data/</span>'),
      row('遥测', '零'),
    ].join('')) +
    '<div class="foot"><a href="https://github.com/ayuanjc/moor">源码</a><a href="PRIVACY.md">隐私</a><span>MIT</span></div>' +
  '</div>';
}

/* ── 弹层 ─────────────────────────────────────────── */
function sheetHtml() {
  if (!sheet) return '';
  if (sheet.kind === 'new') {
    return '<h3>新建账号</h3><p>一个账号系一条缆绳。先选它用哪个 AI 服务。</p>' +
      '<input class="field" id="newName" placeholder="名字，比如 Claude 主号" value="' + esc(sheet.name || '') + '">' +
      '<div class="pick">' + SERVICE_KEYS.map((k) =>
        '<button data-act="pick" data-v="' + k + '" class="' + (sheet.service === k ? 'on' : '') + '">' +
        esc(SERVICES[k].label) + '</button>').join('') + '</div>' +
      '<div class="acts"><button class="btn" data-act="create">创建</button>' +
      '<button class="btn ghost" data-act="close-sheet">取消</button></div>';
  }
  if (sheet.kind === 'import') {
    return '<h3>导入订阅</h3><p>粘机场给你的订阅链接。Moor 只在本机保存它，不会上传。</p>' +
      '<input class="field" id="subUrl" placeholder="https://…" value="' + esc(sheet.text || (S && S.sub && S.sub.url) || '') + '">' +
      '<div class="acts" style="margin-top:18px"><button class="btn" data-act="do-import">' +
      (busy ? '<span class="spin"></span>' : '导入') + '</button>' +
      '<button class="btn ghost" data-act="close-sheet">取消</button></div>';
  }
  if (sheet.kind === 'confirm') {
    return '<h3>' + esc(sheet.title) + '</h3><p>' + esc(sheet.text) + '</p>' +
      '<div class="acts"><button class="btn' + (sheet.danger ? ' danger' : '') + '" data-act="confirm-yes">' +
      esc(sheet.ok) + '</button><button class="btn ghost" data-act="close-sheet">取消</button></div>';
  }
  return '';
}
function renderSheet() {
  const m = $('#mask');
  const s = $('#sheet');
  if (!m || !s) return;
  s.innerHTML = sheetHtml();
  m.classList.toggle('on', !!sheet);
  s.classList.toggle('on', !!sheet);
  if (sheet && sheet.kind === 'new') {
    const inp = $('#newName');
    if (inp && !sheet._focused) { inp.focus(); sheet._focused = true; }
  }
  if (sheet && sheet.kind === 'import') {
    const inp = $('#subUrl');
    if (inp && !sheet._focused) { inp.focus(); sheet._focused = true; }
  }
}
function openSheet(next) { sheet = next; renderSheet(); }
function closeSheet() { sheet = null; renderSheet(); }

/* ── 渲染 ─────────────────────────────────────────── */
function viewLoading() {
  return '<div class="page"><div class="head"><div><h1>&nbsp;</h1><p class="say">正在连本机服务…</p></div></div></div>';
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
  if (sample && !document.getElementById('sampleTag')) {
    const t = document.createElement('div');
    t.id = 'sampleTag'; t.className = 'toast on';
    t.style.cssText = 'bottom:30px;left:auto;right:26px;transform:none;opacity:.72;font-size:11.5px;padding:7px 12px';
    t.textContent = '样例数据 · 后端没连上';
    document.body.appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; }, 3200);
  }
}
function render() { renderNav(); renderGuard(); renderMain(); renderSheet(); }

/* ── 动作 ─────────────────────────────────────────── */
function go(r) { route = r; if (r !== 'detail') active = ''; render(); }
function findProfile(id) { return ((S && S.profiles) || []).find((p) => p.id === id); }

function doLock(id) {
  const p = findProfile(id); if (!p) return;
  if (!(S.exit && S.exit.ip)) { toast('还不知道当前出口 —— 先测一次出口画像'); return; }
  act(() => post('/api/lock', { id }), '已系泊到 ' + S.exit.ip);
}
function doUnlock(id) {
  const p = findProfile(id); if (!p) return;
  openSheet({ kind: 'confirm', id, danger: true, ok: '解锁',
    title: '解锁 ' + (p.name || p.id),
    text: '解锁之后换节点就会换 IP。服务端会看到一个新的出口。' });
}
function doBuild() {
  act(() => post('/api/build'), '开始测绘出口…');
}
function doNew() {
  openSheet({ kind: 'new', name: '', service: 'anthropic' });
}
function doDel(id) {
  const p = findProfile(id); if (!p) return;
  openSheet({ kind: 'confirm', id, danger: true, ok: '删除',
    title: '删除 ' + (p.name || p.id),
    text: '只删这个账号的系泊记录与端口，订阅和节点都不动。' });
}
function doConsist(id) { act(() => post('/api/consist', { id }), '检查完成'); }
function doFix(id, action) {
  act(() => post('/api/consist/apply', { id, action }), action === 'align_tz' ? '时区已对齐' : '已还原');
}

/* ── 事件 ─────────────────────────────────────────── */
document.addEventListener('click', (e) => {
  const nav = e.target.closest('[data-nav]');
  if (nav) { go(nav.getAttribute('data-nav')); return; }

  const el = e.target.closest('[data-act]');
  if (!el) return;
  const a = el.getAttribute('data-act');
  const id = el.getAttribute('data-id') || '';

  if (a === 'open')   { active = id; route = 'detail'; render(); }
  else if (a === 'back')   go('accounts');
  else if (a === 'view') {
    const v = el.getAttribute('data-v');
    view = v; render();
    post('/api/view', { view: v }).catch(() => {});
  }
  else if (a === 'lock')   doLock(id);
  else if (a === 'unlock') doUnlock(id);
  else if (a === 'build')  doBuild();
  else if (a === 'new')    doNew();
  else if (a === 'del')    doDel(id);
  else if (a === 'consist') doConsist(id || active);
  else if (a === 'fix')    doFix(id || active, el.getAttribute('data-a'));
  else if (a === 'import') openSheet({ kind: 'import', text: '' });
  else if (a === 'pick')   { sheet.service = el.getAttribute('data-v'); sheet._focused = true; renderSheet(); }
  else if (a === 'create') {
    const n = $('#newName');
    const name = (n && n.value || '').trim() || '新账号';
    const service = (sheet && sheet.service) || 'anthropic';
    const taken = ((S && S.profiles) || []).length;
    const id = 'acct-' + (taken + 1 + Math.floor(Math.random() * 900) + 100);
    act(() => post('/api/profile', { id, name, service }).then(() => { closeSheet(); }), '已创建');
  }
  else if (a === 'do-import') {
    const u = $('#subUrl');
    const url = (u && u.value || '').trim();
    if (!url) { toast('还没填链接'); return; }
    busy = true; renderSheet();
    post('/api/sub', { url })
      .then((j) => { busy = false; closeSheet(); render(); toast('已导入 ' + ((j.state && j.state.sub.nodes) || '') + ' 个节点'); })
      .catch((err) => { busy = false; renderSheet(); toast(err.message || '导入失败'); });
  }
  else if (a === 'confirm-yes') {
    const s = sheet;
    if (!s) return;
    if (s.ok === '删除') act(() => post('/api/profile/delete', { id: s.id }).then(() => { closeSheet(); go('accounts'); }), '已删除');
    else if (s.ok === '解锁') act(() => post('/api/unlock', { id: s.id, why: '用户解锁' }).then(() => { closeSheet(); }), '已解锁');
  }
  else if (a === 'close-sheet') closeSheet();
  else if (a === 'copy') {
    const t = el.getAttribute('data-t');
    if (navigator.clipboard) navigator.clipboard.writeText(t).then(() => toast('已复制 ' + t)).catch(() => toast(t));
    else toast(t);
  }
  else if (a === 'toggle') {
    const k = el.getAttribute('data-k');
    if (k === 'sticky') act(() => post('/api/sticky', { on: !(S && S.sticky) }), S && S.sticky ? '守护已关' : '守护已开');
    else if (k === 'kernel') act(() => post('/api/kernel', { on: !(S && S.kernel && S.kernel.running) }), '正在切换内核…');
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && sheet) closeSheet();
  if (e.key === 'Enter' && sheet) {
    if (sheet.kind === 'new') { const b = $('[data-act="create"]'); if (b) b.click(); }
    if (sheet.kind === 'import') { const b = $('[data-act="do-import"]'); if (b) b.click(); }
  }
});

/* ── 轮询 ─────────────────────────────────────────── */
async function load() {
  try {
    const r = await fetch('/api/state', { cache: 'no-store' });
    if (!r.ok) throw new Error('http ' + r.status);
    const j = await r.json();
    S = j.state || j;
    if (S && S.view) view = S.view;
    sample = false;
  } catch (err) {
    if (!S) { S = JSON.parse(JSON.stringify(MOCK)); view = S.view; }
    sample = true;
  }
  // 弹层开着的时候别重绘主区：会把正在输入的内容抹掉
  if (sheet) { renderNav(); renderGuard(); } else render();
  const building = !!(S && S.exitmap && S.exitmap.building);
  const every = building ? 1500 : 4000;
  clearTimeout(timer);
  timer = setTimeout(load, every);
}
load();
