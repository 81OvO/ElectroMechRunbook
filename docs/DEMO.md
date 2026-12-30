# 0.4.0 离线演示

## 双机位触发转换板

按[首次运行](../README.md)确认解释器，在工具根执行。前四条只用标准库，预期依次退出 0、0、0、1。第四条应拒绝旧治具。最后一条需要[几何依赖](../requirements-geometry.txt)和一个尚不存在的输出目录，正常复现退出 0。

~~~sh
python -B -S emr.py --version
python -B -S trigger_cost.py
python -B -S emr.py guard examples/guard/AP-AM.json
python -B -S emr.py guard examples/guard/AP-fixture.json
python -B trigger_demo.py trigger-run
~~~

1. 先看 [AP → AM](TRIGGER.md) 的 J4 东移和两路交叉。打开 trigger-run/commands.json，核每步参数、预期与实际退出码。读 inspect-AM.json 的 signals 和 metal 阶段，再对照 guard-AP-AM.json 的锁项。
2. 并排查看 AD.html 和 AU.html。实装均为 14 件，只有 AD 撤去四窗。回到 inspect-AU.json 查看 assembly 阶段，核 [AD 实装过滤表](../examples/AD/machine.csv)。原始坐标禁止直接贴装。
3. 核 plan-AD.json 的未知费用与 simulated.json 的模拟账。四份报告都应保留费用阻塞。脚本退出 0 仅表示复现了[预期结果](ACCEPTANCE.md)，输出目录已存在或复现异常退出 2。重试另取新目录。

## 工位补光记忆灯 · 方案 A

#嘉立创EDA AI生态热身赛

> 工作台变暗时给个提示，断电后可以重新学习。第二路传感器以后再装。能否保留铜盘、先撤锡膏？如果有一个回流孔失效，又会怎样？

**先停用旧治具。** J2 右移后，一针落空，四针错网。原地针会落到 SWDIO，禁止接改版通电。原型缺真实整单费用、工艺受理和首件验证。所有演示均只读，程序不联网，不调用 EDA。使用随包已重开的工程和同版实导文件。真实操作、人工复核和实际录屏须另行留证。

## 一次运行

从含 `emr.py` 的目录运行。使用已备好 [NumPy 与 Shapely](../requirements-geometry.txt) 的 Python 3.12 环境。第一行完成全部镜头。第二行可选，跳过检具窗口，费用和逐针仍核。单独执行任一行，预期退出 0。

~~~sh
python -B -X utf8 demo_walkthrough.py
python -B -X utf8 demo_walkthrough.py --no-fit
~~~

[统一 Skill](../skills/electromech-runbook/SKILL.md) 对应以下五组镜头。脚本逐行回显实际命令与退出码，再核对结果字段。总退出 0 表示预期结果及拦截都重现，1 表示结果不符，2 表示输入、调用或依赖异常。单步详查时直接执行下表命令，保留原始输出。走查时间以现场为准，画面建议按以下顺序停留。

| 镜头与画面 | 根目录命令 | 预期退出 | 讲解与检查位置 |
|---|---|---:|---|
| 1 · 在[同尺度板图](../examples/worklight/cam/worklight.svg)圈出 J2 与第二路 | `python -B -X utf8 -S examples/worklight/costfit/audit.py --no-fit` | 0 | 核五态实装、备损、失供回退与旧针。原计划逐态各退 1 |
| 1 · 打开 WM 原计划 | `python -B -X utf8 emr.py check examples/plans/WM.json --project examples/WM/native/project/project.eprj3` | 1 | 23 位、16 行仅报价，价格与供货不足以定版，保留空值 |
| 2 · 显示合格件与应交件 | `python -B -X utf8 emr.py check examples/worklight/delivery-ready.json --project examples/WM/native/project/project.eprj3` | 0 | 同一 23 位实装，模拟交足概率超过 99% |
| 2 · 仅提高概率门槛 | `python -B -X utf8 emr.py check examples/worklight/delivery-risk.json --project examples/WM/native/project/project.eprj3` | 1 | `delivery.issues` 有 `RISK_SHORT`，仍能看到期望全费 |
| 3 · 首存与模拟手调 | `python -B -X utf8 emr.py guard examples/guard/WP-WPT.json` | 0 | 脚本模拟移动与锁定，留一条手调线 |
| 3 · 撞锁 | `python -B -X utf8 emr.py guard examples/guard/WPT-conflict.json` | 1 | `LOCK_CONFLICT`，J2 目标占用 S1 锁区 |
| 3 · 原件漂移 | `python -B -X utf8 emr.py guard examples/guard/WPT-drift.json` | 1 | `ORIGINAL_TEXT`，SET 变成 SET!，保留编辑并重核父版 |
| 3 · 从已核父版加第二路 | `python -B -X utf8 emr.py guard examples/guard/WPT-WM.json` | 0 | 16 组保护、28 条锁定记录。J2 向右 2.54 mm |
| 3 · 先撤装 | `python -B -X utf8 emr.py guard examples/guard/WM-WU.json` | 1 | `WP_PASTE` 指出 Q2、R8、C7 七处 |
| 3 · 从 WM 另派生 WD | `python -B -X utf8 emr.py guard examples/guard/WM-WD.json` | 0 | 撤三件、保留铜盘与 AUX、逐盘禁印。固件应禁采 PA1 |
| 3 · 查 WU 实导 | `python -B -X utf8 emr.py inspect examples/WU/inspect.json --full` | 1 | 82 窗，含七处残膏，另有四处阻焊不足 |
| 3 · 查 WD 实导 | `python -B -X utf8 emr.py inspect examples/WD/inspect.json --full` | 1 | 75 窗，撤装位零膏窗，四处阻焊不足仍在 |
| 3 · 窗数陷阱 | `python -B -X utf8 -m emrgeo.wp_fault examples/WD/inspect.json` | 1 | 内存注错，仍有 75 窗，漏 F1.1，误印 Q2.E2 |
| 4 · 回到 WM 查供回与孔束 | `python -B -X utf8 emr.py inspect examples/WM/inspect.json --full --current examples/worklight/current-ready.json` | 1 | `stages.current.status=pass`，总检查仍有四处阻焊不足。看 `elapsed_s` 实际耗时 |
| 4 · 仅降低假设孔限 | `python -B -X utf8 emr.py inspect examples/WM/inspect.json --full --current examples/worklight/current-open.json` | 1 | 新增两条 `VIA_OVER`，其余原报保留 |
| 5 · 可选，旧检具顶窗 | `python -B -X utf8 emr.py fit examples/worklight/costfit/fit-old.json` | 1 | 边隙 −1.94 mm，短缺 2.34 mm |
| 5 · 可选，窗口同移 | `python -B -X utf8 emr.py fit examples/worklight/costfit/fit-moved.json` | 0 | 名义边隙 0.60 mm，针压、方向、隔离与整壳仍待验 |

## 镜头 2 的账怎样算

[原计划](../examples/plans/WM.json)保留全部未知项。两个 [delivery-v1](delivery.md) 情景沿用 WM 的 5 片板、3 套实装、完整订货码、备损、起订和工艺需求。仅在模拟中假设各项保护及故障验证成立、可供 1000 件、交期 7 天，设单套净用 40 元、首次支出 300 元为练习限额。这些条件没有实证，用户没有据此给出预算。原始核价继续受阻。

- 以 [2026-12-29 数值情景](../examples/worklight/costfit/simulation.json)中档汇率 7.2 换算，按每颗四舍五入至整数分，最低 1 分。与[原合计](../examples/worklight/costfit/README.md)按行取整的口径分开。模拟单套净用 32.26 元，货款 151.82 元，运费 24 元，装配 10.14 元（69 个放置、12 个补焊点及三套耗材），开机、钢网、检具及 8% 附费合计 62.15 元。测前首次支出 248.11 元。另加板费及板运 23 元。
- 每套初测 2 元。假设首检通过率 90%，不合格品返修一次 6 元、复测 2 元，返修成功率 50%。期望返修 0.3 件，合格 2.85 件。全费 248.11 + 23 + 6 + 0.3 × 8 = **279.51 元**。初测只计一次。长期每合格件 98.07 元。应交 2 件，超额不结转，每交付件长期均摊 140.27 元，实收未知。
- 假设三件相互独立，终检合格概率均为 0.95。至少两件合格的概率为 0.95³ + 3 × 0.95² × 0.05 = **99.275%**。[正例](../examples/worklight/delivery-ready.json)门槛 99%，[反例](../examples/worklight/delivery-risk.json)门槛 99.5%。确认 `observed=null`、`release=false`。

## 镜头 4 的电流从哪里走

[正例](../examples/worklight/current-ready.json)与[反例](../examples/worklight/current-open.json)均绑定 WM 的 proof 与制造包摘要。固定端口实验 `WM_USB_PORTS` 由工具独立指定。仅作文件推演，假设 J1 单侧接触，F1.1 与 D1.A 之间有唯一假想直流负载。此负载不在原板 BOM 中，不代表 TVS、保险丝、整机或真实 USB 使用工况。不得按此接线或上电。

1. 供电从 J1.A4+B9 至 F1.1。VBUS 是顶层同岛直连，无过孔。回流从 D1.A 经 v3、v4 到同一底地，再经 **J1.SH1 共用镀槽** 到 J1.A1+B12。两孔中心分别为 (21.15, 1.85)、(24.65, 1.85) mm，孔径均 0.30 mm。其余地孔不能凑作并联支路。
2. WM 专用 `bundle.common_slot` 与 `common_via` 互斥。逐个核对四个镀槽和所有 GND 圆孔，在扣钻图形上复核完整孔壁。近端岛的跨层连接必须恰好是这两个孔。共用镀槽计入共用回阻，始终承受该情景总回流。未核其开路、热容量、接点及外部壳体旁路。缺阻值、漏孔、混岛、孔位漂移、错版均不出工况数值。
3. [current-v1](current.md) 假设 40 °C，单一 100 mA 负载，共用供、回、接触各 2 mΩ，v3、v4 含独占引线分别为 2、3 mΩ。正常分流 60、40 mA，总降 720 µV。v3 或 v4 开路后存活孔承担 100 mA，总降分别为 900、800 µV，都在 1000 µV 内。每孔假设限值从 100 降至 80 mA，正常仍满足，两个开路工况各超 20 mA。未实测镀厚、压降、温升或故障响应。
4. 结束时返回[工作单](WORKLIGHT.md)。本例 J1 定位孔双面[实导直边](radial.md)最小外扩约 0.03998795 mm，保留四处 `WP_MASK_RADIAL`。另看 `WP_J1_PROCESS`，槽环名义 0.150 mm 零余量，定位孔邻铜约 0.2001 mm。C3.2 阻焊至过孔环约 0.085 mm。严检与工艺结果分列，均不能替代工厂受理、实物和首件。
