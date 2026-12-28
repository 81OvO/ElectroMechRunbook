# ElectroMechRunbook

#嘉立创EDA AI生态热身赛 · AI Agent 赛道

**v0.1.0 预发行版**提供两个可由人或 AI Agent 调用的命令。

- `plan` 让你在画板前比较单套用料价值和首批支出。可手工录入真实用料计划，每份计划对应一种全装方案。
- `check` 演示如何用嘉立创 EDA 专业版 CLI 校验文件，再逐一核对位号和料号。**目前只接受[约定结构](docs/eda.md)的合成记录，不能直接读取常规完整的 `.epcb2` 板图。**

## 快速上手

工具由 Codex 配合 OpenAI `gpt-6.3-astra` 开发，运行时无需接入模型。使用 Python 3.10 或更高版本，只需标准库。从仓库根目录运行下列命令。示例采用合成数据。

**报价单价和金额均用人民币整数分。** 本版无法精确录入不足一分或带小数分的单价。每只 0.6 分的电阻买 1,000 只，货款是 600 分，先把单价四舍五入到 1 分就会多算 400 分。这类报价请保留原价另核，把对应档位的单价填为 `null`，让报告列为待核。

```sh
python -B emr.py plan examples/ready.json
```

[示例用料计划](examples/ready.json)打 9 片板，只装 4 套。`plan` 仅按输入的库存和报价估算，无须安装 EDA，也不联网询价。按[费用算法](docs/cost.md)，预期得到以下金额。

| 看哪项 | 计算方法 | 金额（分） |
|---|---|---:|
| 单套实装净用价值 | 两只电阻、芯片、连接器和板外线缆，含库存用量 | 421 |
| 本批首次支出 | 扣除可用库存，按起订、整包和阶梯价购料 1,387，加运费 260 和装配费 410 | 2,057 |
| 含板合计 | 首次支出另加整批板费 350 | 2,407 |

单套限额是 470 分，首批限额是 2,350 分。首批限额只与 2,057 分比较，板费单列。

## 复现一次位号对账

使用随附的[合成示例](examples/demo.epcb2)，保留原始 LF 换行。需安装支持 `format validate` 的[嘉立创 EDA 专业版命令行客户端](https://prodocs.lceda.cn/cn/api/guide/cli.html)。请确保终端能找到 `lceda-pro`，或在命令末尾用 `--cli` 指定程序路径。以下示例在 Windows、Python 3.12.16、专业版 4.1.128.eafc08c8 上跑过。

```sh
python -B emr.py check examples/ready.json --pcb examples/demo.epcb2
```

`check` 调用官方 CLI 校验文件格式，再从同一文件读取用料属性。预期 R1、R2、J1、U1 四个位号与计划一致，退出码为 `0`。板外线缆参与核价，无须在 PCB 上找位号。报告保留 CLI 版本和文件 SHA-256，便于复核。

要看费用相同但位号不符的结果，把 `examples/ready.json` 复制为仓库根目录下的 `trial.json`，只将 `bom` 里的键 `R1` 改为 `R3`，料号和板图保持原样。

```sh
python -B emr.py check trial.json --pcb examples/demo.epcb2
```

此时费用仍通过，对账应报告板上多出 R1、缺少 R3，退出码为 `1`。

## 试算整包、超限和缺价

将 `plan` 后的输入换成下表文件。三例都应返回退出码 `1`。

| 输入 | 应发现的问题 |
|---|---|
| [pack_over.json](examples/pack_over.json) | 连接器改为 10 只起订、整包买。单套仍为 421 分，首次支出升至 2,567 分，超限 217 分 |
| [zero_delta.json](examples/zero_delta.json) | 与文件内基线相比两项增量均为零，单套仍为 501 分，超限 31 分 |
| [missing_price.json](examples/missing_price.json) | 芯片 `DEMO-U` 缺报价，不能按免费处理 |

## 如何判断结果

命令输出 UTF-8 JSON。先读 `检查结果`，再看 `费用状态`、`待核` 和 `板图对账`。`plan` 不读取板图，该项为 `null`。金额为 `null` 时只能引用已知小计。

| 退出码 | 含义 |
|---|---|
| `0` | 本次费用检查通过。运行 `check` 时，还通过了对应的板图核对 |
| `1` | 超出限额、缺少关键证据或板上位号与料号不符，先处理报告中的差异 |
| `2` | 工具或输入数据发生错误，修正后重跑 |

## 运行单元测试

单测模拟 CLI 响应，无须安装 EDA。要确认本机 CLI 与示例兼容，另跑上面的 `check` 命令。

```sh
python -B -m unittest discover -s tests
```

## 与原立项的关系

[立项时的 README](https://github.com/81OvO/ElectroMechRunbook/blob/055c2b7cac3fcac7bd2b8d5f72e41b466a6c03cb/README.md)以 USB-C 移位后开孔错位为例，计划结合 [MechRunbook](https://github.com/81OvO/MechRunbook) 做板壳协同。原立项的三类目标分别是核对温湿度显示板的接口与开孔、电源板的高件与顶盖、机器人控制板的安装孔与支柱。

当前优先探索 PCB 设计中的选料和改版核对，保留板壳协同方向。正式立项目标的调整仍待主办方确认。本版不自动生成 PCB 或外壳，也不验证整套工程、布线、装配或实物性能。检查结果不能作为制造放行或赛事验收依据。
