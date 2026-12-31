# 0.8.0 验收范围与复核方法

蓝图目录中的 A、B、Rev 和 beam 是离线合成样例。保留同版脚网、布局和功能层，用自绘符号、简化封装和方向标替换库件及丝印。这四份副本未在专业版重开、严检或重新导出。见[样例与证据边界](build.md#复核附带成果)。数字引脚的错网可能漏检，异形焊盘实际铜边、装配与工艺仍需复核。未验证真实供货、首件或上电安全。

## 一键演示

在装有[几何依赖](../requirements-geometry.txt)的 Python 3.12 环境运行以下命令。每次使用新的输出目录。演示只读本地样例，不用登录商城或启动专业版。

~~~console
python -B -X utf8 emr.py demo --out first
python -B -X utf8 emr.py demo --case all --with-faults --out faults
~~~

第一条预期退出 0。打开 first/index.html，核对 beam 的制造几何、电路报告与底面四个在装膏窗。单独查看板壳正常对照和三种预期拦截，核对移口、撞盖、偏孔的位号和差值。第二条预期退出 1，核对四套样板、额外电路故障和合成库存缺口。两次都要确认 summary.json 中 unexpected 为空、release 为 false。板壳和阶梯价格各有独立的合成输入，不代表样板的实际装配或采购结果。

## 板壳、审图和有源板

- [板壳检查](mech.md)要同时复查正常样本、开孔偏移、换件撞盖和孔柱错位。按位号比对毫米差值，分开记录缺失参数与已确认干涉。俯视和剖面只覆盖输入定义的几何范围。
- 按板壳示例生成 moved.json，移位反例预期退出 1。运行 `python -B -X utf8 emr.py report --interactive --mech moved.json --output review.html`，离线打开[交互报告](interactive.md)检查偏移位号。另按图层和成本示例切换母版、改版和叠加显示，核对图层、缺陷位置、规则筛选与套数和良率试算。分别切到顶面和底面，逐项开关铜、阻焊、锡膏、丝印和共用钻孔。底面按顶视对齐，有源样例应见两颗抑制器、四处正常底膏窗。默认静态页继续禁用脚本。
- [有源板](active.md)按原生建板、连通关系、电路规则和配壳分别核查。原件按新入口重新建板。保存与重开后的图板严检均通过，独立格式各零错误、零警告，保留跨文件提示。初建到同步导出仍有几何微差。板壳检查有一项异形焊盘铜边警告，交互报告仍需人工复核。[随附样例](../examples/blueprints/results/beam/native/)保留脚网和位置，用于离线回归。费用按合成条件试算，未核真实报价、供货、保护能力或实物功能。

双面审图与电路检查分开验收。分别比对 JLCEDA 与 Protel2 加实装 BOM、直接工程输入的电路报项，保留警告及脚网表达差异。原始快照和旧工程留在包外。软件 MIT 不对外部资料另作授权。

## 蓝图、原生工程和制造文件

按[建板说明](build.md)先做离线预审。两块原创板及一次改版的原件在专业版 4.1.128.eafc08c8 保存、重开后的图板严格检查均无报项，飞线为零。改版时先在关闭的工程副本中补写嵌入封装的焊盘参数，再经专业版改实装、移位、重铺、保存、重开和导出。该步骤未直接修改制造文件。R4 上移 1 mm，C1 撤装后顶膏去掉两窗，原始坐标表仍列 C1，派装须按实装 BOM 排除。

四套原件分别核对保存和重开后的 PCB、原理图格式。错误和警告均为零，跨文档引用提示仍保留。原始建板快照的格式错误与原件修整结果分列。未核实物功能、工艺合格性或安全使用。成本按合成条件比选，预算余量未知。

### 装配柱与实铜边界

A、Rev 的底层和 B 的两个内层曾有 8 处铺铜进入柱禁布投影。将柱法兰半径 2 mm 加 0.25 mm 余量，逐孔逐层比对同版 CAM。首版铜边距孔心约 1.356 mm，进入禁区约 0.894 mm。两角局部避让后，原 8 处各余约 0.25 mm，四板 20 个孔层组合均无重叠。地过孔仍在连通铜区。这个检查按层投影，不能由内层投影推断实物碰撞或回流性能。

直接读取工程时，mech 对 A、B、Rev、beam 分别保留 2、2、3、1 项提示。工程直读和同版 CAM 实铜复核的输入不同。工具退出 0 仍要读报项，不能用整板通用检查替代装配柱禁布检查。

## 复核新输入

**数字端子要另核网络。** 在独立反例里，把明确标作 Vin 的 U1 输入接地，电路规则能拦截。只将数字端子 J1.1 所在网络改成 GND，电路语义检查仍会通过。请将端口定义与预期脚网逐项对照，不能仅看 circuit 的退出码。

先查[通用几何与改版](general-geometry.md)和[电路语义](circuit.md)。同一设计要分别保留网表与 BOM、几何层与钻孔、父子版与锁定规范的原报和退出码。未识别层、网络、电源角色或装配信息按缺口记录。下文各代演练的固定样本范围仅适用于对应入口。

在 Python 3.12 和几何依赖齐备的环境运行 `python -B -X utf8 -m unittest discover -s tests -v`。在中文 Windows 下用 `-X utf8=0` 替换 `-X utf8` 并确认系统默认编码确为 CP936。两种编码均应保留上阶段全部 1,228 个测试标识，并覆盖本次新增用例。比对两份完整的测试清单。逐项核对标识，不允许失败、错误或跳过。

在工具根依次执行以下纯标准库命令，保留上阶段 635 项并复核新增的标准库用例。Revision 的 14 项依赖几何库，仅计入全测。

~~~console
python -B -S -X utf8 -m unittest discover -s tests -p "test_supply*.py" -v
python -B -S -X utf8 -m unittest discover -s tests -p "test_circuit.py" -v
python -B -S -X utf8 -c "import sys,unittest; sys.path.insert(0,'tests'); unittest.main(module=None,argv=['unittest','-v','test_blueprint.Blueprint'])"
python -B -S -X utf8 -m unittest discover -s tests -p "test_mech.py" -v
python -B -S -X utf8 -m unittest discover -s tests -p "test_active.py" -v
python -B -S -X utf8 -m unittest discover -s tests -p "test_interactive.py" -v
python -B -S -X utf8 -m unittest discover -s tests -p "test_polish.py" -v
python -B -S -X utf8 -m unittest discover -s tests -p "test_native_review.py" -v
python -B -S -X utf8 -c "import sys,unittest; sys.path.insert(0,'tests'); unittest.main(module=None,argv=['unittest','-v','test_offline_demo.Basic'])"
~~~

## 国内供货

复现包按[供货说明](supply.md)使用合成数据。自动回归和演示不得发起授权。核对单查与批量查询的料号、起订、整包倍数、库存件数和各档适用数量，分别验证替代分组、空组、快照导入和估算。不能把可购数量之间没有可下单规格的区间误报为价格断档。

国内 MCP v1.1.31 的只读联调用的是开发版客户端。预发行包只做离线验证，演示价格与库存均为合成数据。真实返回、价格、库存及授权材料全部留在包外。曾有旧版本在业务调用前停止，不能把离线回归当成在线服务的可用性保证。对未提供的 SMT 库别、销量或发货时效保留未知。国内站按人民币口径试算，非逐项核实结算币种。报价不能证明订单受理、交期或到货。

## 既有工程证据

[运行入口](../README.md) · [补光灯工作单](WORKLIGHT.md) · [Agent Skill](../skills/electromech-runbook/SKILL.md) · [照度板选择](DECISIONS.md) · [照度板与四层工程](native.md)

**先核结论适用于哪份输入。** 补光灯的真实费用、故障实证、工厂受理和首件测量都不齐。文件一致性、物理模型和费用可用性分项判断。每个表格都以本例的原件或明确写明的假设为准。原立项目标仅作对应检查，不推断赛事完成率或立项变更。

**补光灯制造复核受阻。** 每态 J1 的两个定位孔在两面共有四处 `NP_MASK_EXPANSION`。名义要求 0.04 mm，实导最小 0.039987946478 mm，差 0.000012053522 mm。开窗外接框 0.68 × 0.68 mm 不能代表整圆。不要与早期首板的四条 VBUS 线距报项混淆。详见[分阶段读数](WORKLIGHT.md)。

## 0.4.0 复核入口

| 关注点 | 可以重复的检查 | 拒绝或限制 |
|---|---|---|
| 需求与改版链 | [补光灯](WORKLIGHT.md)中 WP 和 WPT 共用物料方案。WPT 记录手调终值，WM 从 WPT 派生。WU 与 WD 都从 WM 撤装，只有 WD 应逐盘禁印 | 分清验证目标与可查原件。缺父版、对象漂移、撞锁或新增未批准差异均停止。不得用总段数或整图外观代替对象核对 |
| 工艺与装配 | 先查 J1 孔到地盘距离和槽环，再看 J2 五裸测盘、逐盘膏层、实装和全量坐标。图纸、工程回读与制造文件各自核对 | 记录名义值、导出实值、下限和差值。原样保留严格检查报项及工艺警告，单列未支持步骤。工具无法证明孔偏差、贴装方向或焊接可达性 |
| [层号](layers.md) | 记录头、正文或两侧一致的整数层号要能回查到文档、对象和活动层。冲突或缺失回到原件查对应行 | 冲突、缺层、非活动层退出 1。类型错（包括显式空值）退出 2。不同版本是否能读取以实件为准 |
| [合格交付](delivery.md) | 合成例投装 21、应交 20。原情景期望合格 20.16，交足概率约 79.56%。低价情景期望 19.95，拒绝 | 加 95% 交足概率下限后原情景也拒绝。概率越界退出 2。只有逐件签收记录能给出实收口径 |
| [逐孔分流](current.md) | 合成例三等孔分 2 A。减至两孔再开路一孔时，总降 16 mV 仍满足给定条件。存活孔电流 2,000 mA，比 1,400 mA 限额高 600 mA | 超限与缺阻值退出 1，非法阻值退出 2。M4 的直流负载和限值为演示假设，未测热升与实际载流 |
| [混装缩样](geometry-extension.md) | 独立合成 P、M、D 的铜盘为 26、33、33，顶膏为 17、24、17。可对照双发射极、裸盘、槽、无铜孔和实例禁膏 | 只能证明指定格式与几何判据。缩样不含真实保存重开，也不得替代补光灯或照度板工程 |

### 双机位触发转换板的判定顺序

在工具根用 Python 3.12 运行 `python -B -X utf8 -m unittest discover -s tests`，全量应至少 600 测。另用默认中文代码页 936 去掉 `-X utf8` 复查，并分开核对[标准库路径与完整演示](DEMO.md)。先审原件及摘要，不在取证目录里改板。下列判据仅适用于[已登记的四份重开样本](TRIGGER.md)。

| 检查 | 预期 | 仍须保留的阻塞 |
|---|---|---|
| plan、check 和含计划的 report | 四态均退出 1。check 中 AP、AM、AD 板图对账通过，AU 不符 | 无真实整单报价、可订、预算余量和故障实证。模拟账不能解除阻塞 |
| guard、compare --full | AP → AM、AM → AD 退出 0，锁项与手调无越权变更。AM → AU 退出 1 | AP-fixture、AP-conflict、AP-drift 各退出 1，分别查旧治具、撞锁、原件漂移 |
| inspect --full | AP、AM、AD 退出 0，逐网扣钻后查连通、间距、参考地、回地、丝印开窗及派装。AU 退出 1，多四窗 | 双面贴装、其他叠层与未登记工程不从本例外推。保留工艺问题和人工复核 |
| 实装坐标 | 各自 machine.csv 和 machine-mil.csv 由 assembly.json 追溯至原始行。正态依次 16、16、14 件 | 原始 21 行不可直用。首件、极性和机台方向未证 |

### 补光灯的判定顺序

沿[同板演示](DEMO.md)核 WM 的模拟交付门槛与回流过孔开路。正例只指局部模型成立，不能抵消[实导阻焊不足](radial.md)。下列五态沿用原存档，填充为 `FILL`。另存的原生 `POUR` 研究不在本包中，不能用这五态证明自动重铺。

1. 在[四轮工作单](WORKLIGHT.md)按轮次送出模拟请求，先问清相对变化与断电处置。取 WP、WPT、WM 和两个装配变体各自的 `native/proof.json`，分别核首存和重开。五份图板的严格原报均无报项、飞线为零。只有手调后的 WPT 可作 WM 父版。WU、WD 都从 WM 派生。
2. 在[同尺度图](../examples/worklight/cam/worklight.svg)定位移动后的 J2，再按网表和实铜确认每针的落点。旧治具地针会接 SWDIO，不得沿用。把开孔检查关掉，仍然要重新核对逐针结果、脚网、实装和费用。
3. 逐行运行工作单的命令，既看退出码也看拒绝对象。撤装未禁印的 WU 和逐盘禁印的 WD 的两种 BOM、两种坐标分别相同。[制造复算](../examples/worklight/cam/README.md)须分辨七处残膏，还要区分漏一窗后移原窗和换小窗。五份工程都保留定位孔阻焊未达名义值的原报。
4. [费用与装配](../examples/worklight/costfit/README.md)的审计退出 0 只表示复现了指定情景、缺项和应有的拦截。每态的真实费用计划仍因缺价退出 1。工厂是否接受、焊接效果、光学与固件表现、保护动作及首件测量各自待证。

下文沿用 LUX-1 三态与 M4 的原始口径。旧例中的 J1 是照度板裸触点，补光灯的 J1 是 USB-C，裸触点为 J2。各自的装配和保护条件不可混用。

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
