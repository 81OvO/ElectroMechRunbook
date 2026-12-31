# 工位补光记忆灯 · 用同一块板练习两次改版

[运行入口](../README.md) · [统一 Skill](../skills/electromech-runbook/SKILL.md) · [验收与边界](ACCEPTANCE.md)

**旧治具禁止用于右移后的板。** 旧地针会接到 SWDIO。真实结算价、可订数量、预算余量、保护实证和首件测量仍缺，只做原型技术验证。保留每次检查的原报与退出状态。费用受阻时不锁料、不推进正式布局布线、不建议打样。

**制造复核仍受阻。** J1 两个定位孔的顶、底面阻焊开口各有一项名义偏差。独立直解得到的最小径向扩量为 0.039987946478 mm，低于 0.04 mm。原生图板严格检查没有报告此项。下表分开记录两种检查，不能用其中一项覆盖另一项。

## 用同一个 Skill 复演四轮

从工具根打开 [electromech-runbook](../skills/electromech-runbook/SKILL.md)，告诉 Agent 工具根的位置。以下为本例编写的模拟请求和澄清词。先关结构扩展，每次只送一轮。用配套样本复演时只读原件，按下文命令查各阶段成果。若要真正修改工程，先核授权、原始版本和回退副本，另用专业版 CLI 保存、关闭、异目录重开，再从同一重开导出。随包历史证据不能为新编辑背书。

### 第一轮　首板

> $electromech-runbook 我想在工作台放一块小板。把灯调好后按住键，让它记住。后来变暗就亮红灯，恢复后亮绿灯。用手边的 USB-C 电源，先算打五片装三套，细小件尽量机贴。

先让 Agent 区分相对变化和绝对照度、断电重学和掉电存储，列出电源、线缆与预算的假设。再给出澄清。

> 按同一光源下相对变暗来做演示，断电可重学。对照两种采光方式，保留供电和故障保护。先给可验的脚网、装配和开销。

看费用计划里的缺项、失供和回退，再看 WP 首板与 WPT 手调后的保存及重开证据。不要把 WP 当成已手调的父版。

### 第二轮　增一路

> $electromech-runbook 在刚才那份已保存、调过按键和灯位的板子上，右边再看一路。调试触点整排往右挪一个针距。USB 口、手调、文字和地标要保留。旧治具能接吗？

回答先指明旧针的落点与风险，再查 WPT 的原件、回退证据和允许差异。按 WM 核实新增支路、J2 的平移、手调保护与增量费用，另试漂移和撞锁。

### 第三轮　减装

> $electromech-runbook 这批右边通道先不贴，也别印膏。沿用双通道那块板的铜、孔和治具。告诉我什么还在，什么从清单里撤掉。

先读 WU，再读 WD。两份都从 WM 独立派生。查真实残膏、七处禁印和两种总数不变的离线错窗。

### 第四轮　只查检具开口

> $electromech-runbook 沿用旧壳开口能放下新检具吗？只校这个动作，再关掉板壳扩展核一遍电气结果。

比较旧窗和移窗的最小边隙。随后关闭结构扩展，重复核实物料、脚网、治具和费用。电气、工艺与工装结论不因开孔合格而改变。

## 实际收件与结果

原生记录来自嘉立创 EDA 专业版 CLI `4.1.128.eafc08c8`。点代号可查工程索引，点证明可查保存和重开记录。每个工程都要保留完整 `native/`，离线命令读取已保存的证据。表中“严格”依次列原理图报项、板报项和飞线数。“多端网”按扣钻实铜计连通数，过孔分表和总钻表中同一孔只算一次。

| 工程 / 证明 | 保存严格 | 重开严格 | 走线 / 过孔 | 多端网连通 | 独立悬空盘 | 顶膏窗 | 独立制造复核 |
|---|---|---|---:|---:|---:|---:|---|
| [WP](../examples/WP/native/project/project.eprj3) · [证明](../examples/WP/native/proof.json) | 0 / 0 / 0 | 0 / 0 / 0 | 136 / 22 | 15/15 | 19 | 75 | 4 处阻焊扩量不足 |
| [WPT](../examples/WPT/native/project/project.eprj3) · [证明](../examples/WPT/native/proof.json) | 0 / 0 / 0 | 0 / 0 / 0 | 130 / 22 | 15/15 | 19 | 75 | 4 处阻焊扩量不足 |
| [WM](../examples/WM/native/project/project.eprj3) · [证明](../examples/WM/native/proof.json) | 0 / 0 / 0 | 0 / 0 / 0 | 152 / 27 | 16/16 | 18 | 82 | 4 处阻焊扩量不足 |
| [WU](../examples/WU/native/project/project.eprj3) · [证明](../examples/WU/native/proof.json) | 0 / 0 / 0 | 0 / 0 / 0 | 152 / 27 | 16/16 | 18 | 82 | 4 处阻焊扩量不足，另有 7 处残膏 |
| [WD](../examples/WD/native/project/project.eprj3) · [证明](../examples/WD/native/proof.json) | 0 / 0 / 0 | 0 / 0 / 0 | 152 / 27 | 16/16 | 18 | 75 | 4 处阻焊扩量不足 |

![从手调首板到新增一路和减装，三块板同尺度，局部放大 J2、七处禁印及错针。](../examples/worklight/cam/worklight.svg)

图仅供定位。各态独立直解均未见断短和近重叠。WM 到 WD 的顶、底扣钻实铜、阻焊、丝印和孔图形无差，顶膏从 72.506 减至 66.406 mm²。七处面积合计减少 6.100 mm²。WU 和 WD 的逐位 BOM、合并 BOM、mm 与 mil 全量坐标四份文件分别逐字节一致，只有对照实际顶膏才能在这两种撤装版本中识别残膏。

### 两种“四处”必须分开核

- **早期首板的四条线距报项。** 调试过程中，第一份整板保存时有 4 条 `Slot Region to Track` 和 15 条 `Connection Error`。重开后连接报项消失，4 条 VBUS 线距报项仍在。孔边至入口走线约 0.26004～0.26007 mm，低于 11.8 mil（0.29972 mm）。保留原孔、盘、线宽和规则，改走线后，随包 WP 的最近孔线距离约 0.31355491 mm。上述初验是过程记录，随包工程为修订件。
- **修订后仍有四处阻焊偏差。** 实导 NPTH 刀径为 0.60 mm。双面共四个阻焊区，每区 512 条直边。虽然包络宽高都是 0.68 mm，但将孔心投影到各段并扣掉孔半径，最小扩量仅 0.039987946478 mm，比名义值少 0.000012053522 mm。保留 `NP_MASK_EXPANSION` 和拒绝结果。不能用外接框或四舍五入的显示值把多边形当成整圆。此为文件名义值偏差，板厂是否能受理、实际套准和首件表现仍未知。

这 20 处开口在 G36 区域内都用 G01 直线表示。理想正 512 边形的弦偏约 6.4004 nm，实导最短距离又少约 5.6531 nm。详见[圆、弧与直边的计量及反例](radial.md)。随包五态保留原生 `FILL`，未换成另存的 `POUR` 研究副本。

### 父版与手调

这里的“手调”指由脚本在原工程副本上实际执行的增量改动。原生对象经过保存和重开核对，尚未在图形界面做人工复阅。

WP、WPT 两种 BOM 分别按字节相同。两份全量坐标表中只有 S1、D3、D4 的位置改变。由专业版命令在工程副本上模拟手调，三个元件和六个随动标记保留各自的原生 ID。检查 `readback.json` 的 `mapping` 和 `lines`，`HAND_D3:0` 仍是原 ID，端点从约 (35.3,7.1) 延伸至 (35.3,6.0)，退去两段旧折线后锁定。原生位置以 4 位小数 mil 保存，D4.x 内存值与重开值相差约 −0.00000126 mm。按字段精度核量差，保留两份原值。

WPT 是 WM 的父版。WM 的 `save.source_project` 绑定 WPT，`pre_save` 记录增加支路后的中间输入，须接上 `save.input_project`。开头曾因直接修改 `PROBE_RST:3` 失败，退回 WPT 独立副本，按准改范围替换受影响的线段。核最终活动对象，旧线、铜区与过孔的删除记录不得重复计入实铜。详查 `U1.8`、`Q2.C`、`R8.2`、`C7.1` 同接 AUX。移动后的 J2 仍按原朝向和针序。

**索引没变，工程内容变了。** WM、WU 和 WD 的 `project.eprj3` 字节相同，板头版号也相同。WU 和 WD 分别在闭合的 WM 副本上先改图页和 PCB 实例，再载入、保存和重开。两种变体的 `pre_save` 末项、`save.input_project`、`save.project` 与重开工程摘要在各自版本内相符。必须再核父工程清单、各态 PCB 和图页的逐件摘要、实际内容差分及七件导出。每份图页和板源中，WU 各改六行实装属性，WD 还分别改七行对应盘的膏扩展。这个同版号现象只限本例两份装配变体，不能据此接受缺少父版或混用导出的文件。

## 从需求到可核对的输入

限定同一光源、同一姿态和顶视窗口。以本次上电后学到的相对读数为准，断电可重学。按键长按，提示配合文字和不同的闪烁节奏，采样时灭灯。设备只提示，不控制灯具。绝对照度、掉电存储、持续过压保护或换光谱时的可比性都需要另做比选。固件行为和实际光路待测。

| 同一约束下的采光方案 | 首板输入 | 改选理由 |
|---|---|---|
| A · 模拟 | 顶视 TEMT6000X01 与上拉、滤波接 ADC。Q1 两个发射极盘分别接地，不能合成一个焊盘 | 在同光谱相对判断可靠的前提下，首批只用一个元件渠道。需测温漂、饱和、遮挡、指示灯串光和故障辨识 |
| B · 数字 | 顶视 VEML7700-TT，经 I²C 读取积分计数，另核两个上拉和去耦 | A 量程或辨识不够时复核。保留真实封装和顶视方向的限制，侧视件不能原位替代。这里只作首板比选 |

### 核价先分清两本账

下表是 **2026-12-29 参考情景**，金额为人民币元。每行都从零备料，打 5 片、装 3 套。假设已有匹配的 5 V 电源、线缆、编程及测试条件。首次未含板一栏含器件、运费、附加费、装配、钢网、测试和工装。另加 5 片板费 15 元及板运 8 元。对比增量不能用于计算退款或旧夹具改造价格。

| 配置 | 每套实装 | 单套实装净用 | 首次未含板 | 含板与板运 | 含板增量 |
|---|---:|---:|---:|---:|---|
| A 单路，WP 或 WPT | 20 | 24.88 | 229.58 | 252.58 | 首板基准 |
| B 单路，纸面比较 | 21 | 28.80 | 286.63 | 309.63 | 较 A 首板 +57.05 |
| A 双路，WM | 23 | 32.25 | 253.87 | 276.87 | 较 WPT +24.29 |
| A 撤第二路，WD | 20 | 24.88 | 229.58 | 252.58 | 较 WM −24.29 |

按完整订货码归并，三套需求另加 10% 向上取整作备损，无经盘点可抵库存。按起订、销售步长和实际购入量取价档。以 7.20 元换算 1 美元，逐行货款四舍五入到分，单套净用汇总后才舍入。以 A 首板为例，单套实装净用原值 24.88320 元，整批需购 638 件。货款 129.61 元，加元件运费 24 元、附加费预留 10.37 元、机贴 3.60 元、壳脚补焊 3 元和其他 62 元，得到 229.58 元。另购三套电源和线的情景要再计 101 元。不能把假设成本写入真实结算价。

- B 与 A 首购相差 57.05 元，其中 40 元来自第二店运费。A 的主控约占单套净用 44.35%，容量、调试和复用收益还应另核。降本不削减独立保护。
- 模拟 C94098 原渠道失供，Q1 要三颗再备一颗，撤回旧价并标缺 4 颗。转店同码，行货款从 29.31 降到 24.48 元，但新增 40 元运费。首次未含板变为 264.36 元，多 34.78 元。两店都失供时总额仍未知。
- 实际 [费用计划](plan.md)需保留未证价格和故障条件。整数分输入不能靠逐颗舍入小数分凑齐。核对各版实装 BOM 后，分别看 `费用状态` 与 `板图对账`。交期、有效期、整单受理、税运、设备限制或预算未证时保留空值和阻塞原因。任何换料、数量、供货和装配变动均要按新版本重新核价。

## 先读版本和对象，再读数字

以下是核对目标。三种装配配置有四份设计快照，WU 另作未禁膏反例。位置数包括 J2 裸触点与撤装件。铜盘数不含过孔和独立定位孔。

| 代号 | 从哪份保存件开始 | 全量位置 / 实装 | 铜盘 / 顶膏窗 | 如何验收 |
|---|---|---:|---:|---|
| WP | 空白关联图板 | 21 / 20 | 84 / 75 | 首次保存和重开，记录调前的按键、两灯、标记与走线 |
| WPT | WP | 21 / 20 | 84 / 75 | 含手调的终值，锁定清单及线段另核。作为双路板的唯一父版 |
| WM | WPT | 24 / 23 | 91 / 82 | 增右侧通道，调试触点及随动标识右移，局部改线和重铺 |
| WU | WM 的独立副本 | 24 / 20 | 91 / 82 | 已撤三件，仍印七盘。应拒绝 |
| WD | WM 的另一副本 | 24 / 20 | 91 / 75 | 三件撤装且七盘禁印，原铜、孔、阻焊和丝印保持 |

### 首板与手调

1. 板框 58 × 34 mm，双层，顶视左下为原点，+X 向右、+Y 向上。J1 只取 5 V，无数据与 PD。A5、B5 分接 CC1、CC2，两只独立 5.1 kΩ 下拉与 D2 两路静电防护。VBUS 经 F1 串联过流保护到 V5F，D1 对地瞬态钳位，U2 稳至 V33。U2.3 的 EN 单独悬空，不能接 V5F 或公共 NC。未连接盘仍需焊接。保护配合、上游异常和电源瞬态未实测。
2. PRI 连接 Q1.C、R5、C5 和 U1.7，Q1.E1、E2 均需各自验到地。按键输入 U1.11，U1.9 和 U1.10 分别接红灯和黄绿灯阴极。首板 U1.8 独立 NC。对照预期逐脚查网，防止图和板同时接错。独立错误副本应能定位 EN 接 V5F、漏 Q1.E2 或 CC1 与 CC2 对调，不能用盘数相等代替。
3. J1 的 16 个触点合为 12 个顶面机贴盘，另有四个接地镀槽补焊，两个 Ø0.60 mm 定位孔不镀铜。壳盘与 J2 五个裸测盘都不印膏。J1 每套只算一次放置，另列四个补焊点。定位孔和裸接点均不计入采购。
4. S1、D3、D4 沿 +X 各调 0.25 mm，到 (46,11)、(36,6)、(40,6)。核八个随动铜盘、六个标记、真实线段的层、网、宽和折点。保护范围为四个元件 J1、S1、D3、D4，十项文字、极性及地标，板框和 J1 孔槽两组，共 16 项。每个逻辑键都要找到对应原生对象与锁态。线段留证另算。

**窄余量要保留原始精度。** J1 两定位孔到相邻外侧地盘的名义净距均为 √(0.01² + 0.50²) − 0.30 ≈ 0.20009999 mm。比局部 0.20 mm 筛选下限多不到 0.1 µm。四槽的短径 0.60 mm、外铜宽 0.90 mm。原生文件量得最小槽环约 0.14999999972 mm，较 0.15 mm 少约 0.00000000028 mm，保留量化负差警告。实导环宽按 0.15 mm 计，名义余量为零。局部例外不推广到其他孔铜。分别核原生和实际钻槽、铜图、镀性及每边偏差。任何越界留原报，不得缩孔、移盘、降规或靠显示舍入消除。批次承认图、钻偏、套准、镀层与补焊可达性仍待证。

### 增一路，先拒绝沿用旧治具

从已核 WPT 的副本把 U1.8 改接 AUX，新增 Q2、R8、C7 和对应极性标识。检查 Q2.E1 与 E2、回流和被替换的旧线尾。J2.1 从 (29,30) 到 (31.54,30)，整排同移 2.54 mm。保留手调、地标和 J1。若原件已有新编辑或 J2 落进 S1 锁区，保全编辑，记录冲突双方与差值。复核父版和回退点后从全新副本另作修正。

| 旧针 | 原信号 | 在 WM 或 WD 的落点 |
|---:|---|---|
| 1 | VTref | 落空 |
| 2 | SWDIO | 新 1，V33 |
| 3 | GND | 新 2，SWDIO |
| 4 | SWCLK | 新 3，GND |
| 5 | NRST | 新 4，SWCLK |

逐针核验独立于结构扩展。旧治具一针落空、四针错网，禁止接电试配。VTref 只感测，不得供电。新检具仍要核方向、隔离、互锁、断电高阻与反灌。

### 撤装并禁印

WM 全装 23 件。WU 与 WD 各装 20 件，实装 BOM、派装和全量坐标应相同。不能拿 WM 的全装清单当作撤装对照。按实例撤 Q2、R8、C7 的采购与机贴，保留全量位置、AUX、原针位、阻焊和实铜。单路固件应停采 PA1，保持模拟高阻且不启上下拉。逐盘检查 Q2.E1、Q2.E2、Q2.C、R8.1、R8.2、C7.1、C7.2，确认七处留铜无膏，共用模板的 Q1、R5、C5 仍照常印膏。

**撤装后怎样读电路原报？** 先用 [`circuit`](circuit.md) 比较 WM、WU 和 WD 的同版网表与 BOM。

```console
python -B -X utf8 emr.py circuit examples/WM/native/JLCEDA.net --bom examples/WM/native/bom.csv
python -B -X utf8 emr.py circuit examples/WU/native/JLCEDA.net --bom examples/WU/native/bom.csv
python -B -X utf8 emr.py circuit examples/WD/native/JLCEDA.net --bom examples/WD/native/bom.csv
```

WM 的 AUX 接四个引脚。WU、WD 撤下 Q2、R8、C7，AUX 在实装态只剩 U1.8，网表也没有把它显式标成 NC。两版均保留 `FLOATING_NET` 硬缺陷（`error`，退出 1），禁印修正不会改变该结果。单独复核该版固件是否停采 PA1、保持模拟高阻并禁用上下拉。网表无法证明固件配置正确或错误。其余未标 NC 的空脚、KEY_N 和 NRST 的偏置提示要分别核对。

先检查混入另一版膏层是否触发版本或摘要错误。再用同版撤装未禁印的对照复查七窗。另作两组只读注错，均撤去 F1.1 的窗，在 Q2.E2 中心分别按原尺寸平移、按匹配的小光圈替换。两者总数仍为 75。必须查漏印、受影响的每个禁印盘、与其他窗的重叠及越窗。修正回到工程副本，重开后整批重导，留原始失败。

下表每次都把 F1.1 的 5.607 mm² 原窗从 (18.185,10) 移走，在 (49.225,25.45) 另作一窗。两次都和其余 74 窗无面积重叠。“盘外”按元件铜盘计算，未扣走线。“开口外”按阻焊开口计算。原尺寸平移连总面积也不变。

| 新窗尺寸（mm） | 被误印的盘 | 盘外（mm²） | 开口外（mm²） | 顶膏总面积（mm²） |
|---|---|---:|---:|---:|
| 原尺寸 1.78 × 3.15 | E1、E2 各 0.88 mm² | 3.847 | 约 3.533 | 66.406 |
| 换成 1.10 × 0.80 | 仅 E2，0.88 mm² | 0 | 0 | 61.679 |

### 可选开孔

对照[旧窗](../examples/worklight/costfit/fit-old.json)和[移窗](../examples/worklight/costfit/fit-moved.json)的 `frame` 与 `opening`。假设板顶原点在壳内 (3,4,3.5) mm，旋转 0°。J2 阵心在板坐标从 (34.08,30) 到 (36.62,30)，映射到壳坐标从 (37.08,34) 到 (39.62,34)。板面与窗口外法向朝 +Z，探针沿 −Z 接近。假设检具扫掠 12.40 × 2.40 mm，净窗 13.60 × 3.60 mm，允许偏心 0.20 mm，要求边隙 0.40 mm。旧窗偏心 2.54 mm，最小边隙 −1.94 mm，短缺 2.34 mm。窗口同移后最小边隙 0.60 mm，余 0.20 mm。插头扫掠、盖高、按键行程、针压和隔光未测，窗口名义配合不足以判定整壳。

## 逐条复跑

从含 `emr.py` 的解压目录执行，每行单独运行，保留标准输出、错误与退出码。用 Python 3.12，带 `-S` 的命令只需标准库。逐态制造复核、跨版差分、等数错印与独立制造复算另需[几何依赖](../requirements-geometry.txt)。下表的退出码仅对应配套原件，原因也要逐项对照。缺依赖、输入损坏或调用错误导致的退出 2 不算复现。

### 物料和图板

前五行仅核计划，`板图对账` 留空。后五行按同一工程对账。只有 WU 须查出七处顶膏误印。五态均缺真实费用凭据，`费用状态` 应为未通过，金额或余量缺证时留空。

| 根目录命令 | 预期退出 | 核对点 |
|---|---:|---|
| `python -B -X utf8 -S emr.py plan examples/plans/WP.json` | 1 | 费用受阻 |
| `python -B -X utf8 -S emr.py plan examples/plans/WPT.json` | 1 | 费用受阻 |
| `python -B -X utf8 -S emr.py plan examples/plans/WM.json` | 1 | 费用受阻 |
| `python -B -X utf8 -S emr.py plan examples/plans/WU.json` | 1 | 费用受阻 |
| `python -B -X utf8 -S emr.py plan examples/plans/WD.json` | 1 | 费用受阻 |
| `python -B -X utf8 -S emr.py check examples/plans/WP.json --project examples/WP/native/project/project.eprj3` | 1 | 图板相符，仍缺价 |
| `python -B -X utf8 -S emr.py check examples/plans/WPT.json --project examples/WPT/native/project/project.eprj3` | 1 | 图板相符，仍缺价 |
| `python -B -X utf8 -S emr.py check examples/plans/WM.json --project examples/WM/native/project/project.eprj3` | 1 | 图板相符，仍缺价 |
| `python -B -X utf8 -S emr.py check examples/plans/WU.json --project examples/WU/native/project/project.eprj3` | 1 | 图板不符，另缺价 |
| `python -B -X utf8 -S emr.py check examples/plans/WD.json --project examples/WD/native/project/project.eprj3` | 1 | 图板相符，仍缺价 |

### 保护范围和拒绝路径

核 `issues` 和冲突对象。漂移和撞锁后应回退到已核父版的全新副本。WM 到 WD 同索引的装配特例仍需逐件验证，不能用换版号绕过。

| 根目录命令 | 预期退出 | 核对点 |
|---|---:|---|
| `python -B -X utf8 -S emr.py guard examples/guard/WP-WPT.json` | 0 | 手调及锁定 |
| `python -B -X utf8 -S emr.py guard examples/guard/WPT-WM.json` | 0 | 保住 16 组、28 条记录及锁线 |
| `python -B -X utf8 -S emr.py guard examples/guard/WPT-conflict.json` | 1 | J2 与 S1 冲突，短缺 0.50 mm |
| `python -B -X utf8 -S emr.py guard examples/guard/WPT-drift.json` | 1 | 锁定的 SET 变成 SET! |
| `python -B -X utf8 -S emr.py guard examples/guard/WM-WU.json` | 1 | 撤装仍印七盘 |
| `python -B -X utf8 -S emr.py guard examples/guard/WM-WD.json` | 0 | 仅撤装及七盘禁印 |

### 逐态制造复核和跨版差分

每态须保留四条 `WP_MASK_RADIAL` 和 `WP_J1_PROCESS` 警告。`complete` 表示检查跑完。相邻版可直接比较时 `comparable` 为真、`relation` 为 `direct`，两侧阻焊问题合计八条。WU 另有残膏，证据不符，不进入直接差分。WU 和 WD 是同一父版的两份副本，用下方制造复算对照两者。

| 根目录命令 | 预期退出 | 核对点 |
|---|---:|---|
| `python -B -X utf8 emr.py inspect examples/WP/inspect.json --full` | 1 | 四处阻焊 |
| `python -B -X utf8 emr.py inspect examples/WPT/inspect.json --full` | 1 | 四处阻焊 |
| `python -B -X utf8 emr.py inspect examples/WM/inspect.json --full` | 1 | 四处阻焊 |
| `python -B -X utf8 emr.py inspect examples/WU/inspect.json --full` | 1 | 四处阻焊，另七盘残膏 |
| `python -B -X utf8 emr.py inspect examples/WD/inspect.json --full` | 1 | 四处阻焊 |
| `python -B -X utf8 emr.py compare examples/WP/inspect.json examples/WPT/inspect.json --full` | 1 | 可比，仍有八处阻焊偏差 |
| `python -B -X utf8 emr.py compare examples/WPT/inspect.json examples/WM/inspect.json --full` | 1 | 可比，仍有八处阻焊偏差 |
| `python -B -X utf8 emr.py compare examples/WM/inspect.json examples/WU/inspect.json --full` | 1 | WU 证据不符，不可比 |
| `python -B -X utf8 emr.py compare examples/WM/inspect.json examples/WD/inspect.json --full` | 1 | 可比，仍有八处阻焊偏差 |

### 等数错印和独立制造复算

两条注错均在内存中改动 WD 顶膏，保留原版工艺报项。以 `source_issues` 核原件，另看漏窗、受影响的铜盘与其余膏窗。最后一条只读实际制造包，按每态 `NP_MASK_EXPANSION` 和 WU 的额外残膏分别判断。若另需写出报告或图，只在全新工作副本中按[绘图说明](../examples/worklight/cam/README.md)执行，确保两个输出均不存在。

| 根目录命令 | 预期退出 | 核对点 |
|---|---:|---|
| `python -B -X utf8 -m emrgeo.wp_fault examples/WD/inspect.json` | 1 | 换小窗，漏 F1.1，误印 E2 |
| `python -B -X utf8 -m emrgeo.wp_fault examples/WD/inspect.json --translate-only` | 1 | 原尺寸平移，漏 F1.1，误印 E1、E2 |
| `python -B -X utf8 examples/worklight/cam/audit.py` | 1 | 五态的阻焊名义值未达标 |

### 费用情景、检具和关闭结构扩展

先用[费用与针位输入](../examples/worklight/costfit/README.md)复算，再任选是否读壳窗。审计脚本退出 0 表示对账结果与应有的拦截均复现。`fit` 只读一份名义几何输入。最后一行停用开孔输入，仍查逐针和费用。随后重复上表的五条 `check --project` 和五条 `inspect`，对照各态相同的 `proof.json`、脚网、实装、阻焊与误印项。十条仍各退 1。

| 根目录命令 | 预期退出 | 核对点 |
|---|---:|---|
| `python -B -X utf8 -S examples/worklight/costfit/audit.py` | 0 | 复现费用受阻和逐针结果 |
| `python -B -X utf8 -S examples/worklight/costfit/audit.py --detail` | 0 | 另列逐位量差、采购量和针位 |
| `python -B -X utf8 -S emr.py fit examples/worklight/costfit/fit-old.json` | 1 | 旧窗边隙 −1.94 mm |
| `python -B -X utf8 -S emr.py fit examples/worklight/costfit/fit-moved.json` | 0 | 移窗边隙 0.60 mm |
| `python -B -X utf8 -S examples/worklight/costfit/audit.py --no-fit` | 0 | 不读壳窗，保留逐针与费用拦截 |

## 核实每份实件的次序

- 先核父版、工程摘要、关联图页、PCB 和原生对象。保存、关闭与异目录重开各保留版本、动作、输入输出、退出和错误。分列严格图板检查的布尔结果、原始明细及飞线，不能用脚本退出码遮盖警告。
- 只取同次重开的两份网表、逐位和合并 BOM、mm 与 mil 全量坐标及含 Gerber 和钻槽的制造包。先核字节头、编码与分隔符，保留前导零、位号尾号和 `PESD5V0S2BT,215` 中的逗号。核对 Ref、Mid、首脚、面别与角度，吸嘴中心、带向和工厂补偿单列。
- 实导自建库字段 `EMR_CandidateSKU` 只记录待核候选码，`Supplier Part` 为空。按制造商完整订货码另查绑定和同日可订量。全量坐标中 J1 是 `SMD=No`，仍要按混装件核十二个机贴盘和四个补焊槽。J2 是 `SMD=Yes` 却不派装。J1 的 Ref 为 (13,5.79)，Mid 为 (13,4.485)，Pad 为 (9.8,6.86)，均不能直接当作吸取中心。
- 对照实际版次、孔槽、层、扣钻实铜、开短路、近重叠、板边、间距、供回、阻焊、膏层和丝印。用独立制造图形复算交叉核对。既有 [LUX-1 改版保护](guard.md)、[导出核对](check.md) 和 [混装缩样](geometry-extension.md) 各有输入限制，不能套用它们的默认编号、假设或尺寸。
- 分开记录原生重开、文件复核、工厂受理与首件。未支持的字段、未能执行的动作和人工核验均写明原因。纸面目标不能替代实际读数。
