# 按原生工程核实实装与坐标

同时核电路时给 `check PLAN --project PROJECT` 成对传入 `--circuit NET --bom BOM`，见[同版示例与分级规则](circuit.md)。核实网表与 BOM 确实来自该版工程，再分别看原工程对账及 `circuit` 原报。

从仓库根目录运行。下面的 `--project` 流程只用 Python 标准库，离线读取已保存的证据，不启动 EDA，也不改写工程。保留每个案例的整个 `native/` 目录。单独的 `.eprj3` 索引无法完成核对。旧版合成 `.epcb2` 的 `--pcb` 路径另见 [EDA 说明](eda.md)。

```sh
python -B -X utf8 emr.py check examples/plans/A.json --project examples/A/native/project/project.eprj3
python -B -X utf8 emr.py check examples/plans/M.json --project examples/M/native/project/project.eprj3
python -B -X utf8 emr.py check examples/plans/B.json --project examples/B/native/project/project.eprj3
```

三条命令预期均退出 0。在 JSON 的 `板图对账` 下看 `判定`、`版次`、`格式`、`实装`、`坐标`、`排除` 与 `派装`。`派装说明` 提醒读者，这个候选子集仅供诊断，不能直接交给机台。坐标保留原始字符串和行号，表头算第 1 行。实装数量按单套计算。

| 版次 | J1 的 Mid X | 全量坐标行数 | 派装位号 | 排除位号 |
|---|---:|---:|---|---|
| A | 7.73 mm | 5 | C1、R1、R2、U1 | J1 |
| M | 10.27 mm | 5 | C1、R1、R2、U1 | J1 |
| B | 10.27 mm | 5 | C1、U1 | J1、R1、R2 |

三版 J1 都是板上触点。B 在主控两条总线各有 4.7 kΩ 上拉的示例条件下不装 R1、R2。原始全量坐标仍保留三个排除位号。**不要直接把全量坐标交给贴片机。** M 与 B 的坐标可逐字节相同，是否实装还要核对图板属性和两种 BOM。四张表都一致时，仍可能有禁印位置残膏。另用 `inspect` 核实同版制造文件的实际膏窗。

A 和 M 的实装清单也相同。以下故意错配版次，预期退出 1。入口用费用计划的 `revision` 对照原生证据的版次。直接调用 `exports.reconcile(bom, project)` 时，只传入了位号与料号映射，调用者还需自行核对返回的 `版次`。

```sh
python -B -X utf8 emr.py check examples/plans/A.json --project examples/M/native/project/project.eprj3
```

费用或工程不符时退出 1，命令参数或输入入口错误时退出 2。**外层 `检查结果` 或内层 `判定` 任何一项未通过，均不得将 `派装` 视为有效清单。** 先查看 `问题` 和 `差异`，回到同版的原件核实再重新导出，保留失败时的整组文件。

## 如何识别导出格式

这些 `.csv` 原件以 `FF FE` 开头，严格按 UTF-16LE 解码，用制表符分列，支持双引号。校验文件头、列名、顺序、行宽、位号唯一性和数量。格式无法识别时停止比对。保留中文、前导零、尾号和字段内逗号，避免用电子表格的自动数字转换覆盖原件。

| 文件 | 列映射与交叉检查 |
|---|---|
| `bom.csv` | 每行 1 件。用 `Designator` 和完整 `Manufacturer Part` 对比计划。`Supplier Part` 单列保存，不能替换厂商料号。核对封装、名称、版本、装配标志及可选末列 `Value`。 |
| `default.csv` | 合并 BOM。只在该表的 `Designator` 单元格按逗号展开位号，数量须与 `Quantity` 相等。逐位核对封装、完整料号、名称、值与厂商等属性。 |
| `pnp.csv`、`mil.csv` | 分别要求坐标带 mm、mil 后缀。核对全量位号、器件名、封装、引脚数、面别、旋转角及三组坐标。层 `T` 为顶面，旋转角用度。 |

在所支持的封装中，`Ref X/Y` 为元件参考点，`Pad X/Y` 为首脚盘心，`Mid X/Y` 为各盘心在 X、Y 方向最小值和最大值的中点。用原生板源的局部盘心、位置和角度重建三组坐标，逐轴比对回读和两张表。1 mil 等于 0.0254 mm。按输出量化精度，mm 表允许 0.0005 mm，mil 表与回读盘心允许 0.05 mil。首存与重开元件坐标容差为 0.00005 mil，参考点与设计值容差为 0.000005 mm。以上均为文件数值比对容差，不能用作装配公差。

## 复现文本保真和拒收

[独立示例](../examples/tables/demo.py) 与工程核对共用逐位 BOM 读取器。[预期清单](../examples/tables/expected.json) 和四张合成表只演示文本处理，不充当 EDA 实导。按下列顺序执行，预期退出码为 0、1、1、1。末行单测预期为 0。

```sh
python -B -X utf8 examples/tables/demo.py good
python -B -X utf8 examples/tables/demo.py comma
python -B -X utf8 examples/tables/demo.py lost-zero
python -B -X utf8 examples/tables/demo.py suffix
python -B -X utf8 -m unittest discover -s tests -p "test_check*.py" -v
```

- `good` 逐行保留 `R001A`、`000471`、`上拉,通道甲` 和 `00000031`。
- `comma` 把整表改成逗号分列，列映射失败。
- `lost-zero` 将 `000471` 改成 `471`，报告完整料号不同。
- `suffix` 将 `R001B` 改成 `R001`，分别报告多出和缺失的位号。

单测还会在临时副本中交换贴片位置、只改变一脚坐标、混用单位、破坏首存与重开的一致性等。部分故障副本同步更新摘要，以验证即使摘要一致，内容冲突也能被拦截。

## 证据与适用范围

- `native-v1` 以 `proof.json` 绑定同目录其他文件，核对整组相对路径与 SHA-256、首存和重开两阶段的工程摘要、版本、操作状态、原报和元件记录。重开回读另核 7 份实导的大小、开头字节和摘要。用整包清单另核 `proof.json`。目录内自洽不能证明来源真实性，也不能替代重做 CLI 操作。
- 对照原生索引、图页、板源、封装、图板网表的装配属性、重开回读与设计位置。仅支持示例所用的单板单页结构、单编号单盘、顶面无偏移贴片盘、0° 或 180°、首脚为 1 或明确的球位。M4 的单元测试从原生设计清单构造实装映射，核到全量 21 位和实装 14 位，未给 M4 做费用核价。
- 三态示例区分有料号的选装位和无料号的裸触点。B 的两只不装电阻共享一个电源端，另一端分别接 SCL 和 SDA。核对两阶段主控上拉参数与各自网络及标称阻值是否一致。此项仅针对该双上拉装配约定，参数一致不能证明主控实物状态。
- 这项核对只验证文件和装配信息。未逐脚证明电气连接，未从 Gerber 和钻孔复算实铜，未验证未保存的编辑、实际吸取点、料带方向、机器坐标补偿、工厂工艺或实物。首存和重开缺证据、严格检查未通过或飞线未清零时拒收。即使文件核对通过，也不表示可以制造或上电。
