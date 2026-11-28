"""Moor 启动入口：python run.py（不想看控制台就用 pythonw run.py）。

同一份 data 只允许一个实例：第二次双击不再起第二个进程，而是把已经在跑的界面
叫出来。两个内核跑同一个订阅，机场会判「设备过多」，两边都拿不到节点。
"""
from __future__ import annotations

import sys

from moor import logger, singleinstance
from moor.app import App
from moor.tray import Tray
from moor.webui import serve


def _quiet(argv: list[str] | None = None) -> bool:
    """--quiet：开机自启用的。不弹浏览器，也不说那句「按 Ctrl+C 退出」。"""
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
    # 开机自启（--quiet）时不弹窗口：那一刻用户还在看桌面，弹了只会被关掉
    httpd, url = serve(app, open_browser=not quiet)

    def request_quit() -> None:
        # 从别的线程调是安全的：serve_forever 在主线程里，shutdown 会让它返回
        httpd.shutdown()

    tray = Tray(url=url, tip="Moor — 一个账号一个出口", on_quit=request_quit)
    if tray.start():
        # 漂移告警、测绘完成这类事件走托盘气泡：无窗口模式下用户只有这一个提醒
        app.ui_notify = tray.notify
        log.info("托盘已就绪")
    else:
        logger.say("没有托盘：退出按 Ctrl+C；界面在 " + url)

    app.quit_hook = request_quit          # 给 POST /api/quit 用
    app.start()
    if not quiet:
        logger.say("按 Ctrl+C 退出")
    try:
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
