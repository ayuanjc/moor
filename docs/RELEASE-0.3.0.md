# Moor 0.3.0

一个 AI 账号一个出口 IP。这一版把 Moor 从"能跑的命令行工具"补成了能常驻的桌面小软件：
托盘里躺着、开机自己起来、被墙的订阅能兜底、出口先量信誉再进池、一个账号还能按服务拆开锁。

## 下载

- **Moor-0.3.0-win64.zip**（46.6 MB）—— Windows。解开双击 `Moor.exe`，内核与地理数据都在包里，不需要装 Python。
- **Moor-0.3.0-macos-arm64.zip** —— macOS（Apple Silicon）。解开双击 `Moor.app`；包没有 Apple 开发者签名，
  **第一次要在 Finder 里右键 → 打开 → 再点「打开」**（或 `xattr -dr com.apple.quarantine Moor.app`）。
- 校验：同目录的 `.sha256`（每个包一份）。

macOS 版的两点不同：没有托盘图标，**退出走「设置 → 常驻 → 退出 Moor」**；
数据在 `Moor.app/Contents/MacOS/data/`，放只读位置时会自动改用 `~/Library/Application Support/Moor/data`。
Intel 机器用 `.github/workflows/macos.yml` 选 `x64` 再打一次（`macos-15-intel`），本版只发了 arm64。

## 这一版做了什么

**常驻形态**
1. 托盘常驻 + 单实例 + 无控制台窗口：不再有黑窗，第二次双击只会把界面拉出来（命名互斥体，`moor/singleinstance.py` / `moor/tray.py`，退出走托盘菜单或 `POST /api/quit`）。
2. 开机自启：写 HKCU 的 Run 项，启动时对账（注册表里是旧路径会自动修好），静默启动不带界面（`moor/autostart.py`）。

**出口**
3. 出口纯净度实测 + 硬门槛：直连查 `ip.net.coffee`，按 tor / abuser / proxy / vpn / crawler / hosting / 国别不符扣分，24 小时缓存；低于门槛的节点不进 AI 池，整池被滤空时让路（`moor/purity.py`）。
4. 画像分项计时（`timing`：settle / probe / 每节点 / 失败归因），预算按节点数放大，不再把尾巴静默记成"超预算未测"。
5. 画像提速：切换节点后不再盲等 0.35 秒，改为轮询组里的 `now` 确认切换。真机 55 节点 **163.8 秒 → 138.7 秒**，结余全部来自那 88% 的网络 RTT 之外的盲等。
6. 探针 BAD 后 30 秒级复查 + 指数退避，节点在探针间隔内挂掉不再有 10 分钟空窗。

**路由**
7. 一个档案按服务分别系泊：主锁之外可以给 openai / xai / gemini … 单独锁出口，用端口级 `AND` 规则分流，listener 上不写 `proxy`（写了会绕过规则）。
8. 订阅多路兜底：主订阅拉不动按顺序试备用，只有成功那条才覆盖手上配置，日志与通知里只出现 host 不出现 token。

**界面**
9. 暗色模式：全部样式走 CSS token，`auto / light / dark`，跟系统或跟手。
10. 中英双语：整句替换（中文原文是唯一事实来源），`auto / zh / en`。
11. 设置页「浏览器自检」：出口 IP / WebRTC / 时区 / 语言 / UA / 硬件 / Canvas / GPU / IPv6 九项，配套 `docs/浏览器自检与指纹边界.md`。

**别的平台**
12. macOS / Linux 可运行：平台假设收进 `paths.app_data_dir()` / `kernel_exe_name()` / `kernel.spawn_flags()`，`lsof`·`ss`·`os.kill`·可执行位分派，`disguise` 去掉顶层 `winreg` 并给出 POSIX 指纹与 `.sh` 启动脚本。

**安全与正确性修复**（外部评审提出，全部已修）
13. 任一网页都能控制本地 API —— 现在所有 POST 先校验 `Sec-Fetch-Site` / `Origin`，不符回 403（不带这两个头的 curl 脚本照常可用）。
14. 端口错位：端口改由 `aiaccounts.port_plan` 唯一分配，停用一个档案不会再让后面所有端口错一格、把工具指到别人账号上。
15. `ui/i18n.js` 漏在静态白名单外，真机上英文界面原本完全不生效。
16. 假漂移：按档案自己的 listener 端口量出口（分锁各量各的），不再用主混合端口量一次套给所有人。
17. 并发画像：`_claim_work` 改成原子抢锁，连点两次不会起两个重建。
18. 托盘：双击不再连开几个标签（0.8 秒去抖），资源管理器重启后图标自己回来（`TaskbarCreated`）。
19. 暗色下 Grok / Cursor 的服务色对比度只有 1.02:1（等于看不见），改成按主题取色后 10.42:1。

## 升级注意

- **数据还在 exe 旁边**：解压到哪个目录，`data/` 就跟着哪个目录（绿色软件，整个文件夹可以拷走）。
  建议解到桌面、文档、`D:\` 这类可写位置；万一放在 `C:\Program Files` 这类不可写的地方，
  Moor 会自动改用 `%LOCALAPPDATA%\Moor\data`，并在界面上写明改到了哪里，不会静默丢数据。
- 从 0.2.0 预览版升级：把旧目录里的 `data/` 整个拷到新目录旁边即可，`settings.json` 会自动补齐新键（`retry_interval` / `sub_fallbacks` / `sub_used` / `autostart` / `theme` / `lang`）。
- 端口规则变了：现在按 `port_base` 单调分配、已发端口保留。升级后请打开界面看一眼每个账号的「本地端口」，把外部工具里填的端口对一次。
- 从 0.2.0 预览版升级：先在旧版托盘（或任务管理器）里退出 Moor，否则单实例会把它当成"已经在运行"，双击只会把旧界面拉出来。

## 已知限制

- 只出了 Windows 包；macOS / Linux 从源码跑（`python run.py`），**没有在真机验证过内核启动**。
- 纯净度依赖第三方 `ip.net.coffee`，直连查询；查不到就按未知放行，不会挡住你。
- 没有代码签名，首次运行 SmartScreen 可能提示"未知发布者"。
- 托盘图标的真机安装路径只有单测覆盖，人工确认方式：`python tools/tray_smoke.py`。
- 两个档案给同一个服务分锁时，该服务的全局域名规则会全部改走端口规则（设计如此，日志里有 `info` 说明）。

## 校验

```
488ea3872df95155d8ac909f28dd7b8099b709c0d0e921c6f53e99163580e2eb  Moor-0.3.0-win64.zip
```

测试：`333 passed, 4 skipped`（`python -m pytest tests -q`，约 99 秒）。
