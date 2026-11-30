# Moor 0.4.3

> 一个外部反馈：按真实落地 IP 聚类防漂移已经很好用，但生成的启动脚本只给了一套代理变量 ——
> 同一台机器上跑的 MCP 子进程不一定认那一套。0.4.3 把大小写两套都写进去，`TZ` 一直是按出口国家的
> IANA 名注入的，这次在文档里把它一起讲清楚。

## 下载

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| Windows x64 | `Moor-0.4.3-win64.zip` | 解压即用，数据目录就在 exe 旁边 |
| macOS / Apple Silicon | `Moor-0.4.3-macos-arm64.zip` | CI 构建；第一次打开要右键 → 打开 |

SHA-256 见同名 `.sha256` 文件，或本页末尾。

## 这一版改了什么

**启动脚本把代理变量大小写各写一遍**：`moor/disguise.py` 的两份模板（`TEMPLATE` 给 `.cmd`、
`TEMPLATE_SH` 给 `.sh`）在原有四个大写变量之后补上小写版本 ——

```bat
set "HTTPS_PROXY=http://127.0.0.1:17891"
set "https_proxy=http://127.0.0.1:17891"
set "NO_PROXY=127.0.0.1,localhost,::1"
set "no_proxy=127.0.0.1,localhost,::1"
```

为什么两套都要：同一台机器上跑着不同的 HTTP 客户端 —— Node 与 Go 认大写，python-requests、curl 的
多数发行版认小写，某些 MCP 子进程只读其中一种。只给一套时，没被覆盖的那个子进程**直接绕过代理连出去**，
出口就露了，前面「按落地 IP 聚类」的功夫全白做。POSIX 上这不是冗余：`sh` 里
`HTTPS_PROXY` 与 `https_proxy` 是两个变量。Windows 上环境变量名本来不分大小写，多写的四行是为了
让两份模板逐行对齐、也让用户打开脚本时一眼看到两种拼写都有。

`TZ` 与时区指纹没有变（`CC_TZ[cc][1]`，例如 `Asia/Tokyo`），`LANG` / `LC_ALL` / `LANGUAGE`
也仍是 `en_US` 那套；本次一起写进了文档（交接说明 §6.28）。

**老脚本自动补写**：`launch.upgrade_scripts()` 每次启动都会重算一遍脚本内容并与磁盘上的字节比较，
只有不一致才原地重写。所以 0.4.2 留下的 `claude-*.cmd` / `codex-*.cmd` 在第一次启动 0.4.3 时
会被补上小写那四行 —— 脚本名、位置、桌面快捷方式全都不动。

**时区跟着出口走，而且在接入时就说清楚**：启动脚本里的 `TZ` 一直是出口国家的 IANA 名（`CC_TZ[cc][1]`）。
但**浏览器窗口的时区改不了** —— 本机实测：`TZ=Asia/Tokyo` 起 Chrome 再读 `Intl.DateTimeFormat()`，
拿到的仍是 `Asia/Shanghai`（Windows 上 Chromium 取系统时区，不看环境变量）。所以「出口在美国、
系统时区在中国」这种组合，专用窗口一开就是一行 JS 能读出来的破绽。这版起：

- 打开专用窗口 / 生成脚本时，若系统时区与出口国不在一个地区，返回的提示里直接带上
  「系统时区与出口国差 N 小时；浏览器时区跟系统走 —— 点『对齐系统时区』」；IP 还没测到地区时
  说明脚本里的时区按 UTC 兜底；
- 详情页「怎么用」多一行「系统时区」，**简单档也显示**，右边直接是「对齐」按钮 ——
  点它把整机时区切到出口国（`tzutil`），用完还能「还原」，不会悄悄改系统设置。

这条和一个外部反馈对上了：美国 IP + 中国时区，是很容易触发验证的组合。**稳定的出口 IP 仍然是最重要的**，
时区是同一套指纹里最容易补的第二块。
## 升级注意

- 直接覆盖旧目录即可；`data/` 原样保留。
- 0.4.2 及更早生成的启动脚本会在启动时被重写一次（补小写代理变量），之后零改动。
- 用户自己手写的 `.cmd` / `.sh` 不含 Moor 标记，不会被碰。
- 已经**复制**到别处的脚本实体文件不会自动更新（拖到桌面的是快捷方式就没关系）——
  需要的话在界面里重新生成一次。

## 已知限制

- 脚本只覆盖环境变量这一层；要真的走代理，还得那个工具自己尊重 `HTTPS_PROXY` / `https_proxy`
  （命令行工具基本都尊重，图形程序不一定）。
- Windows 上「系统代理」设置与这些变量互不影响，脚本里的值优先。

## 测试

- 本机 `python -m pytest tests -q`：**594 passed, 4 skipped**（新增 6 例：脚本双写、旧脚本补写、时区提醒三条、界面接线）。
- `node --check ui/app.js ui/i18n.js` 通过。
- 相关用例：`tests/test_access.py::ScriptTest::test_tool_script_sets_both_proxy_cases`、
  `tests/test_platform.py::test_posix_launcher_is_shell_script`、
  `tests/test_upgrade_access.py::test_script_with_only_uppercase_proxy_gains_lowercase`。

## 校验

```
Moor-0.4.3-win64.zip        46141642 B
2a599cf2e94e2d58af4ed2102acb5136ce83ca8898a9084af7479a7e9f76a704
```

```
Moor-0.4.3-macos-arm64.zip  44140237 B
c975f2f7d6ef98bd857a9b62116e4a1f5153b6c0290a5c80af4d2bf4510ca738
```

macOS（arm64）包由 GitHub Actions 在 `macos-15` 上构建，构建流程先跑全量测试，再在 runner 上真起 `.app`
做 `/api/state` 与 `/api/quit` 冒烟。首次打开走「右键 → 打开」绕过 Gatekeeper（未做公证）。
