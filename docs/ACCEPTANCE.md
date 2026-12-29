# 0.2.0 目标、证据与未覆盖项

[运行入口](../README.md) · [需求和选版](DECISIONS.md) · [原生证据](native.md) · [Agent Skill](../skills/electromech-runbook/SKILL.md)

本表记录原创例题能复现的结果。三例依次在同一块照度板上完成。另有四层压力例和可选结构模型。证据止于原生工程、导出文件和离线模型。原立项对应关系仅作核对，未据此认定评审目标已变更或计算赛事完成率。

## 甲　从需求到首板

| 核验项 | 本包可复核的行为 | 限制与人工复核 |
|---|---|---|
| 1a　澄清需求 | [设计选择](DECISIONS.md)列出主控、上拉、触点、装配与批量。按两线条件区分全装和禁印 | 输入为固定例题。Skill 辅助生成约束，未实现任意自然语言到整机的一键生成 |
| 1b　架构选择 | 比较自制采集端、另一种封装和模块。独立合成例 `architecture` 在无明确预算时仍给出同约束成本对照 | 架构选择还需实物和同口径报价。候选替换件未经验证不能直接写入原图 |
| 2　选料 | `precision`、`precision-tight`、`precision-blocked` 分别演示可用普通件、保留专用规格和缺货仍不可放宽条件 | 只检查输入的兼容要求与极限参数。不核完整数据手册与真实保护能力 |
| 3　可得性与支出 | [计划](plan.md)按整批聚合、实点、预留、损耗、起订、整包、价档和按店运费计算。`lot` 演示合店对照 | 不访问库存系统。价格、日期、交期与可订状态均为示例 |
| 4　同版核价 | [A 的计划](../examples/plans/A.json)同 [A 的 BOM](../examples/A/native/bom.csv) 实装四位。缺货时板图对账仍可通过，整体拒绝。改店后重新计算总额和增量 | 不以费用增量为零、板费优惠或 DRC 通过代替总额判断 |
| 5　原生首板 | [A 首存和重开](../examples/A/native/proof.json)均为原理图严格 0 项、PCB 严格 0 项、飞线 0。14 盘、37 段、4 个多端网全通，未见断短 | 原生脚型、受光方向、焊盘、光窗、供电与总线要另核。无完整主控、显示、外部防护或实机验证 |

## 乙　从同一原件改版

[改版保护](guard.md)按已保存的工程目录及登记摘要比对。[M 的原生证据](../examples/M/native/proof.json)记录父版。检查时请区分原生对象 ID 和几何形状，两者各有用途。

| 核验项 | 可复现读数 | 拒绝与回退 |
|---|---|---|
| 乙 1　接口移位 | J1 的 X 从 7.73 到 10.27 mm。锁定 U1，保留手调文字和 20 段原生线，另删 17 段、补 17 段 | `conflict` 请求右移 7.62 mm，最右侧超出板边 1.96 mm。`drift` 的当前板源偏离登记原件。两者均退出 1，核验回退副本但不覆盖当前文件 |
| 同口径前后比较 | A→M 的走线总中心线长约 51.1100→50.9361 mm，同层异网线段最小名义边距约 0.6051→0.3703 mm。两版全体异网实铜最小净距均为 0.3200 mm | 走线变短同时局部间距缩小。M→B 保留 37 段。A→B 只比较同工程快照，无法当作一次直接改动。A 对 M4 拒绝计算差值 |
| 仍需人工确认 | 改版仅覆盖示例的已保存对象、允许范围与锁定保护 | 未保存编辑、并发写入、任意合并、新增采集通道和自动恢复不在此验证范围。原件漂移时先另存当前更改 |

## 丙　同板装配与制造

| 核验项 | 文件级结果 | 限制与人工复核 |
|---|---|---|
| 1a　切换装配 | [B 重开](../examples/B/native/proof.json)的全量坐标 5 位，实装 U1、C1 两位。M→B 顶阻焊保留 14 窗，顶膏 10→6，铜和丝印的有效绘图保持。B 有两只不装件，残膏 0 窗 | J1 裸触点全程无须实装。钢网厚度、吸取点、角度、机台和焊接须另核。只改图或只更新 BOM 都不足以确认禁印 |
| 1b　表格保真 | [导出核对](check.md)读取带 `FF FE` 的 UTF-16LE 制表符文本。逗号错分、前导零丢失、位号尾号变化均拒绝 | 不将数字外观的料号转换成整数。全量贴装坐标不能直接发给机台 |
| 2　制造检查 | [同版绑定](intake.md)、[扣钻实铜](metal.md)、[工艺与差分](process.md)按阶段给出状态。原报在 `stages.intake.raw_drc`，几何失败不会被其他阶段成功覆盖 | 只适用于已支持的工程记录、图元和输入结构。核实来源和摘要，复查丝印可读性、工艺公差、热孔、回流和实际装配。摘要不能证明资料来自可信来源 |

### 原创四层例

[M4 的证据](../examples/M4/native/proof.json)包含原生保存和重开。两阶段严格图板均无报项，飞线为 0。实导复算为 247 盘、175 段、77 个贯孔，23 个多端网全部连通，另有 152 个单脚网。没有检测到断短或近重叠。1 对差分沿顶层走线，按本例 0.400 ± 0.025 mm 中心距筛查，同行长度 17.2 mm，双臂轴线投影缺地合计 0 mm。该对没有换层，不能据此判断换层回流。全板 26 个非地孔在 2.5 mm 内各有符合条件的地孔。

球阵只接入 196 个球位中的 44 个。部分电源、时钟和启动外围缺失。此例仅用于多层几何检查，不能推断 MCU 可以启动、实物阻抗合格或实际载流满足要求。照度板无钻孔、无差分，信号阶段显式标为不适用。

## 原立项三项对应关系

[结构校核](fit.md)可单独关闭，不影响甲乙丙。只有第一行的板上接口位置取自本轮实际改版。所有窗口、外壳和支撑尺寸均为假设，未交付原三款产品的实体外壳或实测数据。

| 原目标 | 正例 | 反例与差值 |
|---|---|---|
| 温湿度显示板移接口后开孔对位 | A→M 的 J1 裸触点及模拟检具同移 2.54 mm，保留间隙 0.60 mm | 沿用旧窗口中心偏差 2.54 mm，所需间隙差 2.34 mm。另有合成侧壁开孔对照 |
| 电源板高件与顶盖 | 合成平盖模型校核器件顶面和要求净空 | C7 增高后顶面超出盖内面 0.60 mm，计入要求的 0.80 mm 后共差 1.40 mm |
| 机器人控制板孔柱对位 | 合成孔柱对位并保留锁定支撑 | H1 与 P1 轴心差 0.50 mm，超过 0.20 mm 容限。移动锁定柱即使重新对齐也拒绝 |

## 怎么逐项复现

在工具根目录运行。主路径见[快速上手](../README.md)，以下补充命令按组列出。参数和输入文件名区分大小写。预期失败的命令应当分开执行，便于看清每项证据。

```sh
python -B -X utf8 emr.py plan examples/plans/lot.json
python -B -X utf8 emr.py plan examples/plans/precision.json
python -B -X utf8 emr.py plan examples/plans/precision-tight.json
python -B -X utf8 emr.py plan examples/plans/precision-blocked.json
python -B -X utf8 emr.py plan examples/plans/architecture.json
python -B -X utf8 emr.py check examples/plans/A.json --project examples/M/native/project/project.eprj3
python -B -X utf8 examples/tables/demo.py comma
python -B -X utf8 examples/tables/demo.py suffix
python -B -X utf8 emr.py compare examples/A/inspect.json examples/B/inspect.json
python -B -X utf8 emr.py compare examples/A/inspect.json examples/M4/inspect.json
```

前 3 条和 A→B 同工程快照对比退出 0。其余退出 1，依次核对缺货、预算与替代条件、同料错版、两种表格损坏和异板不可比。

```sh
python -B -X utf8 emr.py fit examples/fit/side.json
python -B -X utf8 emr.py fit examples/fit/side-shift.json
python -B -X utf8 emr.py fit examples/fit/tall.json
python -B -X utf8 emr.py fit examples/fit/misaligned.json
python -B -X utf8 emr.py fit examples/fit/locked.json
python -B -X utf8 emr.py fit examples/fit/unknown.json
```

侧壁对位退出 0，其余分别因旧窗、高件、错孔、破坏锁定和输入未知退出 1。

[八组制造反例](challenges.md)覆盖错贴坐标、DNP 残膏、丝印压窗、跨版混包、同数断短、近重叠、严格报项和飞线。运行 `python -B -X utf8 challenges.py`。每个故障应在指定环节退出 1，复原后对同一副本重跑退出 0。严格报项和飞线由离线注入产生，保留的是模拟输入。真实图板检查详见各版原报。
