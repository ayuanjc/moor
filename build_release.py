"""打 Windows 预览版：onedir + 外部 ui/ bin/ + 首次使用说明。

ui/ 与 bin/ 不塞进 exe：ui 允许用户自己改样式，bin 里的 mihomo 与地理数据
要和内核版本对齐，放在外面便于替换。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / 'dist'
APP = DIST / 'Moor'
VERSION = json.loads('{}') or __import__('moor').__version__


def run(cmd: list[str]) -> None:
    print('>', ' '.join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def main() -> int:
    if APP.exists():
        shutil.rmtree(APP)
    run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
         '--onedir', '--name', 'Moor', '--console',
         '--distpath', str(DIST), '--workpath', str(ROOT / 'build'),
         '--specpath', str(ROOT / 'build'),
         '--hidden-import', 'yaml', '--hidden-import', 'requests',
         'run.py'])
    for name in ('ui', 'bin'):
        dst = APP / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(ROOT / name, dst)
    (APP / '首次使用.txt').write_text(
        'Moor ' + VERSION + ' 预览版\n'
        '================================\n\n'
        '双击 Moor.exe。浏览器会自动打开。\n\n'
        '第一次进来三步：\n'
        '  1. 设置 → 导入 / 更换，粘一条机场订阅链接\n'
        '  2. 出口 → 重建画像（逐个节点测真实出口，约两分钟）\n'
        '  3. 账号 → 新建 → 锁定当前出口\n\n'
        '数据都在这份目录的 data/ 里，整个文件夹可以拷走。\n'
        '退出：关掉黑色控制台窗口即可。\n',
        encoding='utf-8')
    size = sum(f.stat().st_size for f in APP.rglob('*') if f.is_file())
    print('DONE', APP, '%.1f MB' % (size / 1048576.0))
    return 0


if __name__ == '__main__':
    sys.exit(main())