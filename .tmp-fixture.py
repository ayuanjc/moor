# -*- coding: utf-8 -*-
import json, shutil
from pathlib import Path

SRC = Path(r"E:/Desktop/AI/intert/moor/dist/Moor")
ROOT = Path(r"C:/Users/ayuan/AppData/Local/Temp/moor-upg")
if ROOT.exists():
    shutil.rmtree(ROOT, ignore_errors=True)
shutil.copytree(SRC, ROOT)
data = ROOT / "data"
br = data / "browser"
for base, name in ((br, "Claude-主号"), (br, "Dup")):
    d = base / name / "Default"
    d.mkdir(parents=True)
    (d / "Cookies").write_text("login-" + name, encoding="utf-8")
(data / "launchers").mkdir(parents=True)

def prof(pid, name, svc, ip):
    return {"id": pid, "name": name, "service": svc, "enabled": True, "locked_ip": ip,
            "locked_at": 1764300000 if ip else None, "service_locks": {},
            "bind_group": "AI-" + pid, "bind_node": "新加坡2" if ip else "",
            "ip_pool": [ip] if ip else [], "purity_floor": 60, "region_allow": [],
            "region_deny": [], "tz_follow": True, "launcher": "", "last_probe": {},
            "last_exit_ip": ip, "last_exit_at": 1764300000 if ip else None, "drift_log": []}

db = {"version": 1, "profiles": [
    prof("claude", "Claude 主号", "anthropic", "203.0.113.7"),
    prof("dup_a", "Dup", "openai", "203.0.113.8"),
    prof("dup_b", "Dup", "openai", "203.0.113.9"),
    prof("other", "Other", "openai", ""),
]}
(data / "ai_accounts.json").write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")

def bs(port, profdir):
    return ("@echo off\r\nchcp 65001 >nul\r\n"
            "rem 由 Moor 生成：这个窗口只走 127.0.0.1:%d，配置目录独立\r\n"
            'start "" "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" '
            "--proxy-server=http://127.0.0.1:%d --user-data-dir=%s --no-first-run\r\n"
            % (port, port, profdir))

bs_dir = (br).as_posix()
(data / "launchers" / "browser-Claude-主号.cmd").write_text(bs(17891, bs_dir + "/Claude-主号"), encoding="utf-8")
(data / "launchers" / "browser-dup.cmd").write_text(bs(17892, bs_dir + "/Dup"), encoding="utf-8")
(data / "launchers" / "claude-Claude-主号.cmd").write_text(
    "@echo off\r\nchcp 65001 >nul\r\nrem ===== 由 VPN Tray 生成：只对本次会话生效 =====\r\n"
    "set HTTPS_PROXY=http://127.0.0.1:17891\r\nclaude %*\r\n", encoding="utf-8")
(data / "launchers" / "mine.cmd").write_text(
    "@echo off\r\nset HTTPS_PROXY=http://127.0.0.1:17891\r\nmy-own-tool %*\r\n", encoding="utf-8")
print("ok")
