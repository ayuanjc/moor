"""在 macOS 上打一份能直接双击的 Moor.app。

为什么要有这个脚本：PyInstaller 不交叉编译 —— 在 Windows 上跑它是出不了 .app 的。
所以 macOS 包只能在 macOS 上构建：要么在一台 Mac 上跑 python3 tools/build_macos.py，
要么交给 GitHub Actions 的 macos runner（见 .github/workflows/macos.yml）。

脚本做四件事：
  1. 备齐 bin/：mihomo（按本机架构下 darwin 版）、GeoIP.dat、GeoSite.dat、country.mmdb
  2. PyInstaller 打 Moor.app（windowed：没有控制台窗口）
  3. 把 ui/ 与 bin/ 放进 Moor.app/Contents/MacOS/ —— paths.py 在 frozen 下把
     可执行文件所在目录当 ROOT，所以界面、内核、data 都相对它找
  4. ad-hoc 签名（arm64 上不签名根本起不来），再 ditto 压成 zip + sha256

产物：dist/Moor.app、release/Moor-<版本>-macos-<arch>.zip、同名 .sha256
"""
from __future__ import annotations

import gzip
import hashlib
import platform
import plistlib
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
RELEASE = ROOT / "release"
BIN = ROOT / "bin"

MIHOMO_VERSION = "1.19.34"
MIHOMO_URL = ("https://github.com/MetaCubeX/mihomo/releases/download/"
              "v%(v)s/mihomo-darwin-%(arch)s-v%(v)s.gz")
GEO_URL = "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/"

# 文件名必须和 moor/paths.py 里的一致：GEOIP = BIN / "GeoIP.dat"
GEO_FILES = (
    ("geoip.dat", "GeoIP.dat", True),
    ("geosite.dat", "GeoSite.dat", False),   # 下不到也能跑：地理规则会粗一点
    ("country.mmdb", "country.mmdb", True),
)

def _version():
    """别 import moor：脚本在 tools/ 下跑，sys.path[0] 是 tools/，会 ModuleNotFoundError。"""
    for line in (ROOT / "moor" / "__init__.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return "0.0.0"


VERSION = _version()


def say(msg):
    print(msg, flush=True)


def run(cmd):
    say("> " + " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def arch_tags():
    """回 (mihomo 资产用的 arch, 发行包文件名用的 arch)"""
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "arm64", "arm64"
    if machine in ("x86_64", "amd64", "i386"):
        return "amd64", "x64"
    raise SystemExit("不认识的机器架构：%s" % machine)


def download(url, dst, attempts=3):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    for i in range(1, attempts + 1):
        try:
            say("下载 %s（第 %d 次）" % (url, i))
            req = urllib.request.Request(url, headers={"User-Agent": "moor-build"})
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            if tmp.stat().st_size < 1024:
                raise OSError("只有 %d 字节" % tmp.stat().st_size)
            tmp.replace(dst)
            say("  -> %s（%.1f MB）" % (dst.name, dst.stat().st_size / 1048576.0))
            return
        except Exception as exc:  # 网络问题一律重试，最后一句才往上抛
            say("  失败：%s" % exc)
            try:
                tmp.unlink()
            except OSError:
                pass
            if i == attempts:
                raise
            time.sleep(2 * i)


def ensure_kernel(arch):
    """bin/mihomo：gz 解出来的裸二进制，顺手补可执行位（kernel.py 启动时也会补）。"""
    exe = BIN / "mihomo"
    if exe.exists() and exe.stat().st_size > 1024:
        say("已有内核：%s（%.1f MB）" % (exe, exe.stat().st_size / 1048576.0))
    else:
        gz = BIN / ("mihomo-darwin-%s.gz" % arch)
        download(MIHOMO_URL % {"v": MIHOMO_VERSION, "arch": arch}, gz)
        with gzip.open(gz, "rb") as src, open(exe, "wb") as out:
            shutil.copyfileobj(src, out, 1 << 20)
        gz.unlink()
        say("解压 -> %s（%.1f MB）" % (exe.name, exe.stat().st_size / 1048576.0))
    exe.chmod(exe.stat().st_mode | 0o111)


def ensure_geo():
    for src, name, required in GEO_FILES:
        dst = BIN / name
        if dst.exists() and dst.stat().st_size > 4096:
            say("已有地理数据：%s" % name)
            continue
        try:
            download(GEO_URL + src, dst)
        except Exception as exc:
            if required:
                raise
            # 没有 geosite.dat 照样能跑：只是 DOMAIN-SUFFIX 之外的地理规则变粗
            say("跳过 %s：%s" % (name, exc))


def ensure_icns():
    """assets/moor.ico 是 Windows 用的；macOS 的 PyInstaller 只认 .icns。

    用 tools/make_icon.py 生成的那几张 PNG 拼 iconset，再交给系统自带的
    iconutil —— 仓库里就不用存二进制 .icns 了。
    """
    icns = ROOT / "assets" / "moor.icns"
    if icns.exists() and icns.stat().st_size > 1024:
        say("已有图标：%s" % icns.name)
        return icns
    src = {s: ROOT / "assets" / ("moor-%d.png" % s) for s in (16, 32, 64, 128, 256, 512, 1024)}
    missing = [p.name for p in src.values() if not p.exists()]
    if missing:
        say("跳过图标（缺源文件 %s：先用 python tools/make_icon.py 生成）" % ", ".join(missing))
        return None
    iconset = ROOT / "build" / "moor.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir(parents=True)
    plan = ((16, "icon_16x16.png"), (32, "icon_16x16@2x.png"), (32, "icon_32x32.png"),
            (64, "icon_32x32@2x.png"), (128, "icon_128x128.png"), (256, "icon_128x128@2x.png"),
            (256, "icon_256x256.png"), (512, "icon_256x256@2x.png"),
            (512, "icon_512x512.png"), (1024, "icon_512x512@2x.png"))
    for size, name in plan:
        shutil.copyfile(src[size], iconset / name)
    try:
        run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)])
    except subprocess.CalledProcessError as exc:
        say("iconutil 失败（不影响功能，只是默认图标）：%s" % exc)
        return None
    return icns


def build_app():
    app = DIST / "Moor.app"
    if app.exists():
        shutil.rmtree(app)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--onedir", "--windowed", "--name", "Moor",
           "--osx-bundle-identifier", "io.github.ayuanjc.moor",
           "--distpath", str(DIST), "--workpath", str(ROOT / "build"),
           "--specpath", str(ROOT / "build"),
           "--hidden-import", "yaml", "--hidden-import", "requests",
           "--collect-all", "webview", "--hidden-import", "clr_loader"]
    icns = ensure_icns()
    if icns is not None:
        cmd += ["--icon", str(icns)]
    run(cmd + ["run.py"])
    if not app.exists():
        raise SystemExit("PyInstaller 没产出 Moor.app，看看上面的日志")
    return app


def inside(app):
    """frozen 下的 ROOT：可执行文件所在目录（见 moor/paths.py 第 17-24 行）。"""
    return app / "Contents" / "MacOS"


def stamp(app):
    """Info.plist 的版本号默认是 0.0.0，Finder 里看着像没版本的东西。"""
    info = app / "Contents" / "Info.plist"
    try:
        with info.open("rb") as fh:
            data = plistlib.load(fh)
        data["CFBundleShortVersionString"] = VERSION
        data["CFBundleVersion"] = VERSION
        with info.open("wb") as fh:
            plistlib.dump(data, fh)
        say("Info.plist 版本 -> %s" % VERSION)
    except (OSError, ValueError) as exc:
        say("改 Info.plist 失败（不影响运行）：%s" % exc)


def finish(app):
    home = inside(app)
    for name in ("ui", "bin", "assets"):
        dst = home / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(ROOT / name, dst)
    (home / "首次使用.txt").write_text(INTRO, encoding="utf-8")
    stamp(app)
    # arm64 上未签名的二进制根本不会被加载；--deep 连内嵌的 Python 框架一起签
    run(["codesign", "--force", "--deep", "--sign", "-", str(app)])
    run(["codesign", "--verify", "--deep", "--strict", str(app)])


def pack(tag):
    RELEASE.mkdir(exist_ok=True)
    out = RELEASE / ("Moor-%s-macos-%s.zip" % (VERSION, tag))
    if out.exists():
        out.unlink()
    # ditto 才保得住符号链接与扩展属性（Resource fork、签名字节都靠它）
    run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
         str(DIST / "Moor.app"), str(out)])
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (RELEASE / (out.name + ".sha256")).write_text(
        "%s  %s\n" % (digest, out.name), encoding="ascii")
    say("ZIP %s（%.1f MB）%s" % (out, out.stat().st_size / 1048576.0, digest))
    return out


INTRO = (
    "Moor " + VERSION + "（macOS）\n"
    "================================\n\n"
    "第一次打开：Finder 里右键 Moor.app -> 打开 -> 再点「打开」。\n"
    "包没有 Apple 开发者签名，双击直接开会被 Gatekeeper 拦住。\n"
    "（也可以在终端里跑：xattr -dr com.apple.quarantine Moor.app）\n\n"
    "打开之后浏览器会自动进界面；之后想再打开同一个界面，\n"
    "再双击一次 Moor.app 就行 —— 不会开第二个进程。\n\n"
    "第一次进来四步：\n"
    "  1. 设置 -> 导入 / 更换，粘一条机场订阅链接\n"
    "     （链接在 Clash Verge / v2rayN 里「订阅」-> 右键这一条 -> 复制链接）\n"
    "  2. 出口 -> 测一遍所有节点（逐个节点测真实出口，55 个节点约两分半）\n"
    "  3. 账号 -> 新建 -> 锁定 IP（先看清是哪个出口，推荐那个最稳）\n"
    "  4. 详情页「怎么用」-> 打开专用窗口，或生成 Claude Code / Codex 的启动脚本\n"
    "     接上之后，「端口上的流量」会显示刚才有 N 条连接 —— 那才算真的在用。\n\n"
    "退出：设置 -> 常驻 -> 退出 Moor。macOS 上没有托盘图标，界面里这个按钮\n"
    "就是唯一的出口（也可以 curl -X POST http://127.0.0.1:7911/api/quit）。\n\n"
    "数据都在这份 .app 里的 Contents/MacOS/data/ 下。想搬家就把整个\n"
    "Moor.app 拷走；如果它放在只读位置，会自动改用\n"
    "~/Library/Application Support/Moor/data。\n"
    "日志：Contents/MacOS/data/logs/app.log\n"
)


def main():
    if sys.platform != "darwin":
        raise SystemExit("这个脚本只能在 macOS 上跑（PyInstaller 不交叉编译）")
    kernel_arch, tag = arch_tags()
    say("Moor %s / macOS %s / %s" % (VERSION, platform.machine(), tag))
    ensure_kernel(kernel_arch)
    ensure_geo()
    app = build_app()
    finish(app)
    pack(tag)
    say("DONE %s" % (DIST / "Moor.app"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
