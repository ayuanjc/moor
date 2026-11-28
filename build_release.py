"""打 Windows 预览版：onedir + 外部 ui/ bin/ + 首次使用说明。

ui/ 与 bin/ 不塞进 exe：ui 允许用户自己改样式，bin 里的 mihomo 与地理数据
要和内核版本对齐，放在外面便于替换。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / 'dist'
RELEASE = ROOT / 'release'
APP = DIST / 'Moor'
VERSION = json.loads('{}') or __import__('moor').__version__


def run(cmd: list[str]) -> None:
    print('>', ' '.join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def pack(version: str) -> Path:
    """把 dist/Moor 压成 release/Moor-<ver>-win64.zip，并写同名 .sha256。

    zip 里不含 data/：那是用户自己的订阅、账号与日志，进发行包就是泄露。
    """
    RELEASE.mkdir(exist_ok=True)
    out = RELEASE / ('Moor-%s-win64.zip' % version)
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for item in sorted(APP.rglob('*')):
            if not item.is_file():
                continue
            rel = item.relative_to(DIST)
            if '__pycache__' in rel.parts or item.suffix == '.pyc':
                continue
            if rel.parts[:1] == ('data',) or rel.parts[1:2] == ('data',):
                continue
            z.write(item, str(rel))
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (RELEASE / (out.name + '.sha256')).write_text(
        '%s  %s\n' % (digest, out.name), encoding='ascii')
    print('ZIP', out, '%.1f MB' % (out.stat().st_size / 1048576.0), digest)
    return out


def main() -> int:
    if APP.exists():
        shutil.rmtree(APP)
    run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
         '--onedir', '--name', 'Moor', '--windowed',
         '--distpath', str(DIST), '--workpath', str(ROOT / 'build'),
         '--specpath', str(ROOT / 'build'),
         '--hidden-import', 'yaml', '--hidden-import', 'requests',
         '--collect-all', 'webview', '--hidden-import', 'clr_loader',
         '--hidden-import', 'pythonnet', '--icon', str(ROOT / 'assets' / 'moor.ico'),
         'run.py'])
    for name in ('ui', 'bin', 'assets'):
        dst = APP / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(ROOT / name, dst)
    (APP / '首次使用.txt').write_text(
        'Moor ' + VERSION + '\n'
        '================================\n\n'
        '双击 Moor.exe：会打开一个独立的 Moor 窗口（不是浏览器），\n'
        '右下角通知区域同时出现 Moor 图标。\n'
        '双击第二次不会开第二个进程 —— 会把已经在跑的那个界面叫出来。\n\n'
        '第一次进来四步：\n'
        '  1. 设置 → 导入 / 更换，粘一条机场订阅链接\n'
        '     （链接在 Clash Verge / v2rayN 里「订阅」→ 右键这一条 → 复制链接）\n'
        '  2. 出口 → 测一遍所有节点（逐个节点测真实出口，约两分钟）\n'
        '  3. 账号 → 新建 → 锁定 IP（先看清是哪个出口，推荐那个最稳）\n'
        '  4. 详情页「怎么用」→ 打开专用窗口，或生成 Claude Code / Codex 的启动脚本\n'
        '     接上之后，详情页「端口上的流量」会显示刚才有 N 条连接 —— 那才算真的在用。\n\n'
        '数据都在这份目录的 data/ 里，整个文件夹可以拷走。\n'
        '退出：右键托盘图标 → 退出 Moor；或者在界面里 设置 → 常驻 → 退出 Moor\n'
        '      （没有托盘的环境只剩界面这条路；日志在 data/logs/app.log）。\n',
        encoding='utf-8')
    size = sum(f.stat().st_size for f in APP.rglob('*') if f.is_file())
    print('DONE', APP, '%.1f MB' % (size / 1048576.0))
    pack(VERSION)
    return 0


if __name__ == '__main__':
    sys.exit(main())