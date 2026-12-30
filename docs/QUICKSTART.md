# 一次离线演练，从选料到拒收报告

> 我想做一块带提示灯的小板，先装三套。每套用三只同款电阻，缺九只怎么买？便宜的方案能交足吗？如果改版后少装几件，怎样发现钢网仍在印膏？

从[统一入口](../skills/electromech-runbook/SKILL.md)接到这句话，先分清要核的三件事。九只电阻用合成快照试算。交付风险另用投 21 件的模拟批次验证。改版则复跑两块独立的随包样板。三组数据不能拼成同一块板的验收记录。全程离线，无需登录、调用 EDA 或打开商品页。

## 一、在包根运行标准库演练

在含 `emr.py` 的目录打开 PowerShell，先执行 `Get-Command python -All | Select-Object CommandType,Source`。若只有 WindowsApps 商店占位程序，先找到已安装的 Python 3.12。下段第一行可改成 `$py = '已核实的解释器完整路径'`。Windows PowerShell 5 的 `>` 可能写成 UTF-16，故这里直接以无 BOM 的 UTF-8 保存标准输出，错误流不合并。每次用新目录，记录保存在最后打印的位置。

```powershell
$py = (Get-Command python -CommandType Application | Select-Object -First 1).Source
if (!$py -or $py -match 'WindowsApps') { throw '请先指定已安装的 Python 路径' }
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$dir = (New-Item -ItemType Directory -Path ("trial-" + [guid]::NewGuid())).FullName
function Save-EmrTrial($name, $expected, [string[]]$cmd) {
    $lines = & $py -B -S -X utf8 emr.py @cmd
    $code = $LASTEXITCODE
    Write-Host "$name 退出 $code，预期 $expected"
    [IO.File]::WriteAllLines("$dir/$name.json", [string[]]$lines, $OutputEncoding)
    if ($code -ne $expected) { throw "请检查 $dir/$name.json" }
}
Save-EmrTrial doctor 0 @('doctor','--no-eda')
Save-EmrTrial lamp 0 @('supply','suggest','--query','LED','--limit','2')
Save-EmrTrial price 0 @('supply','suggest','--lcsc','C25804','--qty','9','--quotes','examples/supply/quotes.json','--as-of','2026-04-16')
Save-EmrTrial merge 0 @('supply','import','examples/supply/quotes.csv','--plan','examples/supply/base.json','--output',"$dir/input.json")
Save-EmrTrial plan 1 @('plan',"$dir/input.json")
Save-EmrTrial page 1 @('report','--plan',"$dir/plan.json",'--output',"$dir/plan.html")
Save-EmrTrial ready 0 @('plan','examples/delivery/ready.json')
Save-EmrTrial risk 1 @('plan','examples/delivery/risk.json')
Save-EmrTrial short 1 @('plan','examples/delivery/short.json')
Write-Host $dir
```

先打开 `plan.html`。看到“未通过”就找出阻塞项。回到同目录逐份核对。

| 文件 | 观察点 | 下一步 |
|---|---|---|
| doctor.json | `-S` 下只核核心，几何库可能显示缺失，EDA 已跳过 | 进入第二段时再检查几何依赖 |
| lamp.json、price.json | `matches` 是直接命中，`groups` 给同组比较。起购 5 件、按 4 件的倍数向上取整，缺 9 买 12，余 3，按每件 24 分共 288 分，未含运费 | 逐一核引脚、焊盘、额定值、保护与工艺。国内服务的国产、国际、同品牌替代分组需另获授权才可查询，本演练不调用 |
| merge.json、input.json、plan.json | 导入成功生成新计划，计划只含报价，尚无受理证明，含板合计未知 | `report --plan` 只收 `plan` 的标准输出 `plan.json`。传 `input.json` 或 `merge.json` 会退出 2 |
| ready.json、risk.json、short.json | `delivery-v1` 原方案期望返工 1.68 件、合格 20.16 件、交足概率 79.5604%。提高概率门槛触发 `RISK_SHORT`。低价方案期望合格 19.95 件，触发 `EXPECTED_SHORT` | 模型过关仍需实收记录。详见[良率、返工和交付](delivery.md) |

## 二、复跑双层与四层检查

沿用同一个 PowerShell 窗口和解释器，这次去掉 `-S`。先看自检的几何依赖。缺少 [NumPy 或 Shapely](../requirements-geometry.txt) 时停在第一段，保留已生成的 HTML。备好依赖后执行以下命令。

```powershell
& $py -B -X utf8 emr.py doctor --no-eda
& $py -B -X utf8 demo_walkthrough.py
if ($LASTEXITCODE -ne 0) { throw '双层复现异常' }
& $py -B -X utf8 emr.py compare examples/WM/inspect.json examples/WU/inspect.json --full
if ($LASTEXITCODE -ne 1) { throw '应拒绝确认双层改版关系' }
& $py -B -X utf8 trigger_demo.py "$dir/trigger"
if ($LASTEXITCODE -ne 0) { throw '四层复现异常，重跑请换新目录' }
```

- **双层补光灯**。在回显的 `check`、`guard`、`inspect` 中查同版实装、锁位冲突和制造文件。WU 撤三件仍有七处残膏。WD 禁印后仍有四处阻焊不足。WM 与 WU 的 `compare` 给出 `comparable: false`，不能据此确认改版关系。
- **四层触发板**。在 `trigger/commands.json` 核各步退出码。看 `inspect-AM.json` 的参考地和交叉信号，再对照 `AU.html` 和 `AD.html`。两者同为 14 件实装，只有 AD 撤去四窗。旧治具停用，原始坐标不得直接贴装。两套演示脚本退出 0 只说明成功复现了预期拦截。详见[逐步命令](DEMO.md)和[多项报告](report.md)。

## 三、把算例换成自己的输入

- **检索为零**。查“绿灯”未命中只代表本地目录无匹配。缩短到 LED，再核颜色、封装和电流。不要把同组列表当成可直接替换的料号。
- **运费渠道未列出**。`shipping_fen` 的键须与现有 `offers` 的 `store` 一致。全部报价为空时先填 `{}`，导入后在新计划按店补运费，未知保持 `null`。见[快照导入](supply.md)。
- **单套通过仍受阻**。分别核对 `limits.unit_fen` 和 `limits.first_fen`。首次支出限额不含板费，含板约束另算。未设预算仍可比较，不能据此放行。见[费用计划](plan.md)。
- **页面未生成**。本演练的 `plan`、`report` 退出 1 会保留阻塞结论和对应原报或页面。退出 2 先核输入类型、编码、路径和同名文件，修正后另用新目录。不要把错误 JSON 继续交给报告命令。
