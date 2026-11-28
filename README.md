<p align="center"><img src="ui/mark.svg" width="52" alt="Moor"></p>

<h1 align="center">Moor</h1>

<p align="center"><b>一个 AI 账号，一个出口。</b><br>
把每个 AI 账号系在一个固定的公网出口 IP 上——节点可以换，出口不动。</p>

<p align="center">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-1d1d1f">
  <img alt="version" src="https://img.shields.io/badge/version-v0.3.1-0071e3">
  <img alt="target" src="https://img.shields.io/badge/target-Windows%20%7C%20macOS-6e6e73">
  <img alt="telemetry" src="https://img.shields.io/badge/telemetry-none-34c759">
</p>

---

## 摘要

Moor 是一个只管一件事的网络工具：**让同一个 AI 账号每次出网都走同一个 IP**。

它不优化速度，不做分流域名，也不内置机场。它解决的是另一个问题——当你在
Claude、ChatGPT、Gemini 上同时持有多个账号时，每个账号在服务商看来是否始终是
"同一个人、在同一个地方"。

| | |
| --- | --- |
| **输入** | 你自己导入的订阅链接（Clash YAML、分享链接、base64 均可） |
| **测绘** | 逐个节点实测真实出口 IP，把共用同一台落地机的节点聚成一池 |
| **输出** | 每个账号绑定一个出口 IP；换节点只允许在池内换，出池即拒绝 |
| **数据** | 全部保存在本机 `data/`，零遥测 |

当前版本 **v0.3.1**：界面是一个**独立窗口**（WebView2 / WKWebView，不再是浏览器标签）、托盘右键菜单
自绘、托盘常驻（无控制台窗口、第二次双击不起第二个进程）、出口纯净度硬门槛、一个档案按服务分别系泊、
macOS / Linux 可运行；界面补齐暗色与中英文。`GET /api/state` 的字段
只增不改 —— v0.2 的契约没有被破坏，旧数据目录可以直接升上来。

---

## 1. 问题

主流代理客户端的默认策略是"选延迟最低的节点"。这对浏览网页是正确的，对需要长期
登录的账号是有害的：订阅一更新，节点名、落地机、出口 IP 全部重排，同一个账号可能
在几天里从十几个国家出网。

AI 服务商的风控模型不区分"用户换了个节点"和"账号被多人共用"。它只看一件事：
这个账号的登录 IP 历史是否连续。

| 现象 | 真实原因 | Moor 的处理 |
| --- | --- | --- |
| 频繁触发人机验证 | 出口 IP 在短期内跨国家跳变 | 系泊一个 IP，换节点不出池 |
| 模型能力"变笨"、会话被降级 | 账号进入低信任分组 | 保持出口稳定，降低触发条件 |
| 同一订阅的节点速度差异大，越换越乱 | 节点名与落地机并非一一对应 | 按**实测出口 IP**聚类，不按节点名 |
| 换了节点却仍然被判为代理 | 出口地区与系统时区、语言不自洽 | 环境自洽检查（时区 / 语言 / 上游域名） |

核心判断：**可用性不等于稳定性**。节点数量解决的是"通不通"，出口一致性解决的是
"像不像同一个人"。后者才是账号长期可用的前提。

---

## 2. 核心概念

| 术语 | 定义 |
| --- | --- |
| **出口画像**（exit map） | 一次全量测绘的结果：每个节点 → 它真实的公网出口 IP、地区、地址族 |
| **出口池**（pool） | 共用同一个出口 IP 的节点集合。池内换节点，服务端看到的 IP 不变 |
| **系泊**（moor） | 给一个账号锁定一个出口 IP。锁定后跨池切换被拒绝 |
| **漂移**（drift） | 账号实际出网 IP 与锁定值不一致。由服务商侧或节点侧变动造成，不一定可控 |
| **同池热切**（heal） | 当前节点不可用时，自动切到同池的另一个节点，IP 不变 |
| **环境自洽**（consistency） | 出口地区、系统时区、界面语言、上游域名之间不矛盾 |

一个出口池通常被多个节点共享：同一台落地机上跑着多个入口，节点名不同、IP 相同。
这正是"换节点不换 IP"在工程上成立的原因——也是必须实测、不能靠节点名推断的原因。

---

## 3. 工作原理

账号要"看起来是同一个人"，需要连续通过四层门槛。缺任何一层，稳定性都不成立。

| 层 | 检查内容 | 失败表现 |
| --- | --- | --- |
| 1 连通 | 该地区能否访问目标服务 | 握手阶段被重置，表现为 TLS EOF |
| 2 信誉 | 出口 IP 是否被标记为机房 / 代理 / 滥用 | 验证码、限流、直接拒绝 |
| 3 一致性 | 出口 IP 是否与账号历史一致 | IP 跳变触发风控 |
| 4 自洽 | 出口国家与本地环境是否矛盾 | 时区、语言、中转域名暴露 |

一次完整流程：

```
订阅链接
   │  解析（YAML / 分享链接 / base64）
   ▼
节点表 ──► 出口测绘 ──► 出口画像（节点 → IP 的映射）
                              │
                              ▼
账号 ──► 系泊 ──► 绑定出口池 ──► 配置生成（专属分组 + 独立监听端口）
                              │
                              ▼
                       守护循环（周期巡检 / 漂移告警 / 同池热切）
```

工程上的三条硬约束，都来自实测踩坑：

1. **测绘必须独占内核。** 主实例上同时跑着健康验证与测速任务，它们会抢同一个
   selector，导致测绘结果全是假失败（55 个节点 0 个出口）。
2. **空池不生成分组。** 内核遇到引用不存在的策略组会整份配置 fatal，表现为
   "所有节点全挂"。
3. **探针不带任何凭据。** 带 key 去试等于把账号样本送进风控。Moor 只探测公开
   端点，判断"这个出口能不能用"。

---

## 4. 安装与运行

**下载**：[Releases](https://github.com/ayuanjc/moor/releases) 里取 `Moor-0.3.1-win64.zip`（Windows）
或 `Moor-0.3.1-macos-arm64.zip`（macOS / Apple Silicon），解开双击就能用 ——
内核与地理数据都已随包，不需要装 Python。

从源码跑需要 `pip install pyyaml requests pywebview`；没有 pywebview 时界面会退回浏览器，功能一样。

macOS 包没做 Apple 开发者签名：**第一次要右键 → 打开 → 再点「打开」**。
那边没有托盘图标，退出走「设置 → 常驻 → 退出 Moor」。

从源码跑只依赖 Python 3.9+ 与一个 mihomo 内核（`bin/mihomo.exe`，仓库不收录，从
[Releases](https://github.com/MetaCubeX/mihomo/releases) 取 `windows-amd64` 版，
连同 `GeoIP.dat`、`GeoSite.dat`、`country.mmdb` 一起放进 `bin/`）。

```bash
git clone https://github.com/ayuanjc/moor.git
cd moor
python run.py                    # 打开 http://127.0.0.1:7911/
```

首次启动会生成 `data/settings.json` 与随机控制端口密钥。之后三步：

1. 设置 → **导入 / 更换**，粘一条机场订阅（Clash YAML、base64、分享链接都认）。
2. 出口 → **重建画像**。逐个节点问一次"服务器看到的 IP 是多少"，约两分钟。
3. 账号 → **新建账号** → **锁定当前出口**。之后换节点只在池内换。

界面开着的任意时刻都可以关掉窗口——内核与守护是独立进程，退出时一并收停。

只想看界面不跑后端：

```bash
python tools/preview.py          # http://127.0.0.1:5173/
```

此时 `/api/state` 恒返回 503，前端回落内置样例数据，右下角标注"样例数据"。

---

## 5. 界面

<p align="center"><img src="docs/screens/accounts.png" width="880" alt="账号"></p>

界面上只有三个地方：**账号 / 出口 / 设置**。

| 视图 | 回答的问题 |
| --- | --- |
| 账号 | 我有哪几个账号？每个系在哪个 IP 上？现在能不能用？ |
| 账号详情 | 出口、可用性、环境三项的分项结论与可执行操作 |
| 出口 | 一共测出几个出口？哪些节点共用同一台落地机？ |
| 设置 | 守护开关、巡检周期、信誉门槛、漂移提醒 |

唯一的装饰元素是卡片里的**缆绳**：点线从服务圆牌拉到出口 IP 胶囊。未系泊时断开，
不留假连接；发生过漂移则转为告警色。

<p align="center"><img src="docs/screens/detail.png" width="880" alt="账号详情"></p>

设计规范见 [docs/design.md](docs/design.md)：系统字体、单一强调色、26px 连续圆角
（`corner-shape: squircle`）、动效只表达状态变化。

---

## 6. 功能范围

| 做 | 版本 |
| --- | --- |
| 导入自己的订阅（Clash YAML / base64 / 分享链接，含 UA 协商） | ✅ v0.2 |
| 出口测绘与同 IP 聚类（独占内核，测完还原选择） | ✅ v0.2 |
| 账号系泊、同池热切、漂移告警 | ✅ v0.2 |
| 六态服务探针（可用 / 人机验证 / 地区封锁 / 限流 / TLS 阻断 / 连不上） | ✅ v0.2 |
| 环境自洽检查与一键对齐时区 | ✅ v0.2 |
| 每个账号独立监听端口，供外部工具直接使用 | ✅ v0.2 |

| 不做 | 原因 |
| --- | --- |
| 游戏加速、媒体解锁、分流域名、校园网、交易通道 | 只做 AI 一件事。每个功能都要占一份心智成本 |
| 内置机场、代售流量 | 订阅由用户导入，软件不参与供给 |
| 读取、代填、导出登录凭据 | 账号安全属于用户；Moor 只看出口在哪 |
| 遥测、统计上报、崩溃收集 | 网络工具的位置本身就是隐私，见 [PRIVACY.md](PRIVACY.md) |

---

## 7. 接口契约

前端只依赖一份状态文档：`GET /api/state`。v0.1 已冻结以下字段。

```jsonc
{
  "ok": true,
  "state": {
    "sticky": true,                    // 守护开关：是否强制同池切换
    "view": "simple",                  // simple | pro
    "exit": { "ip": "203.0.113.7", "loc": "SG", "v6": false },
    "exitmap": {
      "exists": true, "built_at": 1764320000,
      "exits": 12, "nodes_ok": 55, "failed": 0,
      "v6_nodes": 4, "stale": false
    },
    "pools": [                         // 出口池
      { "ip": "203.0.113.7", "loc": "SG", "count": 3,
        "nodes": ["新加坡2 | 高速专线", "AWS新加坡05", "日本07"] }
    ],
    "profiles": [{                     // 账号档案
      "id": "claude-main",
      "name": "Claude 主号",
      "service": "anthropic",          // anthropic|openai|google-gemini|xai|perplexity|cursor|custom
      "locked_ip": "203.0.113.7",      // 空串 = 未系泊
      "loc": "SG", "pool": 3,
      "bind_node": "新加坡2 | 高速专线",
      "drift_30d": 2,
      "probe": { "anthropic": "ok" },
      "consist": { "score": 74, "items": [
        { "key": "tz", "level": "warn", "title": "系统时区与出口国差 11 小时", "action": "align_tz" }
      ] }
    }]
  }
}
```

`locked_ip` 只由 `lock` / `unlock` 两个动作写。任何通用保存接口都不接受该字段——
否则一次误提交就能悄悄改掉锁定值。

---

## 8. 路线图

| 版本 | 内容 | 状态 |
| --- | --- | --- |
| v0.1 | 界面与接口契约：三视图、双密度、样例数据预览 | ✅ 已完成 |
| v0.2 | 接管 mihomo：订阅导入、出口测绘、系泊、同池热切、六态探针、环境自洽 | ✅ 已完成 |
| v0.3.0 | 托盘常驻 + 单实例 + 无控制台窗口（`moor/tray.py` / `moor/singleinstance.py` / `POST /api/quit`） | ✅ 已发布 |
| v0.3.0 | 探针 BAD 后 30 秒级复查 + 指数退避（`retry_interval`，复查轮跳过探针缓存） | ✅ 已发布 |
| v0.3.0 | 画像分项计时（`timing` 段）+ 预算按节点数放大（`sticky.build_budget`） | ✅ 已发布 |
| v0.3.0 | 画像提速：`settle` 盲等改成轮询组里的 `now` 确认切换（`ai_exitmap._confirm_switch`），真机 55 节点 163.8 s → 138.7 s | ✅ 已发布 |
| v0.3.0 | 订阅多路兜底：主订阅不通按顺序试备用（`subscription.try_sources` / `sub_fallbacks` / `sub_used`） | ✅ 已发布 |
| v0.3.0 | 出口纯净度实测 + 硬门槛：`moor/purity.py`（直连查 `ip.net.coffee`、24 小时缓存、`filter_pool` 接进 `configgen`）、`POST /api/purity`、出口页「纯净度」列 | ✅ 已发布 |
| v0.3.0 | 一个档案按服务分别系泊：`profile.service_locks` + `configgen._service_groups()` + 端口级 `AND` 规则 + 界面「按服务分锁」 | ✅ 已发布 |
| v0.3.0 | 浏览器指纹边界写清楚 + 设置页「浏览器自检」（WebRTC / 时区 / Canvas / GPU），`docs/浏览器自检与指纹边界.md` | ✅ 已发布 |
| v0.3.0 | 开机自启：`moor/autostart.py`（HKCU Run 项 + 启动对账 + `--quiet` 静默启动）+ 设置页开关 | ✅ 已发布 |
| v0.3.0 | 暗色模式：全量样式改走 CSS token，`settings.theme`（auto/light/dark）+ `POST /api/theme` + 设置页「外观」 | ✅ 已发布 |
| v0.3.0 | 界面语言：`settings.lang`（auto/zh/en）+ `POST /api/lang` + 设置页「语言」，英文靠整句替换（`ui/i18n.js`） | ✅ 已发布 |
| v0.3.0 | Windows 以外平台：`paths.app_data_dir()` / `kernel_exe_name()` / `kernel.spawn_flags()` 收口平台差异，`lsof`/`ss`/`os.kill`/可执行位分派，`disguise` 去顶层 `winreg` 并加 POSIX 指纹与 `.sh` 启动脚本 | ✅ 已发布（Windows 包；macOS / Linux 从源码跑，未在真机验证过内核） |
| v0.3.1 | 原生窗口：`moor/desktop.py`（pywebview + WebView2/WKWebView，单实例聚焦，缺依赖回退浏览器）+ `POST /api/focus` | ✅ 已发布 |
| v0.3.1 | 自绘托盘菜单：`moor/menu.py`（owner-draw GDI，标题行带状态副标题、线条图标、圆角高亮、跟系统明暗；异常回退系统菜单） | ✅ 已发布 |
| v0.3.1 | 品牌图标：`tools/make_icon.py`（纯 Python SDF 画标 + PNG-in-ICO，无 Pillow）→ 窗口图标 / exe 图标 / macOS .icns | ✅ 已发布 |
| v0.4 | 漂移历史与曲线（托盘、开机自启、暗色、i18n、跨平台已在 v0.3.0 落地） | 计划中 |
| v0.4 | 多平台打包（Windows / macOS）与自动更新 | 计划中 |

v0.2 的真机实测（55 个节点，一条商业机场订阅，2026-11）：

| 指标 | 结果 |
| --- | --- |
| 测绘耗时 | 约 2 分钟 / 55 节点 / 0 失败 |
| 不同出口 | 35–39 个（随订阅变化，US 约 21 · JP 约 9 · SG 6 · TW 2） |
| 最大同 IP 池 | 4 个节点共用一个新加坡出口 |
| IPv6 出口 | 1–3 个（记录但不入池） |
| 单节点独占的出口 | 多数——这就是不能靠"节点数"判断可用性的原因 |

后端能力在 [VPNTray](https://github.com/ayuanjc/VPNTray) 1.4.0 中已完成工程验证并
各自带有测试（`ai_exitmap` / `aiprobe` / `aiaccounts` / `aiconsist`）。Moor 将这些
模块收拢为一套只服务 AI 场景的窄接口，并重做界面。

---

## 9. 隐私

- 零遥测。Moor 不发送任何统计数据，不包含崩溃上报。
- 订阅、节点、账号档案、测绘结果全部保存在本机 `data/`。
- 探针不携带任何账号凭据，只访问公开端点。
- 完整出网清单见 [PRIVACY.md](PRIVACY.md)。

---

## 10. 常见问题

**为什么必须独占内核才能测绘？**
测绘要反复切换 selector 并等待连接建立。若同时有健康检查或测速在切节点，请求会落在
"半切换"窗口上，表现为大批节点连接失败。Moor 在测绘期间暂停其它后台任务，结束
后把选择还原。

**为什么 IPv6 出口不进 AI 池？**
地址族变化等同于换国家。一个账号如果时而 v4 时而 v6 出网，在服务端看来就是换了
网络。测绘会记录 v6 出口，但不把它们放进可系泊的池，也不默认使用。

**锁定之后为什么还可能漂移？**
锁的是你能控制的一侧：软件不主动换 IP。机场侧调整落地机、或服务商侧看到的路由
变化，仍可能造成漂移。Moor 的做法是立刻告警，并在同池内自动热切——把不可控的
部分缩短到一次巡检周期内。

**为什么不做分流域名规则？**
分流的目的是"哪些流量走代理"。Moor 的前提是全部 AI 流量已在一个固定出口上，
再叠加域名规则只会引入新的不一致来源。

---

## 11. 贡献

Issue 与 PR 都欢迎。开始之前请先看 [docs/product.md](docs/product.md)（范围边界）与
[docs/design.md](docs/design.md)（视觉规范）。界面改动请附截图。

## 12. 许可证

MIT，见 [LICENSE](LICENSE)。

---

<p align="center"><sub>如果它帮你少封了一个号：赞赏码见 <a href="docs/sponsor.md">docs/sponsor.md</a></sub></p>
