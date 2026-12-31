# ElectroMechRunbook · PCB 选料、改版与制造复核

#嘉立创EDA AI生态热身赛 · AI Agent 赛道 · v0.8.0 预发行版

蓝图目录中的 A、B、Rev 和 beam 是离线合成样例。保留同版脚网、布局和功能层，用自绘符号、简化封装和方向标替换库件及丝印。这四份副本未在专业版重开、严检或重新导出。详见[原件与合成样例](docs/build.md#复核附带成果)。

## 一条命令打开离线演示

在解压后的工具根目录，使用已装好[几何依赖](requirements-geometry.txt)的 Python 3.12。无需联网、登录、调用 EDA 或连接商城。几何库未安装时，可从备好的本地轮包目录运行 `python -m pip install --no-index --find-links WHEELS -r requirements-geometry.txt`，将 WHEELS 换成实际路径。

```bat
python -B emr.py demo
```

双击 `demo-out/index.html`，从总览进入 beam 工作台。切到底面，开关「底锡膏」，核 ESD1、ESD2 的四处正常开窗。工作台从同一目录复算制造几何和 JLCEDA 网表加实装 BOM。beam 另读同版合成工程与配套外壳参数，异形焊盘实际铜边待核，保留 NATIVE 警告。每个 HTML 自含样式与所需脚本，链接供切页和回看 JSON，保留整个目录方便追溯。

回总览分别看移口、撞盖和偏孔。三项均为独立合成板壳的预期拦截，点进剖面核位号与差值。再看国内立创 v1.1.31 合成单料试算，3 套各 1 件，起订 17、按 6 件取整应买 18 件，模拟库存 60 件，单套净用 0.25 元、首次备料 4.50 元。未计板费、装配、工装和运费。报价未受理，无法证明真实库存或到货。工作台滑块另用固定价假设，以上均不能当作样板整单核价。

- `--case beam` 为默认，`--case all` 追加 A、B、Rev 三个独立工作台，仅复算制造和电路。A、B、Rev 的板壳和柱禁布区铺铜须另查，不能从演示退出 0 推断通过。`--out DIR` 指定新目录或空目录，重跑换目录。
- `python -B emr.py demo --with-faults --out demo-faults` 将独立电路样例 C17 改为 2.5 V 耐压，另将合成库存降至 17 件。预期拦截 5 V 网络耐压不足、短缺 1 件，费用待补核。
- 正常退出 0。注错或结果异常退出 1，检查 `unexpected`（正常或符合预期的注错应为空）、`faults` 与原报。参数、依赖或文件错误退出 2。终端与 JSON 用 UTF-8。演示成功不授予采购、制造或上电许可。

## 从问题选择命令

| 用户说 | 入口 | 回答时核对 |
|---|---|---|
| 先让我离线看一次从查板到算料 | `demo` | 打开 index.html，分辨预期拦截、异常和参考价 |
| 查这份制造包有没有短接、少孔或多印锡膏 | `inspect` | 同版原件、层映射、未识别项和几何报项 |
| 手调走线和锁定接口有没有被改掉 | `guard` | 父子工程、锁定清单和治具接触 |
| 对比两版，哪些位置变了 | `compare` | 位号、走线、撤装焊盘与钢网变化 |
| 帮我找接反、耐压或去耦问题 | `circuit` | 结合网表、实装 BOM、网络和规则码复核 |
| 移口能插吗、换件会撞盖吗、孔柱能对上吗 | `mech` | 按位号报偏移、净隙与缺失尺寸 |
| 按这张蓝图新建板子 | `build` | 离线预审声明，原生执行另核授权及成本 |
| 在原板上移接口、撤装器件 | `revise` | 先核父版和保护范围，另存副本复验 |
| 手上有立创报价，先查起订和库存 | `supply import` | 离线导入，区分件数、状态、有效期和受理 |
| 做三套要先付多少材料费 | `plan` / `plan --estimate` | 净用、整包、首批、缺价与预算分列 |
| 把报告做成能切两面图层的页面 | `report --interactive` | 传检查输出和同版制造目录，核底面视角 |


**本版复核。** 对[有源板](docs/active.md)分别核对 JLCEDA、Protel2 与原生工程的电路结论。使用[双面交互审图](docs/interactive.md)时，先确认顶视坐标、底面方向和钻孔对位，再查两面铜、阻焊、锡膏和丝印。生成制造层叠图需[几何依赖](requirements-geometry.txt)。图框、格式与库件权利分开核对。国内 MCP v1.1.31 的只读联调用的是开发版客户端。预发行包只做离线验证，演示价格与库存均为合成数据。

**改了板子，原来的壳还能用吗？** 按[板壳检查](docs/mech.md)核对端口和开孔、器件与顶底盖、安装孔和螺柱。移位反例会检出干涉并以 1 退出。保留它生成的 moved.json，运行 `python -B -X utf8 emr.py report --interactive --mech moved.json --output review.html`，打开[交互审图页](docs/interactive.md)定位干涉。需要无脚本页面时，沿用默认静态报告。

[有源板示例](docs/active.md)演示通用建板入口如何处理多脚器件与极性。请分开核对网络连接、外壳尺寸和实装清单。审图页的成本滑块只用于比较假设，不能据此下单。

**从蓝图到改版**　按[建板与改版指南](docs/build.md)先离线检查双层分压板和四层滤波板，再对照双层板改版。C1 撤装后顶膏减少两窗，双单位坐标表仍有 C1，派装须按实装 BOM 排除。图板严检、文件格式诊断和实物验证分别见[验收边界](docs/ACCEPTANCE.md)。

第一次使用可先跑[中文离线演练](docs/QUICKSTART.md)，从选料和整包费用到改版、禁印和 HTML 报告。

**四层板撤了两件，为什么还要拒收？** [双机位触发转换板](docs/TRIGGER.md)保留了两份实装清单相同、顶膏相差四窗的样本。先看[三态同尺度图](docs/trigger-a.svg)，再按[演示](docs/DEMO.md)核 J4 移位、两路交叉的参考地和暗室禁印。旧治具停用，原始贴装坐标含裸触点，不能直接送机。

v0.8.0 保留早期样例和命令入口。见[本版进度与限制](docs/progress/v0.8.0.md)。以下各案例独立使用各自的计划、回执和原件。

**给工作台做一块记住光线的小板。要是第二路先不贴，哪些盘还要留铜，哪些窗必须从钢网上撤掉？**

[工位补光记忆灯](docs/WORKLIGHT.md)用这两次改版演示怎样核准变化。第一步加一路采光，调试触点右移一个针距。旧治具的地针会碰到调试信号，必须停用。第二步撤下三件，保留七个盘。只查实装清单看不出钢网有没有残膏。**本例缺少真实整单价格、可订证明与预算余量，只供原型验证。** 库存、贴装、通电和首件性能仍需核实。

**原生严检和制造复核要分开看。** 补光灯的 J1 两个定位孔双面共有四处阻焊开口的最小扩量低于名义要求。详见[原生记录、实际差值与工艺限制](docs/WORKLIGHT.md)。读到检查命令退出 1 时，请先核拒绝对象。

| 从哪里开始 | 要找的结果 |
|---|---|
| [自然语言入口](skills/electromech-runbook/SKILL.md) · [补光灯工作单](docs/WORKLIGHT.md) | 先分清已知条件、会改变选择的缺口、只允许验证的内容和改动范围。按同一次保存及重开记录核对 |
| [三版同尺度图](examples/worklight/cam/worklight.svg) · [制造复算](examples/worklight/cam/README.md) · [费用与治具](examples/worklight/costfit/README.md) | 核对触点位移、两类错窗和实导阻焊偏差。按撤装前后的实装位号核算，区分原型情景与真实核价 |
| [国内立创商城 · 从选料到小批核价](docs/supply.md) | 默认离线。先用 `supply suggest` 筛候选，用 `supply import` 导入国内快照。选料比价用 `plan <计划文件> --estimate` 查看单套净用与首批货款，默认 `plan` 仍阻塞未受理报价。本人明确授权后，国内新版可按编号或用 `--model` 按型号查详情和替代线索。件数、购买规则和有效阶梯齐备时，`--authorize --quote` 按取整量只读试算，标明 `readonly_tiers`，可加 `--export` 导出。旧版指定量试算须另获授权。demo 只演示合成数据。国内 v1.1.31 已验证单查、批查、替代与快照估算。只获准复用时先核对缓存配置，失败即停。实查样本缺少库别、销量及发货时效。库存状态不代表件数，试算不能证明可订。国际站另选，不自动切换 |
| [小批备料](docs/plan.md) · [良率与返工](docs/delivery.md) | 区分单套净用、首次整批支出、合格件期望和交足概率。实收另看逐件证据 |
| [原生层号](docs/layers.md) · [混合装配缩样](docs/geometry-extension.md) | 定位记录头与正文冲突，分清镀槽、定位孔、裸测盘、补焊和禁印实例 |
| [四层例](docs/native.md) · [单孔分流](docs/current.md) | 先查逐层实铜和供回，再按给定工况看删去一个孔后哪一支超限 |
| [逐项验收](docs/ACCEPTANCE.md) · [故障复现](docs/challenges.md) | 看预期退出、报错对象、修正与复核，区分真实工程、离线注错和合成数据 |

## 第一次运行

在解压后含 `emr.py` 的根目录打开终端。离线查看样例无需启动专业版。

1. Windows 上先在 PowerShell 运行 `Get-Command python -All | Select-Object CommandType,Source,Definition`，只查路径。若首项是 WindowsApps 商店占位程序或查不到命令，不要直接调用 python。找到已装解释器，用 `&` 后接加引号的完整路径替换命令开头的 `python` 或 `& python`。找不到可用解释器就暂停运行。
2. 确认路径后运行 `python --version`，建议 Python 3.12。全程用同一解释器，先运行标准库自检 `python -B -X utf8 emr.py doctor --no-eda`。先查核心，再看可选依赖。默认自检会尝试启动本机专业版 CLI，未经授权只用 `--no-eda`。退出 1 先查失败项，2 查参数。退出 0 仍要看几何依赖是否齐备。
3. 缺 NumPy 或 Shapely 时，暂停 `inspect`、`compare`、通用双输入 `guard` 与整套演示。仍可做计划、原有单清单改版保护、窗口检查和已有原报汇总。按[离线报告教程](docs/report.md)先生成一份费用报告，再看撤装后七处残膏为何阻塞。输入须是检查命令的输出 JSON。

## 用自己的板做离线复核

**先看电路。** 在包根用标准库跑这份[合成网表](examples/circuit/JLCEDA.net)和[逐位 BOM](examples/circuit/bom.csv)。查看 `status` 和 `issues`。把 BOM 副本中 C17 的耐压改成 2.5V，再核对 +5V 网络上的告警等级。详见[三种输入、分级、check 与 report](docs/circuit.md)。

```console
python -B -X utf8 emr.py circuit examples/circuit/JLCEDA.net --bom examples/circuit/bom.csv
```

**再看制造与改版。** [任意板通用复验](docs/general-geometry.md)可直接读工程目录、同版制造资料目录或制造 ZIP，无须登记板名或摘要。把下列路径替换为自己的材料。先核自动识别的层、单位和版次，再按锁定规范查越权变化，最后比较两版。关键证据缺失时保留未证项，不能把解析成功当成可生产结论。

```console
python -B -X utf8 emr.py inspect before.zip --full
python -B -X utf8 emr.py guard before.zip after.zip --locks locks.json
python -B -X utf8 emr.py compare before.zip after.zip --full
```

## 从方案 A 开始

[一次离线演示与分镜](docs/DEMO.md)把 WM 的实装核对、合格交付情景、手调保护、七窗禁印和单孔开路串在一起。VBUS 在顶层直连，逐孔故障核的是 D1.A 回地双孔。另见[定位孔阻焊计量](docs/radial.md)，区分解析圆与实导直边。

## 另一个例子，LUX-1 照度采集板

**BOM 里少了两只电阻，钢网还会印锡膏吗？** 本例第一次改完装配，原理图与 PCB 的严格检查都通过了，两个空位却各有两个膏窗。修正后，顶层膏窗从 10 个减为 6 个，37 段走线全部保留。

以下用三份同源照度采集板和独立的 M4 四层例复验。补光灯和照度采集板各有自己的位号、接口和装配条件，不能互换计划或制造文件。

![同一照度板从首板到接口右移，再到取消板端上拉印膏。白色表示有膏窗，方框标出两只不装件。](docs/variants.svg)

图按工程顶视坐标绘制，颜色区分网络。白色标记表示有膏窗，实际开口以同版 Gerber 为准。

### 先看一次复验

从包含 `emr.py` 的解压目录运行。基础命令只用 Python 标准库。复现环境为 Python 3.12.16，推荐使用 Python 3.12。离线检查无需模型、账号或 EDA 进程。

```sh
python -B -X utf8 emr.py plan examples/plans/A.json
python -B -X utf8 emr.py check examples/plans/A.json --project examples/A/native/project/project.eprj3
python -B -X utf8 emr.py guard examples/guard/move.json
```

安装几何依赖后，复验 B 并重现残膏。建议在独立 Python 环境中执行。已装好依赖时可跳过安装。

```sh
python -m pip install -r requirements-geometry.txt
python -B -X utf8 emr.py inspect examples/B/inspect.json
python -B -X utf8 challenges.py --case paste
```

第一份检查的 `stages.assembly.summary` 给出 6 个膏窗、0 个 DNP 残膏窗。反例脚本在临时副本中换入全装版顶膏，同一检查应拒绝 4 个残膏窗。脚本还原文件后再次通过，整组复现才返回 0。

### 沿着一个需求看三次变化

> 给已有的 3.3 V 主控配一个朝上测光的小板，先装三套。四个触点以后要挪。主控自带上拉时，板端别再贴一套。

这是为复验设计的假设。三份工程来自同一条改版链。没有给定主控上拉情况时，先核实两根线各自的上拉与电气条件。不要凭报价选择是否去掉电阻。[需求、架构与脚网](docs/DECISIONS.md) · [逐项验收与未证边界](docs/ACCEPTANCE.md)

| 版本与原生入口 | 检查重点 | 实装 / 全量坐标 | 顶膏窗 |
|---|---|---:|---:|
| [A 首板](examples/A/native/project/project.eprj3) | 主控无上拉，J1 中心 X 为 7.73 mm | 4 / 5 | 10 |
| [M 移接口](examples/M/native/project/project.eprj3) | 从 A 副本将 J1 右移 2.54 mm，保留 U1 锁位、手调走线和文字 | 4 / 5 | 10 |
| [B 改装配](examples/B/native/project/project.eprj3) | 主控两线各有 4.7 kΩ 上拉，R1、R2 不装且禁印 | 2 / 5 | 6 |

**甲　首板与缺货回退。** 试算打 5 片、装 3 套。示例按人民币分计算，2026-04-16 是合成情景的核价日。A 单套净用 505 分，首批支出 2,520 分，另计板费 800 分。缺货时总额未知，改用同料的另一家后首批变为 2,994 分。报价、可订量、库存、交期和预算均为模拟数据。

```sh
python -B -X utf8 emr.py plan examples/plans/stockout.json
python -B -X utf8 emr.py plan examples/plans/fallback.json
python -B -X utf8 emr.py inspect examples/A/inspect.json
```

**乙　改版与回退。** 先看越界和原件漂移如何被拒，再检查已保存的 M。A 与 M 的实装料号相同。走线数也相同，但有 17 段被替换。同层异网线段的最小名义边距从约 0.6051 mm 降至 0.3703 mm。

```sh
python -B -X utf8 emr.py guard examples/guard/conflict.json
python -B -X utf8 emr.py guard examples/guard/drift.json
python -B -X utf8 emr.py check examples/plans/M.json --project examples/M/native/project/project.eprj3
python -B -X utf8 emr.py inspect examples/M/inspect.json
python -B -X utf8 emr.py compare examples/A/inspect.json examples/M/inspect.json
```

**丙　装配与制造。** M 有 4 个实装位。撤装尚未禁印的中间态和修正后的 B 都只装 2 位，实装 BOM 和全量坐标一致，顶膏窗分别为 10 和 6。B 的原始坐标仍列 5 个位置。J1 是裸触点，R1、R2 不装，只有 U1 和 C1 进入实装清单。原始表是带字节序标记的 UTF-16LE 制表符文本，后缀为 CSV。

```sh
python -B -X utf8 emr.py check examples/plans/B.json --project examples/B/native/project/project.eprj3
python -B -X utf8 emr.py compare examples/M/inspect.json examples/B/inspect.json
python -B -X utf8 examples/tables/demo.py good
python -B -X utf8 examples/tables/demo.py lost-zero
python -B -X utf8 challenges.py
```

**可选扩展。** 结构检查可以单独使用。第一条给出旧窗偏差，第二条复验同步移窗。另有顶盖、孔柱和锁定冲突对照。独立的 [M4 四层工程](examples/M4/native/project/project.eprj3)用来检查带钻孔的实铜、差分与参考地投影。

```sh
python -B -X utf8 emr.py fit examples/fit/old-opening.json
python -B -X utf8 emr.py fit examples/fit/moved.json
python -B -X utf8 emr.py fit examples/fit/lid.json
python -B -X utf8 emr.py fit examples/fit/mounts.json
python -B -X utf8 emr.py inspect examples/M4/inspect.json --full
```

## 如何使用结果

- 每条命令单独运行。退出 0 表示相应检查完成且无阻塞项，仍须查看警告。退出 1 表示拒绝或证据不足，`report` 此时仍会写出 HTML。退出 2 表示参数、输入、依赖或输出错误。上文的 `stockout`、`conflict`、`drift`、`lost-zero`、`old-opening` 预期退出 1。故障复现脚本自行核对拒绝原因和恢复结果。
- [费用计划](docs/plan.md)、[导出核对](docs/check.md)、[改版保护](docs/guard.md)、[结构检查](docs/fit.md)只需标准库。[故障复现](docs/challenges.md)会调用几何命令。主工具的 `inspect`、`compare` 需要 NumPy 2.3.5 和 Shapely 2.2.0，均可加 `--full` 查看明细。
- 保留 0.1.0 的[简单费用格式](docs/cost.md)和[合成 .epcb2 校验](docs/eda.md)。旧的 `check --pcb` 会另行调用本机专业版 CLI，依赖与离线 `check --project` 不同。请勿把合成记录读取器用于任意原生板。
- 由 OpenAI Codex 配合 `gpt-6.3-astra` 开发和复验。LUX-1 与 M4 工程取证使用 Windows 上的嘉立创 EDA 专业版 CLI `4.1.128.eafc08c8`。每版的 `native/proof.json` 记录首存和异目录重开的输入与结果。离线命令读取这些证据，不会新建工程或重跑编辑器。照度板与 M4 的证明文件见[原生四例](docs/native.md)，补光灯的核对次序和限制单列在[工作单](docs/WORKLIGHT.md)。
- 需要编辑时请先把相应的整个 `project/` 复制到新目录，保留 `pcb/`、`sch/` 和索引，再用专业版打开其中的 `project.eprj3`。不要覆盖示例。GUI 显示、板厂工艺、吸取点与实物性能还需单独确认。
- 使用 Codex 时，可将 [electromech-runbook](skills/electromech-runbook/SKILL.md) 所在文件夹完整复制到个人技能目录 `$CODEX_HOME/skills/`。保留本工具包，向 Agent 指明工具根目录。在新会话中可试“用 $electromech-runbook 检查本包的 M 到 B，告诉我少贴了什么、怎样验证禁印”。Skill 提供步骤，模型无需内嵌在程序中。

运行全部单元测试请先装好几何依赖。

```sh
python -B -X utf8 -m unittest discover -s tests
```

这些检查提供限定输入下的文件证据。不能从 DRC、几何连通或模拟价格推断实物功能、在售情况、可生产性或通电安全。

## 许可证

本项目采用 [MIT License](LICENSE)（© 2026 81OvO）。`LICENSE` 的 SHA-256 为 `2e7b924c08aa8811e0c5d1c86a2ecaa36eb89c30de0b2f2db6bb9f6bf758b784`。
