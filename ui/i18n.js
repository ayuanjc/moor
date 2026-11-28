/* Moor 的界面字典。
 *
 * 为什么是「按整句查表」而不是给每个模板插 key：界面是 900 行无框架的字符串拼接，
 * 逐处插 key 会把模板改得没法读，而且插漏一处就是半句中文。这里在 render() 末尾
 * 把渲染好的文本节点整句换成英文 —— 中文原文仍然是唯一的事实来源，英文只是层壳。
 *
 * 代价写在明处：新增文案如果忘了加进字典，英文界面里就会露出中文。
 * MOOR_I18N.en 的键就是这件事的清单，`tools/i18n_lint.py` 会检查界面源码里出现过的中文
 * 是否都在字典或规则里（见 docs/交接说明.md 6.12）。
 */
(function (global) {
  'use strict';

  var EN = {
    "账号": "Accounts",
  "纯净度": "Purity",
  "共用": "Shared",
  "服务": "Service",
  "池": "Pool",
  "端口": "Port",
  "漂移": "Drift",
  "语言": "Language",
  "界面文字，数据不动": "interface text only, data untouched",
  "Clash YAML、base64、分享链接都认": "Clash YAML, base64 and share links all work",
  "WebRTC / 时区 / 语言 / 硬件 / Canvas / GPU": "WebRTC / timezone / language / hardware / Canvas / GPU",
    "出口": "Exits",
    "设置": "Settings",
    "守护": "Guard",
    "换节点只换同一出口": "only switch within the same exit",
    "简单": "Simple",
    "专业": "Pro",
    "可用": "available",
    "挑战": "challenge",
    "地区受限": "region blocked",
    "被限速": "rate limited",
    "TLS 被拦": "TLS blocked",
    "连不上": "unreachable",
    "新建账号": "New account",
    "重建出口画像": "Rebuild exit map",
    "重建画像": "Rebuild map",
    "样例数据 · 后端没连上": "Sample data · backend offline",
    "测纯净度": "Measure purity",
    "不同出口": "Distinct exits",
    "节点已测": "nodes probed",
    "IPv6 出口": "IPv6 exits",
    "平均纯净度": "Avg purity",
    "低于门槛": "Below floor",
    "测绘时间": "Mapped",
      "未测": "not measured",
    "测绘时 Moor 独占内核，期间不要切节点。": "Mapping takes the kernel for itself — don't switch nodes while it runs.",
    "IPv6 出口不进 AI 池，地址族变化等同于换国家。": "IPv6 exits never enter an AI pool: a family change is a country change.",
    "纯净度来自 ip.net.coffee，直连查，缓存 24 小时。": "Purity comes from ip.net.coffee, queried directly, cached for 24 h.",
    "只有一个原则：能不碰就不碰。": "One rule only: touch nothing you don't have to.",
    "外观": "Appearance",
    "界面": "Interface",
    "当前出口": "Current exit",
    "内核运行中": "Kernel running",
    "内核未启动": "Kernel stopped",
    "下次巡检": "Next check",
    "给另一个 AI 账号系一条缆绳": "Moor another AI account",
    "创建": "Create",
    "新账号": "New account",
    "导入订阅": "Import subscription",
    "一个账号系一条缆绳。先选它用哪个 AI 服务。": "One account, one mooring line. First pick which AI service it is for.",
    "名字，比如 Claude 主号": "Name, e.g. Claude main",
    "粘机场给你的订阅链接。Moor 只在本机保存它，不会上传。": "Paste the subscription link from your provider. Moor keeps it on this machine only and never uploads it.",
    "备用订阅（可选）—— 主链接拉不动时依次顶上，每行一条": "Fallback subscriptions (optional) — tried in order when the main link fails, one per line",
    "只删这个账号的系泊记录与端口，订阅和节点都不动。": "Removes only this account's mooring and port. Subscription and nodes stay untouched.",
    "解锁之后换节点就会换 IP。服务端会看到一个新的出口。": "Once unlocked, switching nodes changes the IP. The service will see a new exit.",
    "「自动」跟着系统走": "“Auto” follows your system",
    "自动": "Auto",
    "浅色": "Light",
    "深色": "Dark",
    "订阅": "Subscription",
    "节点": "Nodes",
    "导入": "Import",
    "导入 / 更换": "Import / replace",
    "备用订阅": "Fallback subscriptions",
    "主订阅拉不动时按顺序顶上": "tried in order when the primary fails",
    "没有": "none",
    "出口画像": "Exit map",
    "内核": "Kernel",
    "未启动": "not running",
    "启动中": "starting",
    "出口锁定": "Exit anchoring",
    "换节点时只允许换同一出口的节点": "switching nodes stays inside the same exit",
    "巡检间隔": "Check interval",
    "发现漂移的检查周期": "how often drift is looked for",
    "出口信誉门槛": "Exit purity floor",
    "漂移提醒": "Drift alerts",
    "出口 IP 变了，立刻告诉你": "tell me the moment the exit IP changes",
    "开": "On",
    "关": "Off",
    "关着": "Off",
    "常驻": "Startup",
    "开机自启": "Launch at login",
    "关着 —— 想用的时候自己双击": "Off — start it yourself when you need it",
    "托盘": "Tray",
    "右键图标退出": "right-click the icon to quit",
    "无窗口模式：没有控制台，也没有任务栏按钮": "windowless: no console, no taskbar button",
    "浏览器自检": "Browser self-check",
    "查一遍": "Run check",
    "自检": "Self-check",
    "只在浏览器里跑，不上传任何东西": "runs entirely in your browser, uploads nothing",
    "要看什么": "What it looks at",
    "这些都是 Moor 改不了、但服务端会看的": "things Moor can't change but servers can read",
    "边界": "Limits",
    "软件管网络出口，管不到浏览器": "Moor owns the network exit, not the browser",
    "细节见仓库 docs/浏览器自检与指纹边界.md": "details in docs/浏览器自检与指纹边界.md",
    "关于": "About",
    "版本": "Version",
    "数据": "Data",
    "全部在本机": "all on this machine",
    "遥测": "Telemetry",
    "零": "none",
    "源码": "Source",
    "隐私": "Privacy",
    "系泊出口": "Anchored exit",
    "同出口节点": "same-exit nodes",
    "天漂移": "-day drift",
    "锁定地址": "Locked address",
    "服务端认的是 IP，不是节点名": "servers key on the IP, not the node name",
    "出口纯净度": "Exit purity",
    "低于门槛的出口不进 AI 池": "exits below the floor stay out of the AI pools",
    "极洁净": "excellent",
    "良好": "good",
    "一般": "fair",
    "较差": "poor",
    "地区": "Region",
    "绑定节点": "Bound node",
    "服务分锁": "Per-service locks",
    "这个服务的域名走这个出口，其余流量仍走主出口": "this service's domains take this exit; everything else stays on the main one",
    "解除": "Unlock",
    "加一条": "Add one",
    "锁住": "Lock",
    "同一个本地端口，按域名拆到不同出口": "one local port, split by domain into different exits",
    "入口": "Endpoint",
    "本地端口": "Local port",
    "把工具的 HTTPS_PROXY 指向它，流量就走这个出口": "point the tool's HTTPS_PROXY here and its traffic takes this exit",
    "复制": "Copy",
    "可用性": "Availability",
    "探针不带任何凭据": "probes carry no credentials",
    "环境": "Environment",
    "建议": "Suggested",
    "处理": "Apply",
    "没问题": "all good",
    "上游是官方域名": "upstream is the official domain",
    "解锁": "Unlock",
    "删除": "Delete",
    "取消": "Cancel",
    "确认": "Confirm",
    "更换": "Replace",
    "保存": "Save",
    "退出": "Quit",
    "已评分": "scored",
    "个低于": "below",
    "个未评分": "unscored",
    "个账号": "accounts",
    "个已系泊": "anchored",
    "可换": "switchable",
    "个节点": "nodes",
    "分锁": "per-service locks",
    "个服务": "services",
    "次": "times",
    "天": "days",
    "小时前": "h ago",
    "分钟前": "min ago",
    "刚刚": "just now",
    "天前": "d ago",
    "建于": "built",
    "分": "pts",
    "个不同出口": "distinct exits",
    "退出 Moor": "Quit Moor",
    "内核会一起停掉": "the kernel stops with it",
    "Moor 已退出": "Moor has quit",
    "内核已停，可以关掉这个标签页。要重新用就再打开 Moor。":
      "The kernel is stopped, so you can close this tab. Open Moor again to start over."
  };

  // 动态句子：数字/名字在句子里，整句查不到表，用规则。
  var RULES_EN = [
    [new RegExp("^刚刚$"), "just now"],
    [new RegExp("^(\\d+) 秒前$"), "$1 s ago"],
    [new RegExp("^(\\d+) 分钟前$"), "$1 min ago"],
    [new RegExp("^(\\d+) 小时前$"), "$1 h ago"],
    [new RegExp("^(\\d+) 天前$"), "$1 d ago"],
    [new RegExp("^识别方式 (.+)$"), "User-Agent $1"],
    [new RegExp("^(\\d+) 个账号 · (\\d+) 个已系泊$"), "$1 account(s) · $2 anchored"],
    [new RegExp("^可换 (\\d+) 个节点$"), "$1 switchable nodes"],
    [new RegExp("^漂移 (\\d+) 次 / (\\d+) 天$"), "$1 drift(s) / $2 d"],
    [new RegExp("^分锁 (\\d+) 个服务$"), "$1 per-service lock(s)"],
    [new RegExp("^(\\d+) 个不同出口 · (\\d+) 个节点已测$"), "$1 distinct exits · $2 nodes probed"],
    [new RegExp("^(\\d+) 个节点$"), "$1 nodes"],
    [new RegExp("^(\\d+) 个$"), "$1"],
    [new RegExp("^(\\d+) 分钟$"), "$1 min"],
    [new RegExp("^(\\d+) 分钟后$"), "in $1 min"],
    [new RegExp("^删除 (.+)$"), "Delete $1"],
    [new RegExp("^解锁 (.+)$"), "Unlock $1"],
    [new RegExp("^(\\d+) 秒后$"), "in $1 s"],
    [new RegExp("^(\\d+) 分$"), "$1 pts"],
    [new RegExp("^(\\d+) 天漂移$"), "drift ($1 d)"],
    [new RegExp("^(\\d+) (极洁净|良好|一般|较差)$"), "$1 $2"],
    [new RegExp("^已评分 (\\d+)/(\\d+) · (\\d+) 个低于 (\\d+) 分 · (\\d+) 个未评分$"), "scored $1/$2 · $3 below $4 · $5 unscored"],
    [new RegExp("^(.+) · (\\d+) 节点$"), "$1 · $2 nodes"],
    [new RegExp("^(.+) 等$"), "$1 et al."],
    [new RegExp("^系统时区与出口国差 (\\d+) 小时$"), "system timezone is $1 h off the exit country"],
    [new RegExp("^(.+) · (可用|挑战|地区受限|被限速|TLS 被拦|连不上)$"), "$1 · $2"],
  ];

  // 这些不该被当成「文案」：品牌名、协议名、文件名、服务名、纯数据。
  var KEEP = ['Moor', 'Clash', 'WebRTC', 'Canvas', 'GPU', 'IPv6', 'IP', 'YAML', 'base64',
    'HTTPS_PROXY', 'Claude', 'ChatGPT', 'Gemini', 'Grok', 'Perplexity', 'Cursor', 'MIT',
    'mihomo', 'ip.net.coffee', 'app.log', 'docs/浏览器自检与指纹边界.md'];

  function once(text) {
    if (Object.prototype.hasOwnProperty.call(EN, text)) return EN[text];
    for (var i = 0; i < RULES_EN.length; i++) {
      if (RULES_EN[i][0].test(text)) return text.replace(RULES_EN[i][0], RULES_EN[i][1]);
    }
    return text;
  }

  // 一句话里常套着另一句话（「建于 2 小时前」「Claude · 可用」），所以翻不干净时要拆开再翻：
  // 前缀是壳，后半句才是要翻的东西。
  function translate(text, lang) {
    if (lang !== 'en' || !text) return text;
    var out = once(text);
    if (out !== text) return out;
    // 表格里常把状态塞成一个小尾巴（<span>· 可用</span>），点也是壳
    var tail = /^· (.+)$/.exec(text);
    if (tail) return '· ' + translate(tail[1], lang);
    var built = /^建于 (.+)$/.exec(text);
    if (built) return 'built ' + translate(built[1], lang);
    if (text.indexOf(' · ') > 0) {
      var parts = text.split(' · ');
      var mapped = parts.map(function (p) { return once(p.trim()); });
      if (mapped.join(' · ') !== text) return mapped.join(' · ');
    }
    return text;
  }

  // 把 root 里所有文本节点与三个常见属性翻一遍。整句匹配，所以不会出现半句。
  function translateDom(root, lang) {
    if (lang !== 'en' || !root) return;
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var jobs = [], node;
    while ((node = walker.nextNode())) {
      var host = node.parentElement;
      if (!host || /^(SCRIPT|STYLE)$/.test(host.tagName)) continue;
      var raw = node.nodeValue, key = raw.trim();
      if (!key) continue;
      var out = translate(key, lang);
      if (out !== key) jobs.push([node, raw.replace(key, out)]);
    }
    for (var i = 0; i < jobs.length; i++) jobs[i][0].nodeValue = jobs[i][1];
    var marked = root.querySelectorAll('[placeholder],[title],[aria-label]');
    for (var j = 0; j < marked.length; j++) {
      ['placeholder', 'title', 'aria-label'].forEach(function (a) {
        var v = marked[j].getAttribute(a);
        if (!v) return;
        var t = translate(v.trim(), lang);
        if (t !== v.trim()) marked[j].setAttribute(a, t);
      });
    }
  }

  global.MOOR_I18N = { en: EN, rules: RULES_EN, keep: KEEP, translate: translate, translateDom: translateDom };
})(window);
