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

/* Grok 与 Cursor 的品牌色是近黑（#1D1D1F），暗色下压在深色卡片上几乎看不见。
   主题是 dark（或 auto 且系统是深色）时换成近白，其余服务色不动。 */
const DARK_INK = '#1D1D1F';
const LIGHT_INK = '#F2F2F5';
function isDark() {
  const t = document.documentElement.getAttribute('data-theme') || 'auto';
  if (t === 'dark') return true;
  if (t === 'light') return false;
  return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
}
function svcHue(hue) {
  return (isDark() && String(hue).toUpperCase() === DARK_INK) ? LIGHT_INK : hue;
}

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
  sticky: true, view: 'simple', version: '0.4.3',
  kernel: { running: false, port: 17891, ui_port: 7900 },
  sub: { url: '', ua: 'clash.meta', nodes: 0, fallbacks: [], used: '', fallback_used: false },
  exit: { ip: '203.0.113.7', loc: 'SG', v6: false },
  exitmap: { exists: true, built_at: Math.floor(Date.now() / 1000) - 7300, exits: 12, nodes_ok: 55, failed: 0, v6_nodes: 4, stale: false,
    building: false, last_error: '', last_error_at: 0,
    progress: { done: 0, total: 0, node: '', stage: '', percent: 0, elapsed_s: 0, eta_s: 0 } },
  pools: [
    { ip: '203.0.113.7', loc: 'SG', colo: 'SIN', count: 3, nodes: ['新加坡2 | 高速专线', 'AWS新加坡05', '日本07'],
      purity: { known: true, score: 88, grade: '极洁净', ok: true, cc: 'SG', country: 'Singapore',
                city: 'Singapore', org: 'Cloudflare, Inc.', asn: 13335,
                tags: ['机房/Cloudflare'], at: Math.floor(Date.now() / 1000) - 600 } },
    { ip: '203.0.113.88', loc: 'JP', colo: 'NRT', count: 7, nodes: ['东京01', '大阪02'],
      purity: { known: false, score: null, grade: '', ok: true, cc: '', country: '', city: '',
                org: '', asn: '', tags: [], at: 0 } },
  ],
  purity: { scored: 1, avg: 88, floor: 60, below: 0, unknown: 1, exits: 2,
    measured_at: Math.floor(Date.now() / 1000) - 600, age_s: 600,
    measuring: false, error: '',
    progress: { done: 0, total: 0, ip: '', percent: 0, elapsed_s: 0, eta_s: 0 }, last: {} },
  profiles: [
    { id: 'claude-main', name: 'Claude 主号', service: 'anthropic', locked_ip: '203.0.113.7', loc: 'SG',
      pool: 3, pool_kept: 3, bind_node: '新加坡2 | 高速专线', drift_30d: 2, port: 17891,
    drift_hist: [0,0,0,0,1,0,0,0,0,0,0,2,0,0,0,0,0,0,0,0,0,0,1,0,0,0,0,0,0,0].map((n, i) => ({
      date: '2026-11-' + String(i + 1).padStart(2, '0'),
      label: '11-' + String(i + 1).padStart(2, '0'), n })),
    drift_log: [
      { ts: Math.floor(Date.now() / 1000) - 5400, from: '203.0.113.7', to: '198.51.100.9', node: '新加坡2 | 高速专线', why: '', kind: 'drift' },
      { ts: Math.floor(Date.now() / 1000) - 3 * 86400, from: '198.51.100.9', to: '203.0.113.7', node: '新加坡2 | 高速专线', why: '', kind: 'drift' },
      { ts: Math.floor(Date.now() / 1000) - 9 * 86400, from: '203.0.113.7', to: '', node: '', why: '解锁 用户操作', kind: 'unlock' },
    ],
      service_locks: { openai: '203.0.113.88' }, service_pools: { openai: 7 },
      pool_gate: { floor: 60, dropped: [], unknown: 0, emptied: false },
      probe: { anthropic: { state: 'ok' } },
      consist: { score: 74, items: [
        { key: 'tz', level: 'warn', title: '系统时区与出口国差 11 小时', action: 'align_tz' },
        { key: 'base_url', level: 'info', title: '上游是官方域名' },
      ] } },
  ],
  settings: { probe_interval: 600, purity_floor: 60, drift_alert: true, port_base: 17891, theme: 'auto', lang: 'auto' },
  autostart: { supported: true, intent: false, enabled: false, command: '', expected: '', drift: false },
  update: { current: '0.4.3', latest: '0.3.3', available: false, page: '', asset: '',
    asset_size: 0, checked_at: 0, checking: false, can_apply: true, auto: true, error: '', note: '' },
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
let quitting = false;     // 已经点了退出：别再轮询、别再重绘

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* 订阅地址里有 token，界面上只露主机名。 */
function hostOf(u) {
  try { return new URL(String(u || '')).host || ''; } catch (e) { return ''; }
}

/* 国家编号 → 名字。界面上一律「编号 · 名字」：编号能直接对配置和日志，
   名字是给人看的；只有编号没名字时也不装懂，就显示编号。            */
const COUNTRY = {
  AE: ['阿联酋', 'UAE'], AR: ['阿根廷', 'Argentina'], AT: ['奥地利', 'Austria'],
  AU: ['澳大利亚', 'Australia'], AZ: ['阿塞拜疆', 'Azerbaijan'], BA: ['波黑', 'Bosnia'],
  BD: ['孟加拉国', 'Bangladesh'], BE: ['比利时', 'Belgium'], BG: ['保加利亚', 'Bulgaria'],
  BH: ['巴林', 'Bahrain'], BM: ['百慕大', 'Bermuda'], BO: ['玻利维亚', 'Bolivia'],
  BR: ['巴西', 'Brazil'], BY: ['白俄罗斯', 'Belarus'], CA: ['加拿大', 'Canada'],
  CH: ['瑞士', 'Switzerland'], CL: ['智利', 'Chile'], CM: ['喀麦隆', 'Cameroon'],
  CN: ['中国', 'China'], CO: ['哥伦比亚', 'Colombia'], CR: ['哥斯达黎加', 'Costa Rica'],
  CY: ['塞浦路斯', 'Cyprus'], CZ: ['捷克', 'Czechia'], DE: ['德国', 'Germany'],
  DK: ['丹麦', 'Denmark'], DO: ['多米尼加', 'Dominican Rep.'], DZ: ['阿尔及利亚', 'Algeria'],
  EC: ['厄瓜多尔', 'Ecuador'], EE: ['爱沙尼亚', 'Estonia'], EG: ['埃及', 'Egypt'],
  ES: ['西班牙', 'Spain'], ET: ['埃塞俄比亚', 'Ethiopia'], FI: ['芬兰', 'Finland'],
  FJ: ['斐济', 'Fiji'], FR: ['法国', 'France'], GB: ['英国', 'United Kingdom'],
  GE: ['格鲁吉亚', 'Georgia'], GH: ['加纳', 'Ghana'], GI: ['直布罗陀', 'Gibraltar'],
  GR: ['希腊', 'Greece'], GT: ['危地马拉', 'Guatemala'], GU: ['关岛', 'Guam'],
  HK: ['中国香港', 'Hong Kong'], HN: ['洪都拉斯', 'Honduras'], HR: ['克罗地亚', 'Croatia'],
  HU: ['匈牙利', 'Hungary'], ID: ['印度尼西亚', 'Indonesia'], IE: ['爱尔兰', 'Ireland'],
  IL: ['以色列', 'Israel'], IN: ['印度', 'India'], IR: ['伊朗', 'Iran'], IS: ['冰岛', 'Iceland'],
  IT: ['意大利', 'Italy'], JM: ['牙买加', 'Jamaica'], JO: ['约旦', 'Jordan'], JP: ['日本', 'Japan'],
  KE: ['肯尼亚', 'Kenya'], KH: ['柬埔寨', 'Cambodia'], KR: ['韩国', 'South Korea'],
  KW: ['科威特', 'Kuwait'], KY: ['开曼群岛', 'Cayman Is.'], KZ: ['哈萨克斯坦', 'Kazakhstan'],
  LA: ['老挝', 'Laos'], LI: ['列支敦士登', 'Liechtenstein'], LK: ['斯里兰卡', 'Sri Lanka'],
  LT: ['立陶宛', 'Lithuania'], LU: ['卢森堡', 'Luxembourg'], LV: ['拉脱维亚', 'Latvia'],
  MA: ['摩洛哥', 'Morocco'], MC: ['摩纳哥', 'Monaco'], MD: ['摩尔多瓦', 'Moldova'],
  ME: ['黑山', 'Montenegro'], MK: ['北马其顿', 'North Macedonia'], MM: ['缅甸', 'Myanmar'],
  MN: ['蒙古', 'Mongolia'], MO: ['中国澳门', 'Macao'], MT: ['马耳他', 'Malta'],
  MU: ['毛里求斯', 'Mauritius'], MV: ['马尔代夫', 'Maldives'], MX: ['墨西哥', 'Mexico'],
  MY: ['马来西亚', 'Malaysia'], NG: ['尼日利亚', 'Nigeria'], NL: ['荷兰', 'Netherlands'],
  NO: ['挪威', 'Norway'], NP: ['尼泊尔', 'Nepal'], NZ: ['新西兰', 'New Zealand'],
  OM: ['阿曼', 'Oman'], PA: ['巴拿马', 'Panama'], PE: ['秘鲁', 'Peru'],
  PF: ['法属波利尼西亚', 'French Polynesia'], PG: ['巴布亚新几内亚', 'Papua New Guinea'],
  PH: ['菲律宾', 'Philippines'], PK: ['巴基斯坦', 'Pakistan'], PL: ['波兰', 'Poland'],
  PR: ['波多黎各', 'Puerto Rico'], PT: ['葡萄牙', 'Portugal'], PY: ['巴拉圭', 'Paraguay'],
  QA: ['卡塔尔', 'Qatar'], RE: ['留尼汪', 'Reunion'], RO: ['罗马尼亚', 'Romania'],
  RS: ['塞尔维亚', 'Serbia'], RU: ['俄罗斯', 'Russia'], SA: ['沙特阿拉伯', 'Saudi Arabia'],
  SC: ['塞舌尔', 'Seychelles'], SE: ['瑞典', 'Sweden'], SG: ['新加坡', 'Singapore'],
  SI: ['斯洛文尼亚', 'Slovenia'], SK: ['斯洛伐克', 'Slovakia'], SM: ['圣马力诺', 'San Marino'],
  SN: ['塞内加尔', 'Senegal'], SV: ['萨尔瓦多', 'El Salvador'], TH: ['泰国', 'Thailand'],
  TN: ['突尼斯', 'Tunisia'], TR: ['土耳其', 'Turkiye'], TT: ['特立尼达和多巴哥', 'Trinidad'],
  TW: ['中国台湾', 'Taiwan'], TZ: ['坦桑尼亚', 'Tanzania'], UA: ['乌克兰', 'Ukraine'],
  UG: ['乌干达', 'Uganda'], US: ['美国', 'United States'], UY: ['乌拉圭', 'Uruguay'],
  UZ: ['乌兹别克斯坦', 'Uzbekistan'], VA: ['梵蒂冈', 'Vatican'], VE: ['委内瑞拉', 'Venezuela'],
  VG: ['英属维尔京群岛', 'BVI'], VN: ['越南', 'Vietnam'], XK: ['科索沃', 'Kosovo'],
  ZA: ['南非', 'South Africa'],
};
function locText(code) {
  const cc = String(code || '').toUpperCase();
  if (!cc) return '';
  const hit = COUNTRY[cc];
  if (!hit) return cc;
  return cc + ' · ' + (LANG === 'en' ? hit[1] : hit[0]);
}
/* 门槛那行得说清「数据有没有」—— 没有数据时门槛是放行的，不能写成正在生效。 */
function purityText(pu) {
  const f = (pu && pu.floor) || 60;
  if (!pu || !pu.exits) return '低于这个分的出口不进 AI 池';
  if (pu.measuring) {
    const p = pu.progress || {};
    return '正在测纯净度 ' + (p.done || 0) + '/' + (p.total || 0) + (p.ip ? ' · ' + esc(p.ip) : '');
  }
  if (!pu.scored) return '还没有纯净度数据 —— 门槛这一轮按放行处理';
  return '已评分 ' + pu.scored + '/' + pu.exits + ' · ' + pu.below + ' 个低于 ' + f + ' 分' +
    (pu.unknown ? ' · ' + pu.unknown + ' 个未评分' : '');
}

/* 一个出口的纯净度：没数据就明说没数据，别拿 0 分唬人。 */
function scoreText(pv) {
  if (!pv || !pv.known) return '<span class="dim">未测</span>';
  return '<span class="score' + (pv.ok ? '' : ' low') + '">' + pv.score + '</span>' +
    (pv.grade ? ' <span class="dim">' + esc(pv.grade) + '</span>' : '');
}

/* ── 进度 ─────────────────────────────────────────────
   条只给「大概到哪了」，真正让人安心的是三个数字：已完成几个 / 已用多久 /
   还要多久。剩余时间是按当前平均速度估的，没测完第一个就估不出来 —— 那时候
   宁可写「还在估」，也不要编一个数字。 */
function pct(done, total) {
  const t = Math.max(0, Number(total) || 0);
  const d = Math.max(0, Number(done) || 0);
  return t ? Math.min(100, Math.round((d * 100) / t)) : 0;
}
function fmtSecs(s) {
  s = Math.max(0, Math.round(Number(s) || 0));
  if (!s) return '';
  if (s < 60) return s + ' 秒';
  const m = Math.floor(s / 60), r = s % 60;
  if (m < 60) return r ? m + ' 分 ' + r + ' 秒' : m + ' 分';
  return Math.floor(m / 60) + ' 小时 ' + (m % 60) + ' 分';
}
/* 一条进度：标题 + 百分比 + 条 + 一行小字。o = {title, done, total, note, elapsed_s, eta_s, spin} */
function progressBox(o) {
  const t = Math.max(0, Number(o.total) || 0);
  const d = Math.min(Math.max(0, Number(o.done) || 0), t || Infinity);
  const p = pct(d, t);
  const meta = [];
  if (t) meta.push('已完成 ' + d + ' / ' + t);
  if (o.note) meta.push(o.note);
  if (o.elapsed_s) meta.push('已用 ' + fmtSecs(o.elapsed_s));
  if (t && d < t) meta.push(o.eta_s ? '剩余约 ' + fmtSecs(o.eta_s) : '剩余时间还在估');
  else if (t) meta.push('收尾中');
  return '<div class="prog">' +
    '<div class="progTop"><span class="progTitle">' +
      (o.spin ? '<span class="spin"></span> ' : '') + esc(o.title) + '</span>' +
      '<span class="progPct mono">' + p + '%</span></div>' +
    '<div class="progBar" role="progressbar" aria-valuenow="' + p + '" aria-valuemin="0" aria-valuemax="100">' +
      '<i style="width:' + p + '%"></i></div>' +
    '<div class="progMeta">' + meta.map(esc).join(' · ') + '</div>' +
  '</div>';
}

/* 节点名里的国旗字符一律不显示：它是机场的营销装饰，不是信息。 */
/* ── 浏览器自检 ───────────────────────────────────────
   软件只能管网络出口。浏览器指纹、WebRTC、字体这些在浏览器手里，
   这里把它们量出来给人看，而不是假装能改。只在本地跑，不上传。 */
const TZ_OFFSETS = {
  US: [-10, -9, -8, -7, -6, -5, -4], CA: [-8, -7, -6, -5, -4, -3.5],
  JP: [9], KR: [9], SG: [8], HK: [8], TW: [8], CN: [8], MY: [8], TH: [7], VN: [7], ID: [7],
  GB: [0, 1], IE: [0, 1], PT: [0, 1], DE: [1, 2], NL: [1, 2], FR: [1, 2], BE: [1, 2],
  SE: [1, 2], NO: [1, 2], DK: [1, 2], PL: [1, 2], CZ: [1, 2], AT: [1, 2], CH: [1, 2],
  IT: [1, 2], ES: [1, 2], FI: [2, 3], TR: [3], AE: [4], IN: [5.5], BR: [-3], ZA: [2],
  RU: [3, 4, 5, 6, 7, 8, 9, 10, 11, 12], AU: [8, 9.5, 10, 11], NZ: [12, 13],
};
let leak = null;   // { at, items:[{k, s, v, note}] }  最后一次自检结果
function isPrivateIp(ip) {
  if (!ip) return false;
  if (ip.indexOf(':') >= 0) return /^f[cd]/i.test(ip) || /^fe80/i.test(ip) || ip === '::1';
  const p = ip.split('.').map(Number);
  if (p.length !== 4) return false;
  return p[0] === 10 || p[0] === 127 || p[0] === 0 ||
    (p[0] === 192 && p[1] === 168) || (p[0] === 172 && p[1] >= 16 && p[1] <= 31) ||
    (p[0] === 169 && p[1] === 254);
}
function hash32(s) {   // FNV-1a：只用来比「同一台机器是否稳定」
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = (h * 0x01000193) >>> 0; }
  return ('00000000' + h.toString(16)).slice(-8);
}
function canvasMark() {
  try {
    const c = document.createElement('canvas');
    c.width = 240; c.height = 60;
    const x = c.getContext('2d');
    if (!x) return '';
    x.textBaseline = 'top';
    x.font = '16px "Segoe UI", system-ui, sans-serif';
    x.fillStyle = '#f60'; x.fillRect(10, 8, 120, 26);
    x.fillStyle = '#069'; x.fillText('Moor 自检 AaBbGg 0123', 12, 12);
    x.strokeStyle = 'rgba(60,20,120,.7)';
    x.beginPath(); x.arc(180, 30, 20, 0, Math.PI * 2); x.stroke();
    return hash32(c.toDataURL());
  } catch (e) { return ''; }
}
function gpuMark() {
  try {
    const c = document.createElement('canvas');
    const g = c.getContext('webgl') || c.getContext('experimental-webgl');
    if (!g) return '';
    const d = g.getExtension('WEBGL_debug_renderer_info');
    return String((d ? g.getParameter(d.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER)) || '');
  } catch (e) { return ''; }
}
function webrtcIps(ms) {
  return new Promise((done) => {
    const out = [];
    let pc = null, t = null;
    const fin = () => { clearTimeout(t); try { if (pc) pc.close(); } catch (e) {} done(out); };
    try {
      pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.cloudflare.com:3478' }] });
    } catch (e) { done(out); return; }
    pc.onicecandidate = (ev) => {
      const cand = ev && ev.candidate && ev.candidate.candidate;
      if (!cand) { fin(); return; }
      const m = String(cand).match(/(\d{1,3}(?:\.\d{1,3}){3}|[a-f0-9]{1,4}(?::[a-f0-9]{0,4}){2,7}|[a-z0-9-]+\.local)/i);
      if (m && out.indexOf(m[1]) < 0) out.push(m[1]);
    };
    try {
      pc.createDataChannel('moor');
      pc.createOffer().then((o) => pc.setLocalDescription(o)).catch(() => fin());
    } catch (e) { fin(); }
    t = setTimeout(fin, ms || 2600);
  });
}
function utcText(h) {
  const base = h >= 0 ? '+' : '-';
  const a = Math.abs(h);
  const m = Math.round((a - Math.floor(a)) * 60);
  return 'UTC' + base + Math.floor(a) + (m ? ':' + (m < 10 ? '0' + m : m) : '');
}
function dotOf(s) {
  return '<i class="dot ' + (s === 'ok' ? 'ok' : s === 'warn' ? 'warn' : s === 'bad' ? 'bad' : '') + '"></i> ';
}
async function runLeak() {
  const items = [];
  const ip = (S && S.exit && S.exit.ip) || '';
  const loc = (S && S.exit && S.exit.loc) || '';
  items.push({ k: '出口 IP', s: ip ? 'ok' : 'note',
    v: ip ? esc(ip) + (loc ? ' · ' + esc(loc) : '') : '还不知道',
    note: 'Moor 这一侧看到的地址（内核给的）' });

  const cand = await webrtcIps(2600);
  const pub = cand.filter((x) => /^\d+\.\d+\.\d+\.\d+$/.test(x) && !isPrivateIp(x));
  const v6pub = cand.filter((x) => x.indexOf(':') >= 0 && !isPrivateIp(x));
  const priv = cand.filter((x) => isPrivateIp(x) && x.indexOf(':') < 0);
  const masked = cand.filter((x) => /\.local$/i.test(x));
  const stray = pub.concat(v6pub).filter((x) => x !== ip);
  if (stray.length) {
    items.push({ k: 'WebRTC', s: 'bad', v: '直连暴露了 ' + stray.length + ' 个地址',
      note: stray.join('、') + ' 绕过代理直连，服务端拿它和出口 IP 一比就知道你换了国家' });
  } else if (pub.length || v6pub.length) {
    items.push({ k: 'WebRTC', s: 'ok', v: '候选地址就是出口', note: cand.join('、') });
  } else if (masked.length) {
    items.push({ k: 'WebRTC', s: 'ok', v: '网卡地址被混淆成 .local', note: 'Chrome 的 mDNS 混淆，没有露出真实地址' });
  } else if (priv.length) {
    items.push({ k: 'WebRTC', s: 'warn', v: '露出局域网地址', note: priv.join('、') + ' 只能定位到你所在的网络，但也算一条线索' });
  } else {
    items.push({ k: 'WebRTC', s: 'note', v: '没拿到候选', note: 'WebRTC 被禁用或被策略挡住 —— 对隐私是好事' });
  }

  const tz = (Intl && Intl.DateTimeFormat && Intl.DateTimeFormat().resolvedOptions().timeZone) || '';
  const off = -new Date().getTimezoneOffset() / 60;
  const want = TZ_OFFSETS[String(loc).toUpperCase()] || null;
  if (!want) {
    items.push({ k: '时区', s: 'note', v: tz + '（' + utcText(off) + '）',
      note: loc ? '出口国 ' + esc(loc) + ' 不在内置表里，自己核一下' : '还不知道出口国' });
  } else if (want.indexOf(off) >= 0) {
    items.push({ k: '时区', s: 'ok', v: tz + '（' + utcText(off) + '）', note: '与出口国 ' + esc(loc) + ' 一致' });
  } else {
    items.push({ k: '时区', s: 'warn', v: tz + '（' + utcText(off) + '）',
      note: '出口国 ' + esc(loc) + ' 常见 ' + want.map(utcText).join(' / ') + ' —— 差这么多时，服务端比 IP 还先怀疑' });
  }

  const langs = (navigator && navigator.languages) || [];
  items.push({ k: '语言', s: 'note', v: esc((navigator && navigator.language) || '?' ) + (langs.length > 1 ? ' · 还有 ' + (langs.length - 1) + ' 个' : ''),
    note: 'Moor 不动这一项：装语言/UA 伪造扩展反而更容易自相矛盾' });
  items.push({ k: 'UA / 平台', s: 'note', v: esc((navigator && navigator.platform) || '?'),
    note: String((navigator && navigator.userAgent) || '').slice(0, 96) });

  const cores = (navigator && navigator.hardwareConcurrency) || 0;
  const mem = (navigator && navigator.deviceMemory) || 0;
  const sc = window.screen || {};
  items.push({ k: '硬件', s: 'note',
    v: cores + ' 核' + (mem ? ' / ' + mem + ' GB' : '') + ' · ' + (sc.width || 0) + '×' + (sc.height || 0) + ' @' + (window.devicePixelRatio || 1) + 'x',
    note: '核数、内存、屏幕、像素比拼起来就够认一台机器' });

  const cv = canvasMark();
  items.push({ k: 'Canvas 指纹', s: 'note', v: cv ? esc(cv) : '取不到',
    note: cv ? '同一浏览器同一机器稳定，换设备就变 —— 它认得机器，认不得人' : 'Canvas 被禁用' });
  const gpu = gpuMark();
  items.push({ k: 'GPU', s: 'note', v: gpu ? esc(String(gpu).slice(0, 60)) : '取不到',
    note: gpu ? '显卡型号是最稳的指纹之一，比 UA 难改' : 'WebGL 被禁用，这条看不了' });
  items.push({ k: 'IPv6', s: 'note', v: '浏览器里看不到',
    note: '走没走 v6 要看出口页的 v6 节点数；v6 直连会绕开 v4 的出口' });

  const warn = items.filter((x) => x.s === 'warn').length;
  const bad = items.filter((x) => x.s === 'bad').length;
  return { at: Date.now(), items, warn, bad };
}
function leakRows() {
  const head = row('查一遍', '<button class="btn ghost"' + (busy ? ' disabled style="opacity:.4"' : '') +
    ' data-act="leak">' + (busy && leak && leak._running ? '<span class="spin"></span>' : '自检') + '</button>',
    leak ? '上次 ' + ago(Math.floor(leak.at / 1000)) + ' · ' + (leak.bad ? leak.bad + ' 项要处理' : leak.warn ? leak.warn + ' 项不一致' : '没有明显冲突')
         : '只在浏览器里跑，不上传任何东西');
  const body = leak ? leak.items.map((it) => row(it.k, dotOf(it.s) + it.v, it.note)).join('') :
    row('要看什么', '<span class="dim">WebRTC / 时区 / 语言 / 硬件 / Canvas / GPU</span>', '这些都是 Moor 改不了、但服务端会看的');
  return head + body +
    row('边界', '<span class="dim">软件管网络出口，管不到浏览器</span>', '细节见仓库 docs/浏览器自检与指纹边界.md');
}
function doLeak() {
  if (busy) return;
  busy = true;
  leak = { at: Date.now(), items: [], warn: 0, bad: 0, _running: true };
  render();
  runLeak().then((r) => { leak = r; busy = false; render(); })
    .catch((e) => { busy = false; leak = null; toast('自检没跑完：' + (e.message || e)); render(); });
}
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
/* 一个出口的「详细地址」：城市 + 归属组织/ASN + Cloudflare 入口点。
   前两项来自纯净度数据源（没测过就没有），colo 是画像里本来就有的。 */
function addrDetail(g) {
  const pu = (g && g.purity) || {};
  const out = [];
  if (pu.city) out.push(pu.city);
  if (pu.org) out.push(pu.org + (pu.asn ? ' · AS' + pu.asn : ''));
  else if (pu.asn) out.push('AS' + pu.asn);
  if (g && g.colo) out.push(g.colo);
  return out.join(' · ');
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
  // 「简单/专业」各自在解释自己；把这句说明放悬停，不占标题行
  return '<div class="seg" role="tablist" title="' + esc(viewNote()) + '">' +
    [['simple', '简单'], ['pro', '专业']].map(([v, t]) =>
      '<button role="tab" data-act="view" data-v="' + v + '" aria-selected="' + (view === v) + '">' + t + '</button>'
    ).join('') + '</div>';
}
/* 两档不是「藏几个数字」，而是两种读法：
   简单 = 现在能不能用、下一步做什么；专业 = 端口、池子、纯净度、分锁、自洽分项各是多少。
   同一份 state，两种答案；别在简单档里留半套技术细节，也别在专业档里删掉判断依据。 */
const isPro = () => view === 'pro';
function viewNote() {
  return isPro()
    ? '专业：端口、节点池、纯净度、分锁、自洽分项全摊开'
    : '简单：只留状态和下一步，技术细节在「专业」里';
}
/* 一个账号此刻最该做的一件事。顺序就是「从零到能跑」的前置依赖。 */
function nextStep(p) {
  const sub = (S && S.sub) || {};
  const em = (S && S.exitmap) || {};
  const k = (S && S.kernel) || {};
  const gate = (p && p.pool_gate) || {};
  if (!sub.nodes) return { t: '还没有节点 —— 先导入一条订阅', act: 'import', label: '导入订阅' };
  if (!em.exists) return { t: '还没测过出口 —— 测一遍才知道谁跟谁同一个 IP', act: 'build', label: '测一遍所有节点' };
  if (!k.running) return { t: '内核没在跑 —— 不启动它就只是看记录', act: 'kernel', label: '启动内核' };
  if (!p.locked_ip) return { t: '还没锁定 —— 挑一个出口锁住，之后换节点不换 IP', act: 'lock', label: '锁定 IP' };
  if (gate.emptied) return { t: '门槛把这个池的节点全挡了 —— 这一轮按全放行处理', act: 'purity', label: '重测纯净度' };
  if (p.pool <= 1) return { t: '这个出口没有同 IP 的备选节点 —— 掉线就等于换 IP', act: 'open', label: '看详情' };
  // 「接上了没有」要排在「漂没漂」前面：漂移说的是这条路变过，可这条路压根没通时，
  // 先修哪条是明确的。in_use 是瞬时连接数，配合 in_use_ago 才分得清「没接上」和「接上了但这会儿闲着」。
  if (!p.in_use && p.in_use_ago == null) {
    return { t: '出口锁好了，但端口上还没有流量 —— 用「怎么用」把它接上',
             act: 'use', kind: 'browser', label: '打开专用窗口' };
  }
  if (p.drift_30d > 0) {
    return { t: '30 天里漂过 ' + p.drift_30d + ' 次 —— 看下面的「漂移记录」',
             act: 'open', label: '看记录', hint: '下面「漂移记录」里有每一次的时间和当时走的节点' };
  }
  return { t: '一切正常 —— 同一出口里还有 ' + Math.max(0, (p.pool || 1) - 1) + ' 个节点可以换',
           act: 'open', label: '看详情', hint: '要看分项就往下翻，或者切到「专业」' };
}
/* 「多久以前」：in_use_ago 是秒数，不是时间戳。 */
function seenText(sec) {
  if (sec == null) return '';
  if (sec < 90) return '一分钟内';
  if (sec < 5400) return Math.round(sec / 60) + ' 分钟前';
  if (sec < 172800) return Math.round(sec / 3600) + ' 小时前';
  return Math.round(sec / 86400) + ' 天前';
}
/* 详情页顶上的「下一步」：一句话 + 一个真能点的按钮。 */
function nextCard(p, inDetail) {
  const n = nextStep(p);
  // 详情页里再给一个「看详情 / 点开看」的按钮是死循环：用户已经在这里了。
  const right = n.act === 'open'
    ? '<span class="dim">' + esc((inDetail && n.hint) || '同一出口内换节点看「出口」里的节点池') + '</span>'
    : '<button class="btn" data-act="' + esc(n.act) + '" data-id="' + esc(p.id) + '"' +
      (n.kind ? ' data-kind="' + esc(n.kind) + '"' : '') + '>' + esc(n.label) + '</button>';
  return '<div class="nextCard"><div class="nx"><b>下一步</b><span>' + esc(n.t) + '</span></div>' + right + '</div>';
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
/* okText 可以是字符串，也可以是 (j) => 字符串：
   后端已经知道脚本落在哪，界面以前却只 toast 一句「脚本已生成…」，用户不知道去哪找。 */
function act(fn, okText) {
  if (busy) return;
  busy = true;
  fn().then((j) => {
      busy = false;
      const word = typeof okText === 'function' ? okText(j) : okText;
      if (word) toast(word);
      render();
    })
    .catch((e) => { busy = false; toast(e.message || '没成功'); render(); });
}

/* ── 左栏 ─────────────────────────────────────────── */
const NAV = [
  { k: 'accounts', t: '账号', ico: '<circle cx="8" cy="5.4" r="2.5"/><path d="M2.9 13.7c0-2.7 2.3-4.3 5.1-4.3s5.1 1.6 5.1 4.3"/>' },
  { k: 'exits', t: '出口', ico: '<path d="M2.6 8h9.6"/><path d="M8.8 4.4 12.4 8l-3.6 3.6"/>' },
  { k: 'check', t: '自检', ico: '<path d="M8 2.2 13 4v4.1c0 3.1-2.1 5-5 5.9-2.9-.9-5-2.8-5-5.9V4z"/><path d="M5.8 8.1 7.4 9.7l3-3.2"/>' },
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
/* 简单档的卡：只回答三件事 —— 是哪个账号、从哪儿出去、下一步做什么。
   端口留着（要填进工具里），池子大小与分锁数留在专业档。 */
function card(p) {
  const svc = SERVICES[p.service] || SERVICES.custom;
  const st = probeOf(p);
  const locked = !!p.locked_ip;
  const drift = p.drift_30d > 0;
  const gate = p.pool_gate || {};
  const gated = locked && !gate.emptied && p.pool_kept != null && p.pool_kept < (p.pool || 0)
    ? (p.pool || 0) - p.pool_kept : 0;
  const nx = nextStep(p);
  const meta = locked
    ? (p.pool > 1 ? '可换 ' + p.pool + ' 个节点' : '没有同出口备选')
    : '换节点就等于换 IP';
  return '<button class="card" data-act="open" data-id="' + esc(p.id) + '">' +
    '<div class="row1">' +
      '<span class="badge" style="background:' + hexa(svcHue(svc.hue), .12) + ';color:' + svcHue(svc.hue) + '">' + esc(svc.glyph) + '</span>' +
      '<span class="nm">' + esc(p.name || p.id) + '</span>' +
      (st.text ? '<span class="st"><i class="dot ' + st.cls + '"></i>' + esc(st.text) + '</span>' : '') +
    '</div>' +
    '<div class="cableRow">' +
      (p.port ? '<span class="port">:' + esc(p.port) + '</span>' : '') +
      '<span class="cable' + (locked ? '' : ' broken') + (locked && drift ? ' drift warn' : '') + '"></span>' +
      ipChip(p.locked_ip) +
    '</div>' +
    '<div class="meta"><span>' + esc(meta) + '</span>' +
      (drift ? '<span class="sep">·</span><span class="hot">漂移 ' + p.drift_30d + ' 次 / 30 天</span>' : '') +
      (gated ? '<span class="sep">·</span><span class="hot">纯净度挡 ' + gated + ' 个</span>' : '') + '</div>' +
    '<div class="nextRow"><span class="arrow" aria-hidden="true">→</span><span>' + esc(nx.t) + '</span></div>' +
  '</button>';
}
/* 专业档是账本：一行一个账号，横向能比的都在列里。
   池写成 kept/total —— 门槛挡掉几个一眼看出来，不用再去详情页算。 */
function proTable(ps) {
  const locked = ps.filter((p) => p.locked_ip).length;
  const exits = (S && S.exitmap && S.exitmap.exits) || 0;
  const nodes = (S && S.sub && S.sub.nodes) || 0;
  const dropped = ps.reduce((n, p) => n + (((p.pool_gate || {}).dropped || []).length), 0);
  const foot = ps.length + ' 个账号 · ' + locked + ' 个已系泊 · ' + exits + ' 个出口 · ' + nodes + ' 个节点' +
    (dropped ? ' · 门槛挡掉 ' + dropped + ' 个节点' : '');
  return '<div class="tcard"><div class="tscroll"><table class="table pro">' +
    '<colgroup><col style="width:17%"><col style="width:11%"><col style="width:8%">' +
      '<col style="width:16%"><col style="width:11%"><col style="width:8%"><col style="width:11%">' +
      '<col style="width:7%"><col style="width:7%"><col style="width:12%"></colgroup>' +
    '<thead><tr><th>账号</th><th>服务</th><th>端口</th><th>出口</th><th>地区</th>' +
      '<th>池</th><th>纯净度</th><th>分锁</th><th>漂移</th><th>状态</th></tr></thead><tbody>' +
    ps.map((p) => {
      const svc = SERVICES[p.service] || SERVICES.custom;
      const st = probeOf(p);
      const g = ((S && S.pools) || []).find((x) => x.ip === p.locked_ip) || {};
      const total = p.locked_ip ? (p.pool || 0) : null;
      const kept = p.pool_kept == null ? total : p.pool_kept;
      const cut = kept != null && total != null && kept < total;
      const nSvc = Object.keys(p.service_locks || {}).length;
      return '<tr data-act="open" data-id="' + esc(p.id) + '">' +
        '<td class="ellip" title="' + esc(p.name || p.id) + '">' + esc(p.name || p.id) + '</td>' +
        '<td class="dim nowrap">' + esc(svc.label) + '</td>' +
        '<td class="mono dim">' + (p.locked_ip ? esc(p.port) : '—') + '</td>' +
        '<td class="mono nowrap">' + (p.locked_ip ? esc(p.locked_ip) : '<span class="dim">未系泊</span>') + '</td>' +
        '<td class="dim nowrap">' + (p.locked_ip ? esc(locText(p.loc) || '—') : '—') + '</td>' +
        '<td class="mono nowrap' + (cut ? ' hot' : ' dim') + '">' + (total == null ? '—' : kept + '/' + total) + '</td>' +
        '<td class="nowrap">' + (p.locked_ip ? scoreText(g.purity) : '<span class="dim">—</span>') + '</td>' +
        '<td class="mono ' + (nSvc ? '' : 'dim') + '">' + (nSvc || '—') + '</td>' +
        '<td class="mono ' + (p.drift_30d ? 'hot' : 'dim') + '">' + (p.drift_30d || 0) + '</td>' +
        '<td class="nowrap">' + (st.text ? '<i class="dot ' + st.cls + '"></i>' + esc(st.text) : '<span class="dim">—</span>') + '</td>' +
        '</tr>';
    }).join('') + '</tbody>' +
    '<tfoot><tr><td colspan="10" class="dim">' + esc(foot) + '</td></tr></tfoot>' +
    '</table></div></div>';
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
        '<div class="step"><div class="n">03</div><b>锁定 IP</b><span>给账号锁定一个出口，之后换节点只在池内换，IP 不变。</span></div>' +
        '<div class="step"><div class="n">04</div><b>接入</b><span>一键开一个专用浏览器窗口，或生成启动脚本给 Claude Code 用。</span></div>' +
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
        '<button class="btn" data-act="build">测一遍所有节点</button>' +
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
/* 一眼看清「现在从哪儿出去、内核在不在、多久后再查一次」。 */
function overview() {
  const ex = (S && S.exit) || {};
  const k = (S && S.kernel) || {};
  const m = (S && S.exitmap) || {};
  const pu = (S && S.purity) || {};
  const next = S && S.next_probe_s;
  const nextText = next == null ? '' : (next >= 60 ? Math.round(next / 60) + ' 分钟后' : Math.max(0, next) + ' 秒后');
  const pills = [];
  pills.push('<span class="pill"><i class="dot ' + (k.running ? 'ok' : 'bad') + '"></i>' +
    (k.running ? '内核运行中' : '内核未启动') + '</span>');
  pills.push('<span class="pill"><span>当前出口</span>' +
    (ex.ip ? '<b class="mono">' + esc(ex.ip) + '</b>' + (ex.loc ? '<span class="dim">' + esc(locText(ex.loc)) + '</span>' : '')
           : '<span class="dim">还不知道</span>') + '</span>');
  if (nextText) pills.push('<span class="pill"><span>下次巡检</span><b>' + nextText + '</b></span>');
  // 专业档才给画像新旧、纯净度均值、订阅规模 —— 简单档三条够了
  if (isPro()) {
    if (m.exists) pills.push('<span class="pill"><span>画像</span><b>' + (m.exits || 0) + ' 出口</b>' +
      '<span class="dim">' + ago(m.built_at) + '</span></span>');
    if (pu.scored) pills.push('<span class="pill"><span>纯净度均值</span><b>' + pu.avg +
      '</b><span class="dim">门槛 ' + (pu.floor || 60) + '</span></span>');
    if (S && S.sub && S.sub.nodes) pills.push('<span class="pill"><span>订阅</span><b>' + S.sub.nodes + ' 节点</b></span>');
  }
  // 有活在跑就顶一条进来：账号页也看得见进度，点一下跳到出口页看细节
  if (m.building) {
    pills.push('<span class="pill act" data-act="go-exits"><i class="dot warn"></i><span>测绘中</span><b class="mono">' +
      pct((m.progress || {}).done, (m.progress || {}).total) + '%</b></span>');
  }
  if (pu.measuring) {
    pills.push('<span class="pill act" data-act="go-exits"><i class="dot warn"></i><span>纯净度</span><b class="mono">' +
      pct((pu.progress || {}).done, (pu.progress || {}).total) + '%</b></span>');
  }
  return '<div class="overview">' + pills.join('') + '</div>';
}
function addCard() {
  return '<button class="card add" data-act="new">' +
    '<span class="plus" aria-hidden="true">+</span>' +
    '<b>新建账号</b><span>给另一个 AI 账号系一条缆绳</span></button>';
}
function viewAccounts() {
  const ps = (S && S.profiles) || [];
  if (!ps.length) return emptyState();
  const locked = ps.filter((p) => p.locked_ip).length;
  const drifty = ps.filter((p) => p.drift_30d > 0).length;
  const loose = ps.length - locked;
  // 简单档的副标题只说人话：几个账号、几个锁住了、几个还没锁
  const say = isPro()
    ? ps.length + ' 个账号 · ' + locked + ' 个已系泊 · ' + drifty + ' 个有漂移'
    : ps.length + ' 个账号，' + (loose ? loose + ' 个还没系泊' : '全部已系泊');
  return '<div class="page">' +
    '<div class="head"><div><h1>账号</h1><p class="say">' + say + '</p></div>' +
    '<div class="aside">' + seg() + '</div></div>' +
    overview() +
    (isPro() ? proTable(ps) : '<div class="cards">' + ps.map(card).join('') + addCard() + '</div>') +
    '<div class="acts">' +
    (isPro() ? '<button class="btn" data-act="new">新建账号</button>' : '') +
    '<button class="btn ghost" data-act="build">重建出口画像</button></div>' +
  '</div>';
}

/* 一个账号可以按服务拆出口：同一个本地端口，靠域名规则分流。
   主锁是「这个账号的默认出口」，分锁只是给它开个例外，不是一个新账号。 */
function serviceLockGroup(p) {
  const locks = p.service_locks || {};
  const poolsOf = p.service_pools || {};
  const keys = Object.keys(locks).filter((k) => locks[k]);
  const out = keys.map((k) => row(
    (SERVICES[k] || {}).label || k,
    '<span class="mono">' + esc(locks[k]) + '</span>' +
      (poolsOf[k] == null ? '' : ' <span class="dim">' + poolsOf[k] + ' 个节点</span>') +
      ' <button class="btn ghost" style="height:26px;font-size:12px" data-act="unlock-svc"' +
      ' data-id="' + esc(p.id) + '" data-svc="' + esc(k) + '">解除</button>',
    '这个服务的域名走这个出口，其余流量仍走主出口'));
  if (!keys.length) {
    out.push(row('分锁', '<span class="dim">没有 —— 全部流量走上面那个出口</span>',
      '想让某个服务换一个出口时才会用到'));
  }
  if (!p.locked_ip) {
    out.push(row('加一条', '<span class="dim">先锁主出口，再拆服务</span>'));
    return group('服务分锁', out.join(''));
  }
  const free = Object.keys(SERVICES).filter((k) => k !== 'custom' && !locks[k]);
  const pools = ((S && S.pools) || []).slice(0, 30);
  if (!free.length || !pools.length) {
    out.push(row('加一条', '<span class="dim">' +
      (!free.length ? '每个服务都单独锁了' : '还没有出口画像') + '</span>'));
    return group('服务分锁', out.join(''));
  }
  out.push(row('加一条',
    '<span class="pickRow">' +
      '<select class="field" id="svcPick">' +
        free.map((k) => '<option value="' + esc(k) + '">' +
          esc((SERVICES[k] || {}).label || k) + '</option>').join('') +
      '</select>' +
      '<select class="field" id="ipPick">' +
        pools.map((g) => '<option value="' + esc(g.ip) + '">' + esc(g.ip) +
          ' · ' + esc(g.loc ? locText(g.loc) : '—') + ' · ' + g.count + ' 节点</option>').join('') +
      '</select>' +
      '<button class="btn ghost" data-act="lock-svc" data-id="' + esc(p.id) + '">锁住</button>' +
    '</span>',
    '同一个本地端口，按域名拆到不同出口'));
  return group('服务分锁', out.join(''));
}

/* ── 漂移历史 ─────────────────────────────────────── */
/* 30 天曲线：div 柱而不是 SVG —— 宽度自适应、暗色只靠 token、不用算坐标。
   零值也画一根 2px 的矮柱当基线，否则空白处分不清「那天没漂」和「没有数据」。 */
function spark(hist) {
  const hs = hist || [];
  if (!hs.length) return '<span class="dim">—</span>';
  const max = Math.max(1, hs.map((b) => b.n || 0).reduce((a, b) => Math.max(a, b), 0));
  const tip = hs.filter((b) => b.n).map((b) => b.label + ' × ' + b.n).join('、') || '30 天里没有漂移';
  return '<span class="spark" title="' + esc(tip) + '">' +
    hs.map((b) => '<i class="sparkBar' + (b.n ? ' on' : '') + '" style="height:' +
      Math.max(2, Math.round(((b.n || 0) / max) * 100)) + '%"></i>').join('') + '</span>';
}

function driftGroup(p) {
  const hist = p.drift_hist || [];
  const rows = p.drift_log || [];
  const total = hist.reduce((n, b) => n + (b.n || 0), 0);
  const KIND = { drift: '漂移', unlock: '解锁', svc: '解除分锁' };
  const out = [];
  out.push(row('30 天', hist.length
    ? spark(hist) + '<span class="dim">' + (total ? total + ' 次' : '一次都没有') + '</span>'
    : '<span class="dim">还没有历史</span>',
    '每根柱子是一天：越高说明那天漂得越多，悬停看具体哪天'));
  const show = isPro() ? rows.slice(0, 8) : rows.slice(0, 2);
  show.forEach((e) => {
    out.push(row(ago(e.ts),
      '<span class="mono">' + esc(e.from || '—') + ' → ' + esc(e.to || '—') + '</span> ' +
      '<span class="' + (e.kind === 'drift' ? 'hot' : 'dim') + '">' + (KIND[e.kind] || '') + '</span>',
      e.node ? '当时走的节点：' + clean(e.node) : ''));
  });
  if (!rows.length) {
    out.push(row('最近一次', '<span class="dim">还没有记录 —— 出口没变过</span>'));
  } else if (rows.length > show.length) {
    out.push(row('更早的', '<span class="dim">还有 ' + (rows.length - show.length) +
      ' 条（档案里只留最近 200 条）</span>'));
  }
  return group('漂移记录', out.join(''));
}

/* 浏览器窗口的时区取自系统，改不了（Windows 上 TZ 环境变量对 Chrome 无效，实测过）。
   出口在美国、系统在 Asia/Shanghai 时，站点一行 JS 就读到「人在这儿、IP 在那儿」——
   所以这一行不藏在专业档里，简单档也显示，并且能直接点「对齐」。 */
function tzRow(p) {
  const items = ((p && p.consist) || {}).items || [];
  const it = items.find((x) => x.key === 'tz');
  if (!it) return '';
  const bad = it.level === 'warn' || it.level === 'block';
  return row('系统时区', bad
    ? '<span class="rowEnd"><span><i class="dot warn"></i>' + esc(it.title) + '</span>' +
      (it.action ? '<button class="btn ghost" style="height:26px;font-size:12px" data-act="fix" data-id="' + esc(p.id) + '" data-a="' + esc(it.action) + '">对齐</button>' : '') + '</span>'
    : '<span><i class="dot ok"></i>与出口国一致</span>',
    bad
      ? '浏览器窗口的时区取自系统，站点用一行 JS 就读到 —— 对齐后整机切到出口国，用完能还原'
      : '浏览器与脚本看到的时间都对得上');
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

  /* 锁好 IP 只是配好了；流量没过来就等于没用上。
     这一组回答「然后呢」：一句实话（到底有没有流量）+ 三个能直接点的入口。
     没接上的时候它整组提到最上面 —— 那才是此刻唯一的阻塞点。 */
  const useGroup = group('怎么用', [
    row('端口上的流量', p.in_use
      ? '<span><i class="dot ok"></i>刚才有 ' + p.in_use + ' 条连接</span>'
      : (p.in_use_ago == null
          ? '<span class="dim">还没检测到流量 —— 用下面任一方式接上</span>'
          : '<span><i class="dot ok"></i>这会儿闲着 —— 上次见到流量是 ' + seenText(p.in_use_ago) + '</span>'),
      '这条是「真的在用」的证据；锁好出口只说明配置就绪'),
    row('浏览器', p.locked_ip
      ? '<span class="rowEnd"><button class="btn ghost" style="height:26px;font-size:12px" data-act="use" data-kind="browser" data-id="' + esc(p.id) + '">打开专用窗口</button>' +
        '<span class="dim">独立配置目录，不碰你日常那个浏览器</span></span>'
      : '<span class="dim">先锁定 IP</span>',
      'Chrome / Edge 会带着这个端口和一个独立用户目录打开'),
    tzRow(p),
    row('Claude Code', p.locked_ip
      ? '<button class="btn ghost" style="height:26px;font-size:12px" data-act="use" data-kind="claude" data-id="' + esc(p.id) + '">生成启动脚本</button>'
      : '<span class="dim">先锁定 IP</span>',
      '脚本里写好了 HTTPS_PROXY 与时区，先跑它再启动 claude'),
    row('Codex', p.locked_ip
      ? '<button class="btn ghost" style="height:26px;font-size:12px" data-act="use" data-kind="codex" data-id="' + esc(p.id) + '">生成启动脚本</button>'
      : '<span class="dim">先锁定 IP</span>',
      '同上，脚本按这个账号的出口时区写好'),
    row('脚本在哪', '<span class="rowEnd"><span class="mono dim">' +
      esc(((S && S.access) || {}).launchers || 'data/launchers') + '</span>' +
      '<button class="btn ghost" style="height:26px;font-size:12px" data-act="reveal">打开文件夹</button></span>',
      '生成的 .cmd / .sh 都在这里；文件名用账号 id，改名不会丢'),
  ].join(''));
  // 没接上 = 端口从没见过流量。有 in_use_ago 就说明接过，只是这会儿闲着。
  const needUse = !p.in_use && p.in_use_ago == null;

  return '<div class="page detail">' +
    '<button class="back" data-act="back">' +
      '<svg viewBox="0 0 7 12" fill="none" aria-hidden="true"><path d="M6 1 1.6 6 6 11" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>账号</button>' +
    '<div class="head"><div><h1>' + esc(p.name || p.id) + '</h1>' +
      '<p class="say">' + esc(svc.label) + (st.text ? ' · ' + esc(st.text) : '') + '</p></div>' +
      // 详情页也给一份视图切换：人在这里看完细节，想换回列表的样子不用先退出去
      '<div class="aside">' + seg() + '</div>' +
    '</div>' +
    '<div class="stat">' +
      '<div><b>' + (p.locked_ip ? esc(p.locked_ip) : '—') + '</b><span>系泊出口</span></div>' +
      '<div><b>' + (p.locked_ip ? (p.pool || 0) : 0) + '</b><span>同出口节点</span></div>' +
      '<div><b>' + (p.drift_30d || 0) + '</b><span>30 天漂移</span></div>' +
    '</div>' +
    // 简单档先给结论：下一步做什么，一个按钮就能做
    (isPro() ? '' : nextCard(p, true)) +
    (p.locked_ip && p.pool <= 1
      ? '<div class="hintbar"><i class="dot warn"></i><span>这个出口只有它自己一个节点。换节点就等于换 IP，漂移提醒会一直亮着。</span></div>'
      : '') +
    (needUse ? useGroup : '') +
    group('出口', [
      row('锁定地址', (function () {
        if (!p.locked_ip) return '<span class="dim">—</span>';
        const g = ((S && S.pools) || []).find((x) => x.ip === p.locked_ip);
        const detail = g ? addrDetail(g) : '';
        return '<span class="addr"><b class="mono">' + esc(p.locked_ip) + '</b><small>' +
          esc(detail || (g ? '详细地址还没查到 —— 点下面「测一下」' : '这个出口不在画像里')) + '</small></span>';
      })(), 'IP 是服务端认的，下面那行是它的实际落地'),
      row('地区', p.locked_ip ? esc(locText(p.loc) || '—') : '—', '编号是 ISO 国家码，名字是给人看的'),
      row('出口纯净度', (function () {
        if (!p.locked_ip) return '<span class="dim">—</span>';
        const g = ((S && S.pools) || []).find((x) => x.ip === p.locked_ip);
        if (!g) return '<span class="dim">这个出口不在画像里</span>';
        const gt = p.pool_gate || {};
        const measuring = !!(S && S.purity && S.purity.measuring);
        const btn = '<button class="btn ghost" style="height:24px;font-size:11.5px;padding:0 8px" ' +
          'data-act="purity-one" data-ip="' + esc(p.locked_ip) + '">' + (measuring ? '测量中' : '测一下') + '</button>';
        return '<span class="rowEnd">' + scoreText(g.purity) +
          (gt.emptied ? '<span class="hot">池子被门槛滤空，本轮不生效</span>'
            : (gt.dropped && gt.dropped.length ? '<span class="dim">挡掉 ' + gt.dropped.length + ' 个节点</span>' : '')) +
          btn + '</span>';
      })(), '低于门槛的出口不进 AI 池；「测一下」只查这个出口'),
      // 下面这几行是「凭什么」——留在专业档，简单档只给结论
      (isPro() ? row('判定依据', (function () {
        const g = ((S && S.pools) || []).find((x) => x.ip === p.locked_ip);
        const tags = (g && g.purity && g.purity.tags) || [];
        if (!p.locked_ip) return '<span class="dim">—</span>';
        return tags.length ? esc(tags.join('、')) : '<span class="dim">还没有评分数据</span>';
      })(), '数据源给的标记：机房、代理、住宅、落地国不一致等') : ''),
      (isPro() ? row('绑定节点', p.bind_node ? esc(clean(p.bind_node)) : '<span class="dim">未指定</span>') : ''),
      (!isPro() && Object.keys(p.service_locks || {}).length
        ? row('分锁', '<span class="dim">' + Object.keys(p.service_locks).length +
            ' 个服务走了别的出口 —— 在「专业」里改</span>')
        : ''),
    ].join('')) +
    (isPro() ? serviceLockGroup(p) : '') +
    group('入口', [
      row('本地端口', '<span class="portRow">' + esc(p.port || '—') +
        (p.locked_ip ? ' <button class="copyPill" data-act="copy" data-t="' + esc(p.port) + '">复制</button>' : '') + '</span>',
        '浏览器或工具连上这个口，流量才真的走这个出口'),
    ].join('')) +
    (needUse ? '' : useGroup) +
    driftGroup(p) +
    group('可用性', row(svc.label, st.text
      ? '<span><i class="dot ' + st.cls + '"></i>' + esc(st.text) + '</span>'
      : '<span class="dim">还没探测</span>', '探针不带任何凭据')) +
    (isPro() ? group('环境', consistRows) : '') +
    '<div class="acts">' +
      (p.locked_ip
        ? '<button class="btn ghost" data-act="unlock" data-id="' + esc(p.id) + '">解锁</button>'
        : '<button class="btn" data-act="lock" data-id="' + esc(p.id) + '">锁定 IP</button>') +
      '<button class="btn ghost" data-act="build">重建出口画像</button>' +
      '<button class="btn danger" data-act="del" data-id="' + esc(p.id) + '" style="margin-left:auto">删除</button>' +
    '</div>' +
  '</div>';
}

/* ── 视图：出口 ───────────────────────────────────── */
function viewExits() {
  const m = (S && S.exitmap) || {};
  const pu = (S && S.purity) || {};
  const pools = (S && S.pools) || [];
  /* 列宽写死 + 单行省略：五列挤在 700 px 里时，中文字被压到一列一个字，
     表头就变成竖的 —— 那是表格布局问题，不是内容问题。 */
  const pro = isPro();
  /* 简单档：只看「哪些出口、在哪个国家、干不干净」——
     节点名是排查用的，留在专业档，否则一行字挤掉三列。 */
  const cells = (g) => '<tr>' +
    '<td class="mono nowrap">' + esc(g.ip) + (isV6(g.ip) ? ' <span class="v6tag">v6</span>' : '') + '</td>' +
    '<td class="dim nowrap">' + esc(g.loc ? locText(g.loc) : '—') + '</td>' +
    (pro ? '<td class="dim ellip" title="' + esc((g.nodes || []).join('、')) + '">' +
      esc(clean((g.nodes || []).slice(0, 2).join('、'))) + ((g.nodes || []).length > 2 ? ' 等 ' + (g.nodes || []).length + ' 个' : '') + '</td>' : '') +
    (pro ? '<td class="nowrap">' + scoreText(g.purity) + '</td>' : '') +
    '<td class="mono num ' + (g.count > 1 ? '' : 'dim') + '">' + g.count + '</td></tr>';
  const span = pro ? 5 : 4;
  const rows = pools.length
    ? pools.map((g) => pro ? cells(g) : '<tr>' +
        '<td class="mono nowrap">' + esc(g.ip) + (isV6(g.ip) ? ' <span class="v6tag">v6</span>' : '') + '</td>' +
        '<td class="dim nowrap">' + esc(g.loc ? locText(g.loc) : '—') + '</td>' +
        '<td class="nowrap">' + scoreText(g.purity) + '</td>' +
        '<td class="mono num ' + (g.count > 1 ? '' : 'dim') + '">' + g.count + '</td></tr>').join('')
    : '<tr><td colspan="' + span + '" class="dim" style="padding:26px 10px">' +
      ((S && S.sub && S.sub.nodes) ? '还没有画像。点右上角「重建画像」，它会逐个节点测一次出口。' : '还没有节点。先去设置里导入一条订阅。') +
      '</td></tr>';

  const mp = m.progress || {};
  const pp = pu.progress || {};
  const bars = [];
  if (m.building) {
    bars.push(progressBox({ title: '正在测绘出口', spin: true, done: mp.done, total: mp.total,
      note: mp.stage ? '正在测 ' + clean(String(mp.stage)) : '',
      elapsed_s: mp.elapsed_s, eta_s: mp.eta_s }));
  }
  if (pu.measuring) {
    bars.push(progressBox({ title: '正在量出口纯净度', spin: true, done: pp.done, total: pp.total,
      note: pp.ip ? clean(String(pp.ip)) : '直连查，不占内核，可以继续用',
      elapsed_s: pp.elapsed_s, eta_s: pp.eta_s }));
  }
  const barHtml = bars.length ? '<div class="progCard">' + bars.join('') + '</div>' : '';
  const noNodes = !(S && S.sub && S.sub.nodes);

  return '<div class="page">' +
    '<div class="head"><div><h1>出口</h1>' +
      '<p class="say">' + (m.exits || 0) + ' 个不同出口 · ' + (m.nodes_ok || 0) + ' 个节点已测</p></div>' +
      '<div class="aside">' +
        // 两个按钮都不置灰：点下去会告诉你缺什么、或者直接帮你把前置条件补上。
        // 置灰的按钮只会让人猜「为什么不让我点」。
        '<button class="btn ghost" data-act="purity">' +
          (pu.measuring ? '<span class="spin"></span> 测量中' : '测纯净度') + '</button>' +
        '<button class="btn" data-act="build">' +
          (m.building ? '<span class="spin"></span> 测绘中' : '重建画像') + '</button></div></div>' +
    (noNodes ? '<div class="hintbar"><i class="dot warn"></i><span>还没有节点 —— 先去设置里导入一条订阅，才有东西可测。</span></div>' : '') +
    (m.last_error ? '<div class="hintbar"><i class="dot bad"></i><span>上次测绘没成功：' + esc(m.last_error) +
      (m.last_error_at ? '（' + ago(m.last_error_at) + '）' : '') + '</span></div>' : '') +
    barHtml +
    (m.stale && m.exists ? '<div class="hintbar"><i class="dot warn"></i><span>画像建于 ' + ago(m.built_at) + '。订阅换过之后池子会失真，建议重测一遍。</span></div>' : '') +
    '<div class="stat">' +
      '<div><b>' + (m.exits || 0) + '</b><span>不同出口</span></div>' +
      (pro ? '<div><b>' + (m.nodes_ok || 0) + '</b><span>节点已测</span></div>' +
             '<div><b>' + (m.v6_nodes || 0) + '</b><span>IPv6 出口</span></div>' : '') +
      '<div><b>' + (pu.scored ? (pu.avg == null ? '—' : pu.avg) : '—') + '</b><span>平均纯净度</span></div>' +
      (pro ? '<div><b>' + (pu.scored ? pu.below : '—') + '</b><span>低于门槛</span></div>' : '') +
      '<div><b class="txt">' + ago(m.built_at) + '</b><span>测绘时间</span></div>' +
    '</div>' +
    '<div class="tcard"><div class="tscroll"><table class="table exits">' +
      (pro
        ? '<colgroup><col style="width:30%"><col style="width:18%"><col><col style="width:17%"><col style="width:8%"></colgroup>' +
          '<thead><tr><th>出口</th><th>地区</th><th>节点</th><th>纯净度</th><th class="num">共用</th></tr></thead>'
        : '<colgroup><col style="width:38%"><col style="width:26%"><col><col style="width:10%"></colgroup>' +
          '<thead><tr><th>出口</th><th>地区</th><th>纯净度</th><th class="num">共用</th></tr></thead>') +
      '<tbody>' + rows + '</tbody></table></div></div>' +
    '<div class="foot"><span>测绘时 Moor 独占内核，期间不要切节点。</span>' +
      '<span>IPv6 出口不进 AI 池，地址族变化等同于换国家。</span>' +
      '<span>纯净度来自 ip.net.coffee，直连查，缓存 24 小时。</span></div>' +
  '</div>';
}

/* ── 视图：设置 ───────────────────────────────────── */
function autostartRow(au) {
  const a = au || {};
  if (!a.supported) {
    return row('开机自启', '<span class="dim">这个系统上不支持</span>', '只在 Windows 上用当前用户的 Run 项');
  }
  const note = a.drift
    ? '注册表里还是旧路径，下次启动会自动修好（也可以关一次再开）'
    : (a.enabled ? '开机后静默启动，不弹界面' : '关着 —— 想用的时候自己双击');
  return row('开机自启',
    '<button class="switch" role="switch" aria-checked="' + !!a.enabled +
    '" data-act="toggle" data-k="autostart" aria-label="开机自启"></button>', note);
}

/* ── 更新 ─────────────────────────────────────────── */
function updateRow(u) {
  const x = u || {};
  const cur = x.current || (S && S.version) || '';
  const latest = x.latest || '';
  let action, note;
  if (x.checking) {
    action = '<span class="dim"><span class="spin"></span> 检查中</span>';
    note = '问一句 GitHub，几秒就知道';
  } else if (x.available) {
    action = x.can_apply
      ? '<button class="btn" data-act="update-apply">下载并更新</button>'
      : '<button class="btn ghost" data-act="update-open">去下载</button>';
    note = '有新版 v' + esc(latest) + (x.can_apply
      ? ' —— 下完退出 Moor，会自动替换再打开'
      : ' —— 打开下载页，覆盖后重启');
  } else {
    action = '<button class="btn ghost" data-act="update-check">检查更新</button>';
    note = latest ? '已是最新（线上 v' + esc(latest) + '）'
      : (x.error ? esc(x.error) : (x.checked_at ? '上次查于 ' + ago(x.checked_at) : '还没查过'));
  }
  return row('版本', '<span class="mono">v' + esc(cur) + '</span> ' + action, note);
}

/* ── 外观 ─────────────────────────────────────────── */
const THEMES = [['auto', '自动'], ['light', '浅色'], ['dark', '深色']];
function applyTheme(t) {
  const v = (t === 'light' || t === 'dark') ? t : 'auto';
  document.documentElement.setAttribute('data-theme', v);
  // 记一份在本地：下次打开的第一帧就不会闪白（后端仍是真的来源）
  try { localStorage.setItem('moor-theme', v); } catch (e) {}
}
function themeRow() {
  const cur = ((S && S.settings && S.settings.theme) || 'auto');
  return row('外观', '<div class="seg" role="tablist">' + THEMES.map(([v, t]) =>
    '<button role="tab" data-act="theme" data-v="' + v + '" aria-selected="' + (cur === v) + '">' + t +
    '</button>').join('') + '</div>', '「自动」跟着系统走');
}

/* ── 语言 ─────────────────────────────────────────── */
const LANGS = [['auto', '自动'], ['zh', '中文'], ['en', 'English']];
let LANG = 'zh';
function resolveLang(v) {
  if (v === 'zh') return 'zh';
  if (v === 'en') return 'en';
  // auto：跟着浏览器。认不出来就当中文（原文就是中文，退一步不会出错）
  const nav = (navigator.language || '').toLowerCase();
  return nav.indexOf('zh') === 0 ? 'zh' : (nav ? 'en' : 'zh');
}
function applyLang(v) {
  LANG = resolveLang(v);
  document.documentElement.setAttribute('lang', LANG === 'en' ? 'en' : 'zh-CN');
}
function langRow() {
  const cur = ((S && S.settings && S.settings.lang) || 'auto');
  return row('语言', '<div class="seg" role="tablist">' + LANGS.map(([v, t]) =>
    '<button role="tab" data-act="lang" data-v="' + v + '" aria-selected="' + (cur === v) + '">' + t +
    '</button>').join('') + '</div>', '界面文字，数据不动');
}

function viewCheck() {
  const l = leak || {};
  const say = !leak
    ? '还没查过 —— 点「查一遍」，十几项全在本机算，不上传。'
    : (l.bad ? l.bad + ' 项要处理' : l.warn ? l.warn + ' 项不一致' : '没有发现明显冲突');
  return '<div class="page">' +
    '<div class="head"><div><h1>自检</h1><p class="say">' + esc(say) + '</p></div></div>' +
    group('浏览器侧', leakRows()) +
    group('谁管什么', [
      row('Moor 管', '网络出口 —— 出口 IP、同一出口内的节点热切、漂移告警'),
      row('Moor 不管', '浏览器指纹 —— 时区 / 语言 / UA / Canvas / GPU 由系统与浏览器决定'),
      row('文档', '<span class="v dim">docs/浏览器自检与指纹边界.md</span>', '哪些能自己修、哪些越修越可疑'),
    ].join('')) +
  '</div>';
}

function viewSettings() {
  const m = (S && S.exitmap) || {};
  const st = (S && S.settings) || {};
  const k = (S && S.kernel) || {};
  const sub = (S && S.sub) || {};
  const mins = Math.round((st.probe_interval || 600) / 60);
  return '<div class="page">' +
    '<div class="head"><div><h1>设置</h1><p class="say">只有一个原则：能不碰就不碰。</p></div></div>' +
    group('界面', themeRow() + langRow()) +
    group('订阅', [
      row('节点', (sub.nodes || 0) + ' 个', sub.ua ? '识别方式 ' + esc(sub.ua) : ''),
      row('导入', '<button class="btn ghost" data-act="import">导入 / 更换</button>', 'Clash YAML、base64、分享链接都认'),
      row('备用订阅', (sub.fallbacks || []).length ? (sub.fallbacks || []).length + ' 条' : '<span class="dim">没有</span>',
        sub.fallback_used ? '当前在用备用：' + esc(hostOf(sub.used)) : '主订阅拉不动时按顺序顶上'),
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
      row('出口信誉门槛', (st.purity_floor || 60) + ' 分', purityText(S && S.purity)),
      row('漂移提醒', st.drift_alert ? '开' : '关', '出口 IP 变了，立刻告诉你'),
    ].join('')) +
    group('常驻', [
      autostartRow(S && S.autostart),
      row('托盘', '右键图标退出', '无窗口模式：没有控制台，也没有任务栏按钮'),
      // macOS 没有托盘、打包后也没有控制台：界面上必须留一个出口，否则只能任务管理器
      row('退出', '<button class="btn ghost" data-act="quit">退出 Moor</button>', '内核会一起停掉'),
    ].join('')) +

    group('关于', [
      updateRow(S && S.update),
      row('数据', '全部在本机 <span class="v dim">data/</span>'),
      row('遥测', '零'),
    ].join('')) +
    '<div class="foot"><a href="https://github.com/ayuanjc/moor">源码</a>' +
      '<a href="https://github.com/ayuanjc/moor/blob/main/PRIVACY.md">隐私</a><span>MIT</span></div>' +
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
    const fb = (sheet.fallbacks !== undefined ? sheet.fallbacks
      : ((S && S.sub && S.sub.fallbacks) || []).join('\n'));
    return '<h3>导入订阅</h3><p>粘机场给你的订阅链接。Moor 只在本机保存它，不会上传。</p>' +
      '<p class="hint" style="margin:2px 2px 9px">链接在哪：Clash Verge / v2rayN 里「订阅」→ 右键这一条 → 复制链接。粘单个节点（ss:// vmess:// 之类）多半认不出。</p>' +
      '<input class="field" id="subUrl" placeholder="https://…" value="' + esc(sheet.text || (S && S.sub && S.sub.url) || '') + '">' +
      '<p class="hint" style="margin:14px 2px 7px">备用订阅（可选）—— 主链接拉不动时依次顶上，每行一条</p>' +
      '<textarea class="field" id="subFallbacks" rows="3" placeholder="https://…">' + esc(fb) + '</textarea>' +
      '<div class="acts" style="margin-top:18px"><button class="btn" data-act="do-import">' +
      (busy ? '<span class="spin"></span>' : '导入') + '</button>' +
      '<button class="btn ghost" data-act="close-sheet">取消</button></div>';
  }
  if (sheet.kind === 'lockpick') {
    const floor = ((S && S.settings) || {}).purity_floor || 60;
    const best = idealExit();
    const sc = (g) => { const v = (g.purity || {}).score; return v == null ? null : v; };
    const pools = ((S && S.pools) || []).slice(0, 40);
    return '<h3>锁定到哪个出口</h3>' +
      '<p>锁住之后换节点也走同一个 IP。别挑只有单个节点的出口 —— 掉线就等于换 IP。</p>' +
      '<div class="lockList">' + pools.map((g) => {
        const s = sc(g);
        return '<button class="lockItem" data-act="lock-pick" data-ip="' + esc(g.ip) + '">' +
          '<b class="mono">' + esc(g.ip) + (isV6(g.ip) ? ' <span class="v6tag">v6</span>' : '') + '</b>' +
          '<span class="dim">' + esc(locText(g.loc) || '未知地区') + '</span>' +
          '<span class="dim">' + (g.count || 1) + ' 个节点</span>' +
          '<span class="' + (s == null ? 'dim' : (s < floor ? 'hot' : 'ok')) + '">' +
            (s == null ? '未测纯净度' : s + ' 分') + '</span>' +
          (isV6(g.ip) ? '<span class="tagNo">不建议</span>'
            : (best && best === g.ip ? '<span class="tagRec">推荐</span>' : '')) +
        '</button>';
      }).join('') + '</div>' +
      '<div class="acts" style="margin-top:16px">' +
        '<button class="btn ghost" data-act="lock-hero">就锁当前出口 ' + esc((S.exit || {}).ip || '') + '</button>' +
        '<button class="btn ghost" data-act="close-sheet">取消</button>' +
      '</div>';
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
  // openSheet() 不走 render()，这里自己补一遍英文
  if (LANG === 'en' && window.MOOR_I18N) window.MOOR_I18N.translateDom(s, 'en');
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
let lastKey = '';   // 上一次画的是哪一页：同一页的轮询重绘不该回到顶部、不该重放入场动画
function renderMain() {
  const el = $('#main');
  const key = (S ? 's' : '') + route + '|' + active;
  const same = key === lastKey;
  const keepTop = same ? el.scrollTop : 0;
  // 分锁那两个下拉框：轮询每 4 秒重绘一次，不记住就会被弹回第一项
  const picks = same ? ['svcPick', 'ipPick'].map((i) => [i, ($('#' + i) || {}).value]) : [];
  let h;
  if (!S) h = viewLoading();
  else if (route === 'detail') h = viewDetail(active);
  else if (route === 'exits') h = viewExits();
  else if (route === 'check') h = viewCheck();
  else if (route === 'settings') h = viewSettings();
  else h = viewAccounts();
  el.innerHTML = h;
  if (same && el.firstElementChild) el.firstElementChild.classList.add('still');
  picks.forEach(([i, v]) => { const s = $('#' + i); if (s && v) s.value = v; });
  el.scrollTop = keepTop;
  lastKey = key;
  if (sample && !document.getElementById('sampleTag')) {
    const t = document.createElement('div');
    t.id = 'sampleTag'; t.className = 'toast on';
    t.style.cssText = 'bottom:30px;left:auto;right:26px;transform:none;opacity:.72;font-size:11.5px;padding:7px 12px';
    t.textContent = '样例数据 · 后端没连上';
    document.body.appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; }, 3200);
  }
}
function render() {
  const ver = $('#ver');
  if (ver) ver.textContent = 'v' + ((S && S.version) || '');
  renderNav(); renderGuard(); renderMain(); renderSheet();
  // 英文界面在最后一步整句替换：中文原文仍是唯一的事实来源（见 ui/i18n.js）
  if (LANG === 'en' && window.MOOR_I18N) window.MOOR_I18N.translateDom(document.body, 'en');
}

/* ── 动作 ─────────────────────────────────────────── */
function go(r) { route = r; if (r !== 'detail') active = ''; render(); }
function findProfile(id) { return ((S && S.profiles) || []).find((p) => p.id === id); }

/* 锁 IP 是新手最容易「锁错」的一步：以前只能锁「此刻恰好选中的那个节点」，
   没人知道它是哪个国家。现在先列出画像里的出口，标上地区、纯净度和备用节点数。 */
function doLock(id) {
  const p = findProfile(id); if (!p) return;
  const pools = (S && S.pools) || [];
  if (!(S.exit && S.exit.ip)) { toast('还不知道当前出口 —— 先测一遍出口画像'); return; }
  if (!pools.length) { act(() => post('/api/lock', { id }), '已锁定到 ' + S.exit.ip); return; }
  openSheet({ kind: 'lockpick', id });
}
function idealExit() {
  // 推荐不是「分数最高」而是「分数够、还有备份」：单节点出口掉线就等于换 IP
  const floor = ((S && S.settings) || {}).purity_floor || 60;
  const sc = (g) => { const v = (g.purity || {}).score; return v == null ? -1 : v; };
  // IPv6 出口不推荐：很多服务端只认 v4，锁在 v6 上等于把自己从可用列表里删掉
  const ok = ((S && S.pools) || []).filter((g) => (g.count || 0) >= 2 && !isV6(g.ip));
  const good = ok.filter((g) => sc(g) >= floor);
  const list = (good.length ? good : ok).slice().sort((a, b) => sc(b) - sc(a));
  return list[0] ? list[0].ip : '';
}
function doLockPick(ip) {
  const id = sheet && sheet.id; if (!id || !ip) return;
  closeSheet();
  act(() => post('/api/lock', { id, ip }), '已锁定到 ' + ip);
}
function doLockHero() {
  const id = sheet && sheet.id; if (!id) return;
  const ip = (S.exit && S.exit.ip) || '';
  closeSheet();
  act(() => post('/api/lock', { id, ip }), '已锁定到 ' + ip);
}
/* 接入：浏览器会带着这个端口和独立配置目录打开；命令行工具只生成脚本。 */
function doUse(kind, id) {
  id = id || active;
  if (!id) { toast('先打开一个账号'); return; }
  const words = { browser: '正在打开专用窗口…', claude: '脚本已生成…', codex: '脚本已生成…' };
  // 后端知道脚本真的落在哪（warning 里带完整路径）：直接用它的原话，
  // 以前固定文案一盖，「脚本已生成」但用户永远看不到路径。
  act(() => post('/api/access', { id, kind }),
      (j) => (j && (j.warning || j.error)) || words[kind] || '好了');
}
function doUnlock(id) {
  const p = findProfile(id); if (!p) return;
  openSheet({ kind: 'confirm', id, danger: true, ok: '解锁',
    title: '解锁 ' + (p.name || p.id),
    text: '解锁之后换节点就会换 IP。服务端会看到一个新的出口。' });
}
function doLockSvc(id) {
  const s = $('#svcPick'), i = $('#ipPick');
  const service = (s && s.value) || '';
  const ip = (i && i.value) || '';
  if (!service || !ip) { toast('先选服务和出口'); return; }
  const p = findProfile(id) || {};
  if (p.locked_ip && ip === p.locked_ip) {
    toast('这个 IP 就是主出口 —— 分锁要挑一个不同的出口');
    return;
  }
  const label = (SERVICES[service] || {}).label || service;
  act(() => post('/api/lock', { id, ip, service }), label + ' 已锁到 ' + ip);
}
function doUnlockSvc(id, service) {
  const label = (SERVICES[service] || {}).label || service;
  act(() => post('/api/unlock', { id, service, why: '用户解除分锁' }), label + ' 已改回主出口');
}
/* 点按钮不该只是「失败了」：缺订阅就带你去导入，内核没起就先把它拉起来。 */
function doBuild() {
  const m = (S && S.exitmap) || {};
  if (m.building) { toast('画像正在重建 —— 等这一轮跑完再点'); return; }
  if (!((S && S.sub && S.sub.nodes) || 0)) {
    toast('先导入一条订阅 —— 没有节点就没法测绘');
    go('settings');
    return;
  }
  const start = () => act(() => post('/api/build'), '开始测绘出口…');
  if (!(S && S.kernel && S.kernel.running)) {
    toast('内核没启动，先启动内核再测绘');
    act(() => post('/api/kernel', { on: true }).then(() => setTimeout(start, 1500)), '正在启动内核…');
    return;
  }
  start();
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
/* 只测一个出口：详情页点「测一下」。force 让它真的去问一次，不吃 24 小时缓存。 */
function doUpdate(what) {
  if (what === 'apply') {
    act(() => post('/api/update', { action: 'apply' }), '开始下载更新包…');
    return;
  }
  act(() => post('/api/update', { action: 'check', force: true }), '正在检查更新…');
}
function doUpdateOpen() {
  const u = (S && S.update) || {};
  const url = u.page || 'https://github.com/ayuanjc/moor/releases/latest';
  window.open(url, '_blank', 'noopener');
  toast('下载页已打开');
}

function doPurityOne(ip) {
  const pu = (S && S.purity) || {};
  if (!ip) return;
  if (pu.measuring) { toast('纯净度正在测 —— 等这一轮跑完'); return; }
  act(() => post('/api/purity', { ip: ip, force: true }), '这个出口测完了');
}
function doPurity() {
  const pu = (S && S.purity) || {};
  const m = (S && S.exitmap) || {};
  if (pu.measuring) { toast('正在量纯净度 —— 等这一轮跑完'); return; }
  if (!m.exits) {
    toast(m.building ? '画像还在测绘，等它出来再测纯净度' : '先重建出口画像 —— 没有出口就没有可评分的目标');
    if (!m.building) go('exits');
    return;
  }
  act(() => post('/api/purity'), '开始测出口纯净度…');
}
/* 退出之后服务就没了，轮询会一直失败。所以先把页面换成一句话，
   并把 quitting 立起来 —— 不然 4 秒后 load() 会把整页重绘回旧数据。 */
function doQuit() {
  if (busy) return;
  const ask = LANG === 'en' ? 'Quit Moor? The kernel stops and this page disconnects.'
                            : '退出 Moor？内核会停，界面会断开。';
  if (!window.confirm(ask)) return;
  quitting = true;
  clearTimeout(timer);
  post('/api/quit').catch(() => {});
  document.body.innerHTML = '<div class="bye"><b>Moor 已退出</b>' +
    '<span>内核已停，可以关掉这个标签页。要重新用就再打开 Moor。</span></div>';
}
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
    view = v;
    post('/api/view', { view: v }).catch(() => {});
    // 在详情页里换视图：直接回列表，不然「切了没反应」—— 列表才是视图的样子
    if (route === 'detail') go('accounts'); else render();
  }
  else if (a === 'theme') {
    const v = el.getAttribute('data-v') || 'auto';
    applyTheme(v);
    // 先改手上的那份再重绘：不然分段控件要等后端回包才跟上手指（最多 4 秒）
    if (S && S.settings) S.settings.theme = v;
    render();
    post('/api/theme', { theme: v }).then(() => render()).catch(() => load());
  }
  else if (a === 'lang') {
    const v = el.getAttribute('data-v') || 'auto';
    applyLang(v);
    if (S && S.settings) S.settings.lang = v;
    render();
    post('/api/lang', { lang: v }).then(() => render()).catch(() => load());
  }
  else if (a === 'lock')   doLock(id);
  else if (a === 'unlock') doUnlock(id);
  else if (a === 'lock-svc')   doLockSvc(id);
  else if (a === 'unlock-svc') doUnlockSvc(id, el.getAttribute('data-svc') || '');
  else if (a === 'build')  doBuild();
  else if (a === 'kernel') act(() => post('/api/kernel', { on: true }), '内核已启动');
  else if (a === 'go-exits') go('exits');
  else if (a === 'new')    doNew();
  else if (a === 'del')    doDel(id);
  else if (a === 'consist') doConsist(id || active);
  else if (a === 'purity')  doPurity();
  else if (a === 'purity-one') doPurityOne(el.getAttribute('data-ip') || '');
  else if (a === 'update-check' || a === 'update-apply') doUpdate(a === 'update-apply' ? 'apply' : 'check');
  else if (a === 'update-open') doUpdateOpen();
  else if (a === 'lock-pick') doLockPick(el.getAttribute('data-ip') || '');
  else if (a === 'lock-hero') doLockHero();
  else if (a === 'use')     doUse(el.getAttribute('data-kind') || 'browser', el.getAttribute('data-id') || '');
  else if (a === 'reveal')  act(() => post('/api/reveal', {}), (j) => (j && j.warning) || '已打开脚本目录');
  else if (a === 'quit')    doQuit();
  else if (a === 'leak')    doLeak();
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
    // 换订阅会把旧画像作废：出口池是按旧节点测的，系泊的 IP 未必还在新订阅里。
    // 这是不可逆的（旧画像只能重测），所以先拦一次。
    const old = (S && S.exitmap) || {};
    if (old.exists) {
      const locked = ((S && S.profiles) || []).filter((p) => p.locked_ip).length;
      if (!window.confirm('换订阅之后旧画像会失真：现在的 ' + (old.exits || 0) + ' 个出口是按旧节点测的，' +
        '换完要重测一遍。' + (locked ? '\n' + locked + ' 个已系泊的账号可能找不到原来的出口 IP。' : '') +
        '\n\n继续导入？')) return;
    }
    const fbEl = $('#subFallbacks');
    const fallbacks = ((fbEl && fbEl.value) || '').split('\n').map((s) => s.trim()).filter(Boolean);
    busy = true; renderSheet();
    post('/api/sub', { url, fallbacks })
      .then((j) => {
        busy = false; closeSheet(); render();
        const s = (j.state && j.state.sub) || {};
        const n = (s.nodes || '') + ' 个节点';
        toast(s.fallback_used ? '主订阅不通，已用备用 · ' + n : '已导入 ' + n);
      })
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
    else if (k === 'autostart') {
      const on = !(S && S.autostart && S.autostart.enabled);
      act(() => post('/api/autostart', { on }), on ? '下次开机会自动启动' : '已取消开机自启');
    }
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && sheet) closeSheet();
  // 备用订阅是多行文本框：回车是换行，不是提交
  if (e.key === 'Enter' && sheet && !(e.target && e.target.tagName === 'TEXTAREA')) {
    if (sheet.kind === 'new') { const b = $('[data-act="create"]'); if (b) b.click(); }
    if (sheet.kind === 'import') { const b = $('[data-act="do-import"]'); if (b) b.click(); }
  }
});

/* ── 轮询 ─────────────────────────────────────────── */
async function load() {
  if (quitting) return;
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
  // 外观以服务端为准（localStorage 那份只负责第一帧不闪白）
  if (S && S.settings && S.settings.theme) applyTheme(S.settings.theme);
  applyLang((S && S.settings && S.settings.lang) || 'auto');
  // 弹层开着、或者下拉框正展开时别重绘主区：会把正在输入/选择的内容抹掉
  const focusTag = (document.activeElement && document.activeElement.tagName) || '';
  if (sheet || focusTag === 'SELECT') { renderNav(); renderGuard(); } else render();
  const building = !!(S && S.exitmap && S.exitmap.building);
  const every = building ? 1500 : 4000;
  clearTimeout(timer);
  timer = setTimeout(load, every);
}
load();
