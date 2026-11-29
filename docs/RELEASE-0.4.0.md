# Moor 0.4.0

> 0.3.3 解决了「锁好之后怎么真的用上」，但它只告诉你「30 天漂了 4 次」——
> 什么时候漂的、从哪个 IP 漂到哪个 IP、当时走的是哪个节点，全是黑箱。
> 0.4.0 把这段历史摊开：详情页一条 30 天曲线，加一份逐条可以回查的清单。

## 下载

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| Windows x64 | `Moor-0.4.0-win64.zip` | 解压即用，数据目录就在 exe 旁边 |
| macOS / Apple Silicon | `Moor-0.4.0-macos-arm64.zip` | CI 构建；第一次打开要右键 → 打开 |
| macOS / Intel、Linux | 暂不发包 | 从源码跑：`pip install requests pyyaml`，把 `mihomo` 放进 `bin/`，`python run.py` |

校验（`sha256sum -c` 或 `shasum -a 256` 对照）：

```
d019426a8b3b7f6eaf80821fb11627cb558873f27a8282b25dda823316b53aa2  Moor-0.4.0-win64.zip
4c70bc159ec3c5fa9e1ac4662df6ccd3b0f49de731b761fdba83bb3f7de20fda  Moor-0.4.0-macos-arm64.zip
```

## 这一版新增

**漂移记录（详情页）**
- 30 天柱状曲线：一根柱一天，越高说明那天漂得越多；悬停给出日期与次数。
- 逐条清单：`几分钟前 · 旧 IP → 新 IP · 漂移 / 解锁 / 解除分锁`，悬停显示当时走的节点。
- 简单档显示最近 2 条，专业档 8 条；再往前的折叠成「还有 N 条（档案里只留最近 200 条）」。
- 没有记录时明说「还没有记录 —— 出口没变过」，不留空白。

**后端**
- `aiaccounts.drift_hist()`：按**日历日**分桶出 30 天（从今天往回铺），不碰 `mktime`。
- `aiaccounts.drift_entries()`：最新在前的归一化事件（`ts/from/to/node/why/kind`）。
- `aiaccounts.drift_total()`：与曲线同一算法的总数。
- `state.profiles[]` 新增 `drift_hist` 与 `drift_log`；曲线和清单都在后端算好，界面只画。
- 档案里保留的漂移记录从 20 条提到 **200 条**（≈ 一个月真实用量），否则一天的两次就把原料挤掉了。

**口径**
- **解锁不算漂移**：`unlock`（主动解锁）与 `svc`（解除分锁）单独归类，曲线和 `drift_30d` 只数真漂移。
- **脏日志不再让界面白屏**：旧 `drift_count` 直接 `int(e.get("ts"))`，混进一个 `null` 就 `AttributeError` → state 500 → 整页空；现在逐条校验类型。

## 升级注意

- 直接覆盖旧目录即可；`data/` 保持原样，档案、画像、纯净度缓存都不用重做。
- 老档案里的 `drift_log` 会原样读出来：以前只有 20 条，之后的记录开始累积到 200 条。
- 解锁与解分锁的历史也会出现在清单里（标成「解锁 / 解除分锁」），但**不计入**曲线。

## 已知限制

- 曲线只到「天」，没有按小时的细粒度；一天内的多次漂移在这一层看不出先后（清单里能看）。
- Windows 包只做 x64；macOS 只出 arm64（Intel 与 Linux 仍从源码跑，没在真机验证过内核唤醒）。
- 托盘图标的真机安装路径仍只有单测覆盖，确认请跑 `python tools/tray_smoke.py`。

## 测试

```
.venv/Scripts/python.exe -m pytest tests -q     # 533 passed, 4 skipped
node --check ui/app.js ui/i18n.js               # UI 无构建，只做语法检查
```

新增 `tests/test_drift.py`（20 例）：事件归类（漂移 / 解锁 / 解除分锁）、清单顺序与条数上限、日历分桶边界（末桶是今天、窗口外忽略、天数夹 1–90）、总数与分桶一致、state 暴露、脏条目容错、界面接线。

界面另跑过无头 Chromium 冒烟：30 根柱与高亮根数、暗色配色、英文切换（`4 drift(s)`、`node at the time`）、无横向溢出。
