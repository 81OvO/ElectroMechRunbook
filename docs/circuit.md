# 先用网表和 BOM 查电路

`circuit` 只需 Python 标准库。它读取网络和引脚关系，结合位号、器件描述、参数和实装标记做静态审查。在[包根](../README.md)运行下列命令。保留标准输出、退出码和输入摘要。无需启动编辑器。

## 用六个元件复现三种结果

[演练网表](../examples/circuit/JLCEDA.net)中，U7 和 U8 共用 +5V 与 GND。C17、C18 各距相应器件中心 1 mm。R13、R14 分别上拉 SDA、SCL。第五脚显式标为 NC。所有名称、参数和坐标均为合成数据，未绑定真实型号。[逐位 BOM](../examples/circuit/bom.csv)中只有两颗电容填写了耐压。

```console
python -B -X utf8 emr.py circuit examples/circuit/JLCEDA.net --bom examples/circuit/bom.csv
python -B -X utf8 emr.py circuit examples/circuit/JLCEDA.net --bom examples/circuit/bom.csv --max-decoupling-mm 0.5
```

| 观察项 | 预期结果 | 如何复核 |
|---|---|---|
| 原件 | `pass`，退出 0 | 核 `summary` 与 `issues`，再核实际型号与引脚 |
| 将距离阈值收紧到 0.5 mm | `warn`，退出 0 | `DECOUPLING_FAR` 提示中心距超限，回板上看电源脚到电容的实际回路 |
| 另存 BOM 副本，仅将 C17 的 `Voltage` 从 `16V` 改为 `2.5V`，第一条命令的 `--bom` 改指副本 | `error`，退出 1 | `UNDERVOLTAGE` 指向 C17。核对 +5V 轨、料号与额定值，保留原始失败记录 |

输入损坏、参数不符或格式不受支持时先查退出 2 的诊断，不能当作规则通过。正常原报中 `format` 和 `sha256` 标明输入类型与摘要，`issues` 各项给出 `severity`、`code`、`ref`、`net` 和 `message`。即使通过，`release` 也为 `false`。

## 换成同版工程

```console
python -B -X utf8 emr.py circuit examples/AD/native/project
python -B -X utf8 emr.py circuit examples/A/native/JLCEDA.net --bom examples/A/native/bom.csv
python -B -X utf8 emr.py circuit examples/A/native/Protel2.net --bom examples/A/native/bom.csv
python -B -X utf8 emr.py circuit examples/A/native/project/project.eprj3 --bom examples/A/native/bom.csv
python -B -X utf8 emr.py check examples/plans/A.json --project examples/A/native/project/project.eprj3 --circuit examples/A/native/JLCEDA.net --bom examples/A/native/bom.csv
```

- **JLCEDA** 读取 JSON 的 `components`。各项的 `props` 提供 `Designator`、`FootprintName`、`Name`、`Value` 和实装属性，`pinInfoMap` 给出脚号、脚名与 `net`。用明确的 NC 脚名、NC 网络或引脚属性 `NO_CONNECT=yes` 表达有意不接。勿把丢失的连接批量填成 NC。
- **Protel2** 支持示例的 `PROTEL NETLIST 2.0` 键值块，以及方括号内逐行列位号、封装、值的普通元件块。圆括号内先写网名，再逐行写 `位号-脚号`。保留引脚名、实装属性和空的属性值。若整行引脚被省略，无法从此格式确证总脚数。仅识别到 VOUT 类电源脚时提示核实输入供电。简单网表若省略这些信息，电源角色、悬空脚和撤装状态需回图核实。
- **原生索引** 传文件夹工程本身（直属目录恰有一个 `.eprj3`）或其索引文件，保留相邻的 `sch` 目录。读取单张 `.esch2` 图页、内嵌符号、封装、引脚、导线及显式命名网络。支持无镜像、90° 整数倍旋转。多页、镜像、未命名导线等情况请另备同版网表。图纸坐标不能代替板上坐标。
- **BOM** 支持 UTF-8 或 GB18030 的 CSV / TSV。带字节序标记（BOM）的 UTF-16 TSV 也已用合成样例验证，小端和大端均可。推荐每行一个位号。对照样例填写 `Designator`、`Footprint`、`Value`、`EMR_Fitted`（yes/no）或 `DNP`、`Voltage`。区分撤装、裸触点与缺行。电容耐压也可在参数列写为 `100nF 16V`。有板上坐标时成对给出同一原点下的 `X_mm` 和 `Y_mm`，按中心距和默认 5 mm 阈值筛查。缺坐标时不要推断物理距离合格。

原生工程可省略 `--bom`，此时只核图页属性和连通性，标为 `bom_source=sheet-only`。没有实装表对账，也不自动寻找相邻 BOM。工程内按实例符号、器件定义及内嵌封装追溯真实库件，跳过删除记录和已识别的无引脚系统图框。独立网表必须显式传 BOM。

双面稳压指示板与触发板三种入口均为通过。补光灯三种入口均为警告，退出 0。KEY_N 与 NRST 的偏置仍需核查，JLCEDA 网表还保留三个未标 NC 的引脚提示。连通脚网一致不能代替缺脚和未接脚复核。

**[联合检查](check.md)不会自动证明两组输入同版。** `check` 分别执行原计划与工程的实装对账，以及 `--circuit`、`--bom` 成对指定的附加网表与 BOM 电路检查。后者单列在 `circuit` 项。即使两项均通过，仍须将附加文件的导出来源、版次和 SHA-256 摘要与所选工程同次重开导出记录逐项核对。缺少对应记录时，同版关系仍未证实。

## 如何处理发现

- **硬缺陷**　先查电源地短接、有源 IC 缺电源或地、实装态仅余一个连接端的非 NC 网络（见[补光灯 AUX 撤装](WORKLIGHT.md#撤装并禁印)），以及电源网上缺并联到地的去耦。位号缺失、多余、重复，实装、封装或参数冲突，标注耐压低于可识别的轨电压时，回查网表、逐位 BOM 和原理图。
- **参考提示**　空脚未标 NC、外部接口缺过流或静电保护、开漏总线或按键复位缺偏置、LED 缺限流、去耦距离过远时，分别核接口环境、器件内置功能、外接板、驱动方式和布局。记录可接受或需整改的依据。
- **未证边界**　角色推断依赖命名和拓扑。共轨电容存在不能证明每个电源脚的容量与高频回路合格。电压标注不能覆盖浪涌、偏压降容与温升。另做[制造文件复核](general-geometry.md)、额定值与时序审查、实物验证。

## 保存独立电路原报并生成 HTML

以下 PowerShell 在新目录中保存 UTF-8 原报及[离线报告](report.md)。传给 `--circuit` 的是独立命令输出，请勿传入网表或整份 `check` 结果。原报有硬缺陷时仍保留退出码和页面。

```powershell
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$dir=[IO.Directory]::CreateDirectory((Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))).FullName
$lines=& python -B -X utf8 emr.py circuit examples/circuit/JLCEDA.net --bom examples/circuit/bom.csv
$rc=$LASTEXITCODE
if ($rc -notin 0,1) { throw "circuit exit $rc" }
[IO.File]::WriteAllLines("$dir/circuit.json",[string[]]$lines,$OutputEncoding)
& python -B -X utf8 emr.py report --circuit "$dir/circuit.json" --output "$dir/circuit.html"
if ($LASTEXITCODE -ne $rc) { throw "report exit $LASTEXITCODE, circuit exit $rc" }
Get-Item "$dir/circuit.html" | Select-Object -ExpandProperty FullName
```
