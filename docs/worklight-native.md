# 工位补光记忆灯 · 怎样复核原生样例

**五组实导的制造复核均受阻。** 这是一块 58 × 34 mm 双层原型验证板。每组都能复查保存、异目录重开、图板严检与同次七项导出。检查程序离线读文件。表中电盘含不实装件的铜盘，定位孔另计。两项手工错误与两种膏窗注错另列。

| 代号 | 来源与操作 | 实装 / 位置 | 电盘 | 线段 / 过孔 | 实导顶膏 / 应印 |
|---|---|---:|---:|---:|---:|
| WP | 首版 | 20 / 21 | 84 | 136 / 22 | 75 / 75 |
| WPT | 由 WP 手调并锁定 | 20 / 21 | 84 | 130 / 22 | 75 / 75 |
| WM | 由 WPT 新增 Q2、R8、C7，移动 J2 | 23 / 24 | 91 | 152 / 27 | 82 / 82 |
| WD | 由 WM 撤装三件，保留铜和孔 | 20 / 24 | 91 | 152 / 27 | 75 / 75 |
| WU | 由 WM 另取副本，撤装后漏禁膏 | 20 / 24 | 91 | 152 / 27 | 82 / 75 |

## 读一组证据

从包根执行。`plan`、`check` 与 `guard` 只需要 Python 标准库。几何命令在已装妥本包几何依赖的环境中运行。下面以 WD 为例，换组时一条命令里的代号都要同步修改。

~~~text
python -B -X utf8 -S emr.py plan examples/plans/WD.json
python -B -X utf8 -S emr.py check examples/plans/WD.json --project examples/WD/native/project/project.eprj3
python -B -X utf8 emr.py inspect examples/WD/inspect.json --full
~~~

三条均应退出 1。前两条保留缺价、故障工况与独立保护的未证项。真实首批费用和预算余量未知。`check` 的“板图对账”分开读，WP、WPT、WM、WD 通过，WU 因七盘误印不符。J1 的 12 个贴片盘机贴，4 个外壳槽手焊。J2 的 5 个裸触点保留坐标且不派装。即使 BOM 相同，版次错配或夹入其他版次的制造包也要拒绝。

`inspect` 的 `complete` 表示已完成检查。循 `stages.intake` 查首存和重开、父工程与装配证据，循 `stages.metal.terminals` 查扣钻后的逐盘连通，循 `stages.assembly.worklight.pads` 查逐盘开窗。原生严检通过且零飞线。实导未见断短、近重叠、丝印压膏或压阻焊开口。各态仍有以下工艺报项。

- `WP_MASK_RADIAL` 共四项。J1.NP1、NP2 各面开口都是 512 边闭合轮廓。包络宽高虽均为 0.68 mm，从实际孔心量至边段所得最小径向扩量约 0.039987946478 mm，比 0.04 mm 少约 0.000012053522 mm。
- `WP_J1_PROCESS` 一项警告。定位孔至相邻铜盘约 0.200099990002 mm。至邻线最近约 0.313554908417 mm，原生要求 0.29972 mm。壳槽环原生尺寸折合约 0.14999999972 mm，较名义 0.15 mm 小约 0.00000000028 mm，实导约 0.15 mm，未证明有余量。

- C3.2 阻焊开口到同网过孔外环实导约 0.085 mm，需另核套准与盖油。参见[定位孔计量与工艺边界](radial.md)。

## 查父版与改动范围

~~~text
python -B -X utf8 -S emr.py guard examples/guard/WP-WPT.json
python -B -X utf8 -S emr.py guard examples/guard/WPT-WM.json
python -B -X utf8 -S emr.py guard examples/guard/WM-WD.json
python -B -X utf8 emr.py compare examples/WPT/inspect.json examples/WM/inspect.json --full
python -B -X utf8 emr.py compare examples/WM/inspect.json examples/WD/inspect.json --full
~~~

前三条退出 0。16 组锁对应 28 条原生记录，另跟踪手调线 `HAND_D3:0`。手调保留原有 7 组并新增 9 组，后续 16 组全保留。WM 将 J2 五针沿 +X 各移 2.54 mm，U1.8 由独立空网改接 AUX。旧治具会有一针落空、四针错网，禁止沿用。

WM 派生的两组装配变体，板头和索引版本相同，`guard` 明列 `version_advanced=false`。校验父工程全树、两端保存与重开、同次导出，以及板与图页逐行差分。两个文件各限三件的六处实装属性变化，WD 每份另有七行焊盘的双面膏层扩量变化。其他改动、未改变的副本和错父均拒绝。手调与移动版仍要求版本前进。

后两条退出 1。两组均为 `direct` 且 `comparable=true`，两端分别保留工艺报项。见 `changes.manufacturing`，前组增加七窗，后组仅撤同七窗，后组的两面铜、钻孔、槽、阻焊和丝印实形相同。

## 复跑拒绝样例

~~~text
python -B -X utf8 -S emr.py guard examples/guard/WPT-conflict.json
python -B -X utf8 -S emr.py guard examples/guard/WPT-drift.json
python -B -X utf8 -S emr.py guard examples/guard/WM-WU.json
python -B -X utf8 emr.py inspect examples/WU/inspect.json --full
python -B -X utf8 emr.py compare examples/WM/inspect.json examples/WU/inspect.json --full
python -B -X utf8 -m emrgeo.wp_fault examples/WD/inspect.json
python -B -X utf8 -m emrgeo.wp_fault examples/WD/inspect.json --translate-only
~~~

七条都退出 1。前两条分别把 J2.1 指向 (43, 11) mm，侵入 S1 锁区 10.88 mm²、净距短缺 0.50 mm，以及在独立故障副本把锁定的 SET 改成 SET!。可查 `rollback` 的原件与回退副本摘要。

WU 与 WD 的两张 BOM、mm 和 mil 坐标分别逐字节相同。WU 的真实顶膏仍有 82 窗，误印 Q2.E1、Q2.E2、Q2.C、R8.1、R8.2、C7.1、C7.2。见 `stages.assembly.inventory.dnp_paste`。比较时后版证据不符，报告 `after_evidence`，不生成差分。

最后两条先核 WD 原件，再仅在内存注错，各保留 75 次闪绘和 75 个连通区域。均漏印 F1.1。默认换成 Q1.E2 的 1.10 × 0.80 mm 光圈，在 Q2.E2 误印。`--translate-only` 只平移 F1.1 的 1.78 × 3.15 mm 原窗至 Q2.E2 中心，实际盖到 Q2.E1 和 Q2.E2 各约 0.88 mm²。原件、回读和证明均不改写。

仅作本地原型验证。工厂承认图、公差、钻偏、套准、焊接及首件未证。不得据此锁料、推进正式布局布线、建议打样或放行。
