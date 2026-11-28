"""Moor 启动入口：python run.py（不想看控制台就用 pythonw run.py）。

界面默认装在系统 WebView 的原生窗口里（moor/desktop.py）；没有 pywebview
或者 MOOR_BROWSER=1 时退回浏览器。--quiet（开机自启）永远不开窗口，只留托盘。

同一份 data 只允许一个实例：第二次双击不再起第二个进程，而是把已经在跑的界面
叫到前面（原生窗口就直接 show，浏览器模式就开一次地址）。
"""
from __future__ import annotations

import sys
import threading
import webbrowser

from moor import brand, desktop, logger, singleinstance
from moor.app import App
from moor.tray import Tray
from moor.webui import serve


def _quiet(argv: list[str] | None = None) -> bool:
    """--quiet：开机自启用的。不弹窗口，也不说那句「按 Ctrl+C 退出」。"""
    args = sys.argv[1:] if argv is None else argv
    return any(a in ("--quiet", "-q") for a in args)


def main() -> int:
    logger.setup()
    log = logger.get("main")
    quiet = _quiet()

    inst = singleinstance.Instance()
    if not inst.acquire():
        url = singleinstance.focus_existing()
        logger.say("Moor 已经在运行" + ("：" + url if url
                                       else "（没找到它的界面，去看 data/logs/app.log）"))
        return 0

    app = App()
    # 原生窗口优先；--quiet 时不建窗口（开机那一刻弹窗只会被关掉）
    want_window = (not quiet) and desktop.available()
    httpd, url = serve(app, open_browser=not quiet and not want_window)

    window = None
    if want_window:
        window = desktop.Window(url, on_closed=lambda: app.request_quit())
        if not window.open():
            window = None
            if not quiet:
                webbrowser.open(url)
        else:
            log.info("界面在原生窗口里：%s", url)
            # 源码模式下窗口默认挂着 python.exe 的图标 —— 窗口建出来后换成品牌图标，
            # 任务栏和 Alt-Tab 才认得是 Moor。失败只是图标不对，不影响使用。
            threading.Thread(target=brand.apply_window_icon, args=(desktop.TITLE,),
                             name="moor-icon", daemon=True).start()

    def request_quit() -> None:
        # 托盘菜单、界面按钮、关窗口最后都走到这里：先停界面服务，再关窗口。
        # 两个调用都可以从别的线程调，重复调用是安全的。
        httpd.shutdown()
        if window is not None:
            window.close()

    tray = Tray(url=url, tip="Moor — 一个账号一个出口", on_quit=request_quit,
                on_open=(window.show if window is not None else None))
    if tray.start():
        # 漂移告警、测绘完成这类事件走托盘气泡
        app.ui_notify = tray.notify
        log.info("托盘已就绪")
    else:
        logger.say("没有托盘：退出按 Ctrl+C；界面在 " + url)

    app.quit_hook = request_quit          # 给 POST /api/quit 用
    app.ui_focus = (window.show if window is not None else None)   # 给 POST /api/focus 用
    app.start()

    try:
        if window is not None:
            # 界面服务放后台线程，主线程交给窗口的消息循环（WebView 要求主线程）
            threading.Thread(target=httpd.serve_forever, name="moor-http",
                             daemon=True).start()
            logger.say("窗口关掉就等于退出 Moor")
            window.run()
        else:
            if not quiet:
                logger.say("按 Ctrl+C 退出")
            httpd.serve_forever()
    except KeyboardInterrupt:
        logger.say("正在退出…")
    finally:
        tray.stop()
        httpd.server_close()
        app.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
