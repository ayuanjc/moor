# Moor 0.3.3

> 上一次发言之后，用户和外部评审都盯着同一件事：**界面说「已锁定」，人却还在直连。**
> 0.3.3 把「锁定 IP」后面那一步补上了：一键开专用浏览器窗口、一键生成命令行启动脚本，
> 并且在详情页直接告诉你端口上到底有没有流量。

## 下载

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| Windows x64 | `Moor-0.3.3-win64.zip` | 解压即用，数据目录就在 exe 旁边 |
| macOS / Linux | 暂不发包 | 从源码跑：`pip install requests pyyaml`，把 `mihomo` 放进 `bin/`，`python run.py` |

Windows 包校验：

```
fd2401b6a8d8bc069afb36c7c557b839b5e07afdd9f45cfddac85fffdd219157  Moor-0.3.3-win64.zip
```

```
7a9c3a44af5f0cfcaf632a2361c7060520723b0427582d8d91139eed9f7c55e9  Moor-0.3.3-macos-arm64.zip
```

macOS 包由 GitHub Actions 的 macos runner 构建（arm64）：CI 里先跑一遍全量测试再打包，
并在 runner 上真起了一次 .app 冒烟（`/api/state` 通、`/api/quit` 正常退出）。
第一次打开要右键 → 打开 → 再点「打开」绕过 Gatekeeper。

## 这一版新增

**接入（真正用上锁定的出口）**
- 详情页新增「怎么用」：浏览器（打开独立配置目录的专用窗口）、Claude Code、Codex 各一行。
- `POST /api/access`：`kind=browser` 生成脚本并直接拉起浏览器；`claude`/`codex` 只生成启动脚本，落在 `data/launchers/`。
- 没锁定 IP 时明确拒绝：「先锁一个出口，接入才有意义」。
- 找不到 Chromium 系浏览器时给出可操作的话，而不是静默失败（可用 `MOOR_BROWSER_PATH` 指定）。

**端口上到底有没有流量**
- `port_usage()` 读内核 `/connections`，按 `metadata.inboundPort` 计数 → `state.profiles[].in_use`。
- 详情页显示「刚才有 N 条连接」或「还没检测到流量 —— 用下面任一方式接上」。
- 「下一步」在多一条判断：已锁、池够、无漂移但没流量时，提示去接上，而不是说「一切正常」。

**锁定前先看清出口**
- 点「锁定 IP」先列出口：IP、地区、节点数、纯净度分行可点。
- 「推荐」= 纯净度达标且至少 2 个节点的最高分（单节点掉线就等于换 IP，再干净也不该当默认）。
- 底部保留「就锁当前出口 <IP>」，想锁主组当前那个仍然一步到位。

**新手文案**
- 按钮说人话：「锁定当前出口」→「锁定 IP」，「开始测绘」→「测一遍所有节点」。
- 导入订阅弹层补一句链接在哪找（Clash Verge / v2rayN → 订阅 → 右键 → 复制链接），并提醒单个节点链接认不出。
- 空状态从三步变四步，最后一步是「接入」。
- 标题栏那句档位说明挪进悬停，不再常驻。

**修掉的缺陷**
- 两张账号卡之间会冒出一个逗号（`map() + string` 的隐式 `toString()`）。
- macOS / Linux 的浏览器候选表元组长度不一致，第一次跨平台调用就会 `ValueError`。
- 未锁定档案的端口被当成「可用路由」，会拉起一个接到空气上的浏览器窗口。

## 升级注意

- 直接覆盖旧目录即可；`data/` 保持原样，档案与画像不用重做。
- 新生成的脚本在 `data/launchers/`，删掉这个目录就干净，不影响别的东西。
- 软件不写系统代理、不改浏览器策略、不注册开机项（开机自启仍是设置里那个开关，默认关）。

## 已知限制

- Windows 包只做了 x64；macOS / Linux 仍从源码跑，没在真机验证过内核唤醒。
- 浏览器接入只认 Chromium 系（Chrome / Edge / Brave 同源参数）；Firefox 的代理参数不同，没接。
- 「端口上的流量」是快照计数，不是实时曲线；内核关着时显示为空。
- 托盘图标的真机安装路径仍只有单测覆盖，确认请跑 `python tools/tray_smoke.py`。

## 测试

```
python -m pytest tests -q     # 513 passed, 4 skipped
node --check ui/app.js        # UI 无构建，只做语法检查
```

新增 `tests/test_access.py`（30 例）：slug、浏览器发现（含 `MOOR_BROWSER_PATH`）、参数、脚本内容、`open_now`、`port_usage`、`app.access` 的四种结局、state 字段、界面接线。
