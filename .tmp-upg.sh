#!/usr/bin/env bash
set -u
ROOT="C:/Users/ayuan/AppData/Local/Temp/moor-upg"
cd "$ROOT" || exit 1
export MOOR_NO_TRAY=1 MOOR_BROWSER=1
./Moor.exe --quiet > run.log 2>&1 &
PID=$!
for i in $(seq 1 80); do curl -sf --noproxy '*' http://127.0.0.1:7911/api/state -o state.json 2>/dev/null && break; sleep 0.5; done
python - <<'PY'
import io, json
from pathlib import Path
s = json.load(io.open("state.json", encoding="utf-8"))["state"]
for p in s.get("profiles", []):
    print("profile", p["id"], "port", p.get("port"), "ago", p.get("in_use_ago"))
print("browser dirs:", sorted(x.name for x in Path("data/browser").iterdir()))
for f in sorted(Path("data/launchers").iterdir()):
    t = f.read_text(encoding="utf-8", errors="replace")
    ud = [w.split("=", 1)[-1] for w in t.split() if w.startswith("--user-data-dir")]
    print("---", f.name, "| webrtc:", "force-webrtc" in t, "| dir:", ud[:1], "| markerMoor:", "由 Moor 生成" in t, "| markerVPN:", "由 VPN Tray 生成" in t, "| anthropic:", "ANTHROPIC_BASE_URL" in t)
PY
curl -s --noproxy '*' -X POST http://127.0.0.1:7911/api/quit -d '{}' >/dev/null
wait $PID 2>/dev/null
echo "--- cookies kept:"
for d in data/browser/*/Default/Cookies; do echo "$d -> $(cat "$d")"; done
echo "--- log:"
grep -a -E "目录|脚本|搬|重写|迁移" run.log | head -8
