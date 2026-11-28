# Moor 0.3.1

这一版只有一件事：**让它看起来像个软件，而不是一个网页**。

- 界面改成**独立窗口** —— 自己的任务栏按钮、自己的图标、自己的关闭按钮，没有地址栏、没有标签页。
- 托盘右键菜单**自己画** —— 标题带实时状态、线条图标、圆角悬停，跟随系统明暗；系统那个又小又挤的小方块不再是它。

界面代码一行没重写：同一个 `ui/` 装进系统自带的 WebView（Windows 用 WebView2，macOS 用 WKWebView）。

## 下载

- **Moor-0.3.1-win64.zip** —— Windows。解开双击 `Moor.exe`，直接开出 Moor 窗口；内核与地理数据都在包里，不需要装 Python。
- **Moor-0.3.1-macos-arm64.zip** —— macOS（Apple Silicon）。解开双击 `Moor.app`；包没有 Apple 开发者签名，
  **第一次要在 Finder 里右键 → 打开 → 再点「打开」**（或 `xattr -dr com.apple.quarantine Moor.app`）。
- 校验：同目录的 `.sha256`（每个包一份）。

macOS 版仍然没有托盘图标，**退出走「设置 → 常驻 → 退出 Moor」**；
数据在 `Moor.app/Contents/MacOS/data/`，放只读位置时会自动改用 `~/Library/Application Support/Moor/data`。
Intel 机器用 `.github/workflows/macos.yml` 选 `x64` 再打一次（`macos-15-intel`）。

## 这一版做了什么

**原生窗口（`moor/desktop.py`）**
1. 用 pywebview 把同一份界面装进系统 WebView：Windows = WebView2（Win10/11 自带），macOS = WKWebView。零新 UI 代码，两份界面各修一次的问题不存在。
2. 窗口是主线程、HTTP 在后台线程：窗口一关，`run.py` 干净收尾（`httpd.shutdown()` + `window.close()`），和托盘「退出 Moor」、`POST /api/quit` 走同一个函数。
3. `private_mode=False` + `storage_path=data/webview`：主题与语言记得住，不会每次启动回到 auto。
4. 降级不失败：没装 pywebview、`MOOR_BROWSER=1`、或者建窗口抛异常，一律退回浏览器（`serve(open_browser=True)`），功能不变。
5. 第二次双击不再开新窗口：命中单实例互斥体 → `POST /api/focus` → `Window.show()`（show/restore + 置顶闪一下）；叫不动才退浏览器。

**自绘托盘菜单（`moor/menu.py`）**
6. owner-draw 菜单（`MF_OWNERDRAW` + `WM_MEASUREITEM` / `WM_DRAWITEM`）：宽 236、行高 34、标题行 50，按 DPI 缩放。
7. 标题行写 `Moor <版本>` + 一行实时状态（内核在不在 / 几个账号 / 几个已系泊 / 当前出口 IP）。
8. 三个动作配线条图标（窗口 / 文件夹 / 电源），不依赖图标字体；悬停是 8px 圆角强调色高亮；明暗两套颜色跟系统主题。
9. 画不出来就回退系统菜单 —— 托盘可用性优先于好看。

**图标**
10. `tools/make_icon.py`：纯 Python（有符号距离场 + zlib）画出跟界面品牌标同形的图标，PNG-in-ICO，不依赖 Pillow / cairosvg；同一份 PNG 在 macOS 侧用 `iconutil` 拼 `.icns`。窗口图标、exe 图标、.app 图标统一。

## 升级注意

- 只是界面外壳变了，**数据格式没变**：把旧的 `data/` 整个拷到新目录旁边即可，不需要迁移。
- 从 0.3.0 升级：先在旧版托盘里退出 Moor，再解压新的（否则单实例会把旧进程当成"已经在跑"）。
- 打包版依赖已经收进包里（`--collect-all webview` + hidden import `clr_loader` / `pythonnet`）。如果哪天自己改打包脚本漏了这几项，exe 会静默退回浏览器模式 —— 没有控制台，现象就是"双击后打开的是浏览器"。
- 从源码跑：`pip install pyyaml requests pywebview`。

## 已知限制

- 窗口是系统 WebView，**不是原生控件**：外观由 WebView2 / WKWebView 决定，跟系统主题、字体、缩放的细节不完全一致。
- macOS 上窗口图标不会出现在 Dock 里（没有做 `.icns` 的 Dock 特化，只有 .app 图标）。
- 没有代码签名：Windows SmartScreen 可能提示"未知发布者"；macOS 首次要右键打开。
- 托盘图标的真机安装路径只有单测覆盖，人工确认方式：`python tools/tray_smoke.py`。
- 纯净度仍依赖第三方 `ip.net.coffee`，查不到按未知放行。

## 校验

sha256 见同目录的 `.sha256` 文件。

测试：`384 passed, 4 skipped`（`python -m pytest tests -q`，约 101 秒）。
