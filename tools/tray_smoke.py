"""看一眼托盘图标长什么样：python tools/tray_smoke.py

它真的会往通知区域放一个图标（8 秒后自己摘掉），所以不进单元测试。
想在自己机器上验右键菜单和「退出 Moor」，直接跑这个，别去动 data/ 里的设置。
"""
from __future__ import annotations

import sys
import time

from moor import logger, paths
from moor.tray import Tray


def main() -> int:
    logger.setup()
    logger.say("数据目录：" + str(paths.DATA))

    hit = {"quit": False}

    def on_quit() -> None:
        hit["quit"] = True

    tray = Tray(url="http://127.0.0.1:7911/", tip="Moor 托盘自检（选中「退出」即结束）",
                on_quit=on_quit)
    if not tray.start():
        logger.say("托盘没起来：看 data/logs/app.log 里 tray 那一行")
        return 1
    logger.say("图标已就位。右键试试菜单，8 秒后自动摘掉。")
    deadline = time.time() + 8
    while time.time() < deadline and not hit["quit"]:
        time.sleep(0.2)
    tray.stop()
    tray.wait_closed(3.0)
    logger.say("已摘掉。" + ("（你点了退出）" if hit["quit"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
