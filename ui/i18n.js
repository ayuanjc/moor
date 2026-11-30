/* Moor 的界面字典。
 *
 * 为什么是「按整句查表」而不是给每个模板插 key：界面是 900 行无框架的字符串拼接，
 * 逐处插 key 会把模板改得没法读，而且插漏一处就是半句中文。这里在 render() 末尾
 * 把渲染好的文本节点整句换成英文 —— 中文原文仍然是唯一的事实来源，英文只是层壳。
 *
 * 代价写在明处：新增文案如果忘了加进字典，英文界面里就会露出中文。
 * MOOR_I18N.en 的键就是这件事的清单；`tests/test_lang.py` 会解析这份字典并检查
 * 一批必翻的词是否在册（见 docs/交接说明.md 6.12）。覆盖率目前靠人工量：切 en 后
 * 逐页看残留，剩下的中文只应该是账号名、节点名、语言名和文件名。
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
  "漂移记录": "Drift history",
  "30 天": "30 days",
  "一次都没有": "never",
  "还没有历史": "no history yet",
  "解除分锁": "service lock cleared",
  "最近一次": "Latest",
  "还没有记录 —— 出口没变过": "no records yet — the exit never changed",
  "更早的": "Older",
  "每根柱子是一天：越高说明那天漂得越多，悬停看具体哪天": "one bar per day — taller means more drifts that day; hover for the date",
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
    "浏览器侧": "Browser side",
    "谁管什么": "Who owns what",
    "Moor 管": "Moor owns",
    "Moor 不管": "Moor does not own",
    "网络出口 —— 出口 IP、同一出口内的节点热切、漂移告警": "The network exit — exit IP, hot-swapping inside one exit, drift alerts",
    "浏览器指纹 —— 时区 / 语言 / UA / Canvas / GPU 由系统与浏览器决定": "Browser fingerprint — timezone / language / UA / Canvas / GPU are decided by the OS and the browser",
    "哪些能自己修、哪些越修越可疑": "what you can fix yourself, and what only gets more suspicious when you try",
    "还没查过 —— 点「查一遍」，十几项全在本机算，不上传。": "Not run yet — press “Run check”; everything is computed locally and never uploaded.",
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
    "测一下": "Test this",
  "锁定 IP": "Lock IP",
  "锁定到哪个出口": "Lock to which exit",
  "锁住之后换节点也走同一个 IP。别挑只有单个节点的出口 —— 掉线就等于换 IP。":
    "After locking, switching nodes keeps the same IP. Avoid single-node exits — a dropout means a new IP.",
  "未知地区": "Unknown region",
  "未测纯净度": "Purity untested",
  "推荐": "Suggested",
  "就锁当前出口": "Use the current exit",
  "链接在哪：Clash Verge / v2rayN 里「订阅」→ 右键这一条 → 复制链接。粘单个节点（ss:// vmess:// 之类）多半认不出。":
    "Where to find it: in Clash Verge / v2rayN, open Subscriptions → right-click the entry → Copy link. Pasting a single node (ss://, vmess://) usually won't parse.",
  "测一遍所有节点": "Test every node",
  "接入": "Connect it",
  "一键开一个专用浏览器窗口，或生成启动脚本给 Claude Code 用。":
    "Open a dedicated browser window in one click, or generate a launcher for Claude Code.",
  "怎么用": "How to use",
  "浏览器": "Browser",
  "出口锁好了，但端口上还没有流量 —— 用下面「怎么用」把它接上":
    "The exit is locked but no traffic has arrived — connect it with “How to use” below",
  "端口上的流量": "Traffic on the port",
  "还没检测到流量 —— 用下面任一方式接上": "No traffic yet — connect with one of the options below",
  "这条是「真的在用」的证据；锁好出口只说明配置就绪":
    "This is the proof it is actually in use; a locked exit only means the config is ready",
  "浏览器或工具连上这个口，流量才真的走这个出口":
    "Traffic only takes this exit once a browser or tool connects to the port",
  "打开专用窗口": "Open dedicated window",
  "独立配置目录，不碰你日常那个浏览器": "Its own profile — your everyday browser is untouched",
  "Chrome / Edge 会带着这个端口和一个独立用户目录打开":
    "Chrome / Edge opens with this port and a separate user-data dir",
  "生成启动脚本": "Generate launcher",
  "脚本里写好了 HTTPS_PROXY 与时区，先跑它再启动 claude":
    "The script sets HTTPS_PROXY and the timezone; run it first, then start claude",
  "同上，脚本按这个账号的出口时区写好": "Same, with the timezone of this account's exit",
  "系统时区": "System timezone",
  "与出口国一致": "matches the exit country",
  "对齐": "Align",
  "浏览器窗口的时区取自系统，站点用一行 JS 就读到 —— 对齐后整机切到出口国，用完能还原":
    "The browser takes its timezone from the OS and one line of JS reads it — aligning switches the whole machine, and you can revert it",
  "浏览器与脚本看到的时间都对得上": "Browser and scripts see the same clock",
  "先锁定 IP": "Lock an IP first",
  "正在打开专用窗口…": "Opening the dedicated window…",
  "脚本已生成…": "Launcher generated…",
  "出口锁好了，但端口上还没有流量 —— 用「怎么用」把它接上":
    "Exit locked, but no traffic yet — connect it with “How to use”",
  "脚本在哪": "Where the scripts are",
  "打开文件夹": "Open folder",
  "生成的 .cmd / .sh 都在这里；文件名用账号 id，改名不会丢":
    "Generated .cmd / .sh files live here; names follow the account id, so renaming is safe",
  "不建议": "Not advised",
  "已打开脚本目录": "Opened the script folder",
  "一分钟内": "within a minute",
  "下面「漂移记录」里有每一次的时间和当时走的节点":
    "The drift history below lists each time and the node in use then",
  "要看分项就往下翻，或者切到「专业」": "Scroll down for the breakdown, or switch to Pro",

    "判定依据": "Why this score",
    "还没有评分数据": "No purity data yet",
    "详细地址还没查到 —— 点下面「测一下」": "No address detail yet — press Test this",
    "这个出口不在画像里": "This exit is not in the map",
    "IP 是服务端认的，下面那行是它的实际落地": "Servers see the IP; the line below is where it lands",
    "编号是 ISO 国家码，名字是给人看的": "The code is ISO; the name is for humans",
    "低于门槛的出口不进 AI 池；「测一下」只查这个出口": "Exits below the floor stay out of the AI pool; Test this checks only this exit",
    "数据源给的标记：机房、代理、住宅、落地国不一致等": "Flags from the data source: datacenter, proxy, residential, country mismatch",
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
    "检查更新": "Check for updates",
    "下载并更新": "Download and update",
    "去下载": "Download",
    "检查中": "Checking",
    "问一句 GitHub，几秒就知道": "One request to GitHub — a couple of seconds",
    "还没查过": "Not checked yet",
    "开始下载更新包…": "Downloading the update…",
    "正在检查更新…": "Checking for updates…",
    "下载页已打开": "Download page opened",
    "内核会一起停掉": "the kernel stops with it",
    "Moor 已退出": "Moor has quit",
    "内核已停，可以关掉这个标签页。要重新用就再打开 Moor。":
      "The kernel is stopped, so you can close this tab. Open Moor again to start over.",

    "正在测绘出口": "Mapping exits",
    "正在量出口纯净度": "Measuring exit purity",
    "直连查，不占内核，可以继续用": "direct lookup, not using the kernel, keep using the app",
    "剩余时间还在估": "estimating time left",
    "收尾中": "finishing up",
    "测绘中": "Mapping",
    "测量中": "Measuring",
    "测纯净度": "Measure purity",
    "还没有节点 —— 先去设置里导入一条订阅，才有东西可测。":
      "No nodes yet — import a subscription in Settings first.",
    "画像正在重建 —— 等这一轮跑完再点": "The exit map is rebuilding — wait for this round",
    "先导入一条订阅 —— 没有节点就没法测绘":
      "Import a subscription first — there is nothing to map without nodes",
    "内核没启动，先启动内核再测绘": "The kernel is not running; starting it before mapping",
    "正在启动内核…": "Starting the kernel…",
    "正在量纯净度 —— 等这一轮跑完":
      "Purity is being measured — wait for this round",
    "画像还在测绘，等它出来再测纯净度":
      "The exit map is still being built; measure purity after it finishes",
    "先重建出口画像 —— 没有出口就没有可评分的目标":
      "Rebuild the exit map first — there are no exits to score",
    "这个 IP 就是主出口 —— 分锁要挑一个不同的出口":
      "That IP is the main exit — pick a different one for a per-service lock",
    "开始测绘出口…": "Mapping exits…",
    "开始测出口纯净度…": "Measuring exit purity…",
    "画像正在重建中 —— 等这一轮跑完再点": "The exit map is rebuilding — wait for this round",
    "找不到内核（bin/ 里没有 mihomo）—— 安装包不完整，重新解压一次":
      "mihomo is missing from bin/ — the package is incomplete, unzip it again",
    "内核没起来或没有节点 —— 先导入订阅": "The kernel is down or there are no nodes — import a subscription",
    "内核一直被其它任务占用，稍后重试": "The kernel stays busy with another task; try again later",
    "未知原因": "unknown reason",
    "切换失败": "switching the node failed",
    "下一步": "Next step",
    "简单：只留状态和下一步，技术细节在「专业」里":
      "Simple: status and next step only — details live in Pro",
    "专业：端口、节点池、纯净度、分锁、自洽分项全摊开":
      "Pro: ports, node pools, purity, per-service locks and consistency checks in full",
    "还没有节点 —— 先导入一条订阅": "No nodes yet — import a subscription first",
    "还没测过出口 —— 测一遍才知道谁跟谁同一个 IP":
      "Exits are not mapped yet — one pass shows which nodes share an IP",
    "内核没在跑 —— 不启动它就只是看记录": "The kernel is off — start it, or this is just a record",
    "还没系泊 —— 挑一个出口锁住，之后换节点不换 IP":
      "Not moored yet — lock an exit and node switches keep the IP",
    "门槛把这个池的节点全挡了 —— 这一轮按全放行处理":
      "The purity floor filters out this whole pool — this round lets everything through",
    "这个出口没有同 IP 的备选节点 —— 掉线就等于换 IP":
      "No spare node on this IP — a drop means a new IP",
    "同一出口内换节点看「出口」里的节点池":
      "Swap nodes inside this exit from the pool on the Exits page",
    "画像": "Map", "纯净度均值": "Avg purity", "订阅": "Subscription",
    "测绘时间": "Mapped", "池": "Pool", "分锁": "Locks",
    "状态": "Status", "共用": "Shared"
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
    [new RegExp("^(.+)；浏览器时区跟系统走 —— 点「对齐系统时区」$"),
      "$1; the browser follows the OS timezone — click “Align system timezone”"],
    [new RegExp("^这个 IP 还没测到地区，脚本里的时区按 UTC 写 —— 先跑一遍画像$"),
      "No region measured for this IP yet — the script falls back to UTC; run a profile pass first"],
    [new RegExp("^(.+) · (可用|挑战|地区受限|被限速|TLS 被拦|连不上)$"), "$1 · $2"],

    [new RegExp("^已完成 (\\d+) / (\\d+)$"), "done $1 / $2"],
    [new RegExp("^正在测 (.+)$"), "testing $1"],
    [new RegExp("^已用 (\\d+) 秒$"), "elapsed $1s"],
    [new RegExp("^已用 (\\d+) 分 (\\d+) 秒$"), "elapsed $1m $2s"],
    [new RegExp("^已用 (\\d+) 小时 (\\d+) 分$"), "elapsed $1h $2m"],
    [new RegExp("^已用 (\\d+) 分$"), "elapsed $1m"],
    [new RegExp("^剩余约 (\\d+) 秒$"), "~$1s left"],
    [new RegExp("^剩余约 (\\d+) 分 (\\d+) 秒$"), "~$1m $2s left"],
    [new RegExp("^剩余约 (\\d+) 小时 (\\d+) 分$"), "~$1h $2m left"],
    [new RegExp("^剩余约 (\\d+) 分$"), "~$1m left"],
    [new RegExp("^上次测绘没成功：(.+)$"), "Last build failed: $1"],
    [new RegExp("^刚才有 (\\d+) 条连接$"), "$1 connection(s) just now"],
    [new RegExp("^(\\d+) 个服务走了别的出口 —— 在「专业」里改$"), "$1 service(s) use another exit — change it in Pro"],
    [new RegExp("^就锁当前出口 (.+)$"), "Use current exit $1"],
    [new RegExp("^(\\d+) 个节点$"), "$1 nodes"],
    [new RegExp("^30 天里漂过 (\\d+) 次 —— 点开看是哪几次$"), "$1 drift(s) in 30 days — open to see when"],
    [new RegExp("^一切正常 —— 同一出口里还有 (\\d+) 个节点可以换$"), "All good — $1 more node(s) in this exit"],
    [new RegExp("^(\\d+) 个账号，(\\d+) 个还没系泊$"), "$1 accounts, $2 not moored yet"],
    [new RegExp("^全部已系泊$"), "all moored"],
    [new RegExp("^(\\d+) 个账号，全部已系泊$"), "$1 accounts, all moored"],
    [new RegExp("^(\\d+) 个账号$"), "$1 accounts"],
    [new RegExp("^(\\d+) 个已系泊$"), "$1 moored"],
    [new RegExp("^(\\d+) 个出口$"), "$1 exits"],
    [new RegExp("^门槛挡掉 (\\d+) 个节点$"), "floor dropped $1 nodes"],
    [new RegExp("^(\\d+) 项要处理$"), "$1 item(s) to fix"],
    [new RegExp("^(\\d+) 项不一致$"), "$1 inconsistency(ies)"],
    [new RegExp("^有新版 v(.+?) —— 下完退出 Moor，会自动替换再打开$"), "v$1 is available — quit Moor after the download and it will replace itself"],
    [new RegExp("^有新版 v(.+?) —— 打开下载页，覆盖后重启$"), "v$1 is available — open the download page and replace manually"],
    [new RegExp("^已是最新（线上 v(.+?)）$"), "Up to date (online v$1)"],
    [new RegExp("^上次查于 (.+)$"), "Last checked $1"],
    [new RegExp("^当时走的节点：(.+)$"), "node at the time: $1"],
    [new RegExp("^还有 (\\d+) 条（档案里只留最近 200 条）$"), "$1 more (keeps the latest 200)"],
    [new RegExp("^(\\d+) 次$"), "$1 drift(s)"],
    [new RegExp("^这会儿闲着 —— 上次见到流量是 (.+)$"), "Idle right now — last traffic $1"],
    [new RegExp("^30 天里漂过 (\\d+) 次 —— 看下面的「漂移记录」$"), "$1 drift(s) in 30 days — see the drift history below"],
    [new RegExp("^已打开：(.+)$"), "Opened: $1"],
    [new RegExp("^打不开文件管理器 —— 目录是 (.+)$"), "Cannot open the file manager — the folder is $1"],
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
