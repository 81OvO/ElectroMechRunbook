# 按合格交付量核价

一批投装 21 件，需交 20 件。把终检良率从 96% 降到 95%，预计全费少花 19.32 元，但合格件期望值降到 19.95。**低价方案不再参与选择。** 原方案的交足概率也只有约 79.56%。若要求至少 95% 的交足概率，两案都不通过。

## 复跑

以下完整计划为原创合成数据，报价、工艺、预算、良率、逐件记录和签收均为演示假设。在包根用 Python 标准库运行。

```sh
python -B -S -X utf8 emr.py plan examples/delivery/ready.json
python -B -S -X utf8 emr.py plan examples/delivery/short.json
python -B -S -X utf8 emr.py plan examples/delivery/risk.json
python -B -S -X utf8 emr.py plan examples/delivery/observed.json
python -B -S -X utf8 emr.py plan examples/delivery/invalid.json
python -B -S -X utf8 -m unittest discover -s tests -p "test_delivery*.py"
```

| 计划 | 期望返工 / 合格 | 交足概率 | 期望全费 | 长期每合格件 / 每交付件 | 退出与结论 |
|---|---:|---:|---:|---:|---|
| [原方案](../examples/delivery/ready.json) | 1.68 / 20.16 件 | 79.5604% | 258.72 元 | 12.83 / 13.11 元 | 0，期望够，仍有 20.4396% 缺交风险，实收未知 |
| [低价方案](../examples/delivery/short.json) | 2.10 / 19.95 件 | 71.6972% | 239.40 元 | 12.00 / 12.21 元 | 1，`EXPECTED_SHORT` |
| [原方案加概率下限](../examples/delivery/risk.json) | 1.68 / 20.16 件 | 79.5604% | 258.72 元 | 12.83 / 13.11 元 | 1，`RISK_SHORT` |
| [原方案附签收](../examples/delivery/observed.json) | 1.68 / 20.16 件 | 79.5604% | 258.72 元 | 12.83 / 13.11 元 | 0，实收 20 件，按实绩计费 260 元，实收每件 13 元 |
| [概率越界](../examples/delivery/invalid.json) | — | — | — | — | 2，首检合格率填成 10001 基点 |

## 在一份计划中启用

按[备料与核价说明](plan.md)准备一版 `plan-v2`，在顶层增加 `delivery` 对象。省略该对象保持原有费用报告。仍使用 `plan` 入口。沿用同版核对时，`check` 还会检查所选工程或板图。以下仅为原方案内嵌的附表。

```json
{
  "schema": "delivery-v1",
  "revision": "SIM-Y1",
  "due": 20,
  "first_pass_bp": 9200,
  "repair_success_bp": 5000,
  "test_fen": 100,
  "repair_fen": 300,
  "retest_fen": 100,
  "assume_iid": true,
  "min_delivery_bp": null,
  "observed": null
}
```

- 必填 `schema` 为 `delivery-v1`，`revision` 逐字匹配主计划。必填 `due` 为应交件数，介于 1 和实装数之间。附表对投装数设 10000 件上限，以限制精确二项计算的工作量。
- 必填 `first_pass_bp` 为首检合格率，`repair_success_bp` 为初检失败件一次返工后的条件合格率。两者和选填的交足概率下限 `min_delivery_bp` 均为 0 至 10000 的整数基点。10000 对应 100%。下限省略或填 `null` 时只提示缺交风险。填 0 表示明确设置了零门槛。
- 必填布尔值 `assume_iid` 声明各件最终合格事件是否可按独立同分布计算。填 `false` 时仍按给定边际良率算期望返工、期望合格和费用。交足概率、封顶交付期望及其均摊均留空，返回 1 和 `NON_IID`。共因失效或未经验证的良率只能作情景分析。
- `test_fen`、`repair_fen`、`retest_fen` 分别为每件初测、每次返工、每次复测的**新增**费用。已在装配或工装报价内覆盖的部分不可再加。请先拆清报价范围，程序无法从说明文字核实范围。每项费用用非负整数分，附表涉及的每个输入金额及继承的首次支出上限为 10¹⁸ 分。缺费用或填 `null` 返回 1 和 `MISSING_FEE`，完整费用及相应均摊为 `null`。只有已确认无增支才填 0。
- `start` 取主计划实装套数，`pretest_fen` 取本批首次支出金额，`pcb_fen` 取单列整批板费。通常省略这三个字段。附表显式给值只能校对，不能覆盖已算金额、补齐缺价或二次计费。已知值冲突返回 1 和 `BASIS_MISMATCH`，不合算两份输入。原计划必填结构仍按原规范检查，未知金额应使用 `null`。
- `observed` 省略或填 `null` 仅作预测。附逐件记录时按下节核对。

## 两种均摊与判据

设投装 n 件，应交 d 件。首检通过率为 f，初检失败件全部各返修并复测一次，复测通过率为 r。此版不接收直接输入的终检良率，避免再次计入返工收益。计算中使用精确有理数，判据不读取舍入后的显示值。

| `delivery.expected` 字段 | 算法 |
|---|---|
| `final_bp`、`repairs`、`qualified` | 最终概率 p = f + (1−f)r，换算成基点。预计返工 n(1−f)，预计合格 E[K] = np |
| `probability_enough`、`probability_short` | 独立同分布时，K 服从二项分布，分别求 P(K ≥ d) 与 P(K < d)，以 0 到 1 表示 |
| `total_fen` | C = 本批首次支出 + 整批板费 + n × 初测单价 + n(1−f) × (返工单价 + 复测单价) |
| `capped_deliveries` | 每批最多交 d 件，允许部分交付，超额不结转。按可交多少就接收多少，期望为 E[min(K,d)] |
| `fen_per_qualified`、`fen_per_delivery` | 分别为 C / E[K] 和 C / E[min(K,d)]。两项均为多批总额比，分母为零或未知时留空 |

例如原方案首次支出为 21 × 900 + 2100 = 21000 分，含整批装配费。另加板费 2100、初测 2100 与期望返工复测 672 分，得 25872 分。交足概率为 p²¹ + 21(1−p)p²⁰。允许部分交付时只在 21 件全部通过时少交一件，期望可交 21p−p²¹，约 19.73568 件。低价方案把器件单价调到 800 分、首检合格率调到 90%，其余费率不变。

`mean_gate` 要求 np ≥ d，否则报 `EXPECTED_SHORT`。指定概率下限时，`risk_gate` 要求交足概率达到该下限，否则报 `RISK_SHORT`。两个判据可同时失败。未设下限时 `risk_gate` 为 `null`，有缺交风险会给出 `risk_note`。

## 实际终检与签收

参考[完整逐件样例](../examples/delivery/observed.json)。以下字段均应显式提供。各层 `revision` 须与所在批次一致。件号和凭据定位使用非空文本，无首尾空白或控制字符。

1. `observed` 包含 `revision`、`units` 数组及 `receipt`。每件只记一行，字段为 `id`、`first_pass`、`retest_pass`、`evidence`。件号不得重复或仅大小写不同。首检通过填 `true`，复测填 `null`。首检失败填 `false`，复测须填布尔结果。凭据定位须能回查该件的终检及返修复测情况。
2. `receipt` 包含 `revision`、`accepted_ids` 和 `evidence`。签收数组必须逐字引用终检合格的件号，不得重号或超过应交数。签收凭据存在且数组为空表示实收 0 件。缺签收记录时显式填 `receipt: null`，缺凭据定位时填 `evidence: null`。
3. 实装记录不足或终检凭据待核时返回 1 和 `MISSING_TEST`，不算实绩。已知终检但缺签收凭据时返回 1 和 `MISSING_RECEIPT`，保留返工及费用，`received`、`shortage` 与实收均摊留空。跨版返回 1 和 `REVISION_MISMATCH`，不合并错版记录。
4. `delivery.observed` 由实绩重算。原例 19 件首检通过，2 件返工再测，1 件通过复测，签收 20 件。若两件复测都失败并只签收前 19 件，仍按 2 次返工复测计 26000 分，短 1 件，返回 1 和 `OBSERVED_SHORT`。实收 0 件也返回 1，单件实收费用为 `null`。

## 读报告与退出码

- 退出 0 表示费用与启用的检查在模型内通过。退出 1 表示有阻塞或证据不足。附表问题列于 `issues`，每项有代码、位置和说明，并联动主报告的 `费用状态`、`阻塞` 及各行 `费用受阻`。不再举荐缺交方案的改料候选。原价格明细仍可用于诊断。换料、换批或更改测试工艺后须重新核价、核良率及验证。
- 退出 2 表示输入或执行错误。缺必填字段、实收对象漏键、额外字段、重复键、布尔值冒充整数、概率越界、超投装、重复签收、签收终检失败件等均拒绝。带附表的计划经 JSON 解析后若附表结构或参数无效，除 `检查结果` 和 `原因` 外，`delivery` 还保留版次、摘要、问题及 `release: false`。JSON 解析失败或有重复键时仍返回通用错误。未带附表的计划沿用原行为。
- 附表中的 `status` 只判附表，`eligible` 还要求原计划的费用和约束通过。工程核对应另看主报告的 `检查结果`。
- `basis` 保留同版继承值和费率。`input_sha256` 覆盖完整输入，按 UTF-8 JSON、键排序、保留非 ASCII 字符、无额外空白计算。`evidence` 指向输入附表、逐件记录、签收记录和主报告的费用字段。定位以斜线分隔，数组下标从 0 开始。
- 预测量、概率和均摊用十进制文本，最多 32 位有效数字。概率向下截取，极小值可用科学计数法。其余显示四舍五入。`rounded_fen_per_qualified` 与 `rounded_fen_per_delivery` 由原分数直接四舍五入到整数分。输入金额和实绩总额为整数分。
- `release` 始终为 `false`。程序检查输入关系，没有验证真实良率、签收原件、报价适用性或交期，不授权采购、生产或放行。
