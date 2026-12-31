# 先查环境，再把检查结果放到一页

在含 emr.py 的包根运行。Windows 上先在 PowerShell 运行 `Get-Command python -All | Select-Object CommandType,Source,Definition`，只查路径。若首项是 WindowsApps 商店占位程序或查不到命令，不要直接调用 python。找到已装解释器，用 `&` 后接加引号的完整路径替换命令开头的 `python` 或 `& python`。找不到可用解释器就暂停运行。

确认路径后运行 `python --version`，建议 Python 3.12。全程用同一解释器，先运行标准库自检 `python -B -X utf8 emr.py doctor --no-eda`。先查核心，再看可选依赖。默认自检会尝试启动本机专业版 CLI，未经授权只用 `--no-eda`。获准的操作者需要时可用 `--cli` 指向已核实的程序。版本可读不代表工程已重开。

| 退出码 | doctor | report |
|---|---|---|
| 0 | 核心可用，仍要核跳过项和几何依赖 | 已写出页面，所给原报没有阻塞 |
| 1 | 核心异常或要求探测的 CLI 未能读版 | 已写出页面，保留原报拒绝或未核完项 |
| 2 | 先查参数 | 查输入类型、格式、文件与输出位置 |

缺几何依赖先做第一步。已有原报时，汇总也只需标准库。两段 PowerShell 可独立运行，每次生成新临时目录，最后打印 HTML 位置。请整段运行，首行保证默认中文代码页下也按无 BOM UTF-8 接收输出。内层命令逐一核退出码，有差异即停。两段在预期结果下均正常结束。保留要复核的文件后再清理临时目录。

## 第一步 · 只看一次计划

费用输入是 `examples/plans/A.json`，页面读取的是命令输出 `plan.json`。两条命令都应退出 0。

```powershell
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$ErrorActionPreference='Stop'
$dir=[IO.Directory]::CreateDirectory((Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))).FullName
$lines=& python -B -X utf8 emr.py plan examples/plans/A.json
if ($LASTEXITCODE -ne 0) { throw "plan exit $LASTEXITCODE" }
[IO.File]::WriteAllLines("$dir/plan.json",[string[]]$lines,$OutputEncoding)
& python -B -X utf8 emr.py report --plan "$dir/plan.json" --output "$dir/plan.html"
if ($LASTEXITCODE -ne 0) { throw "report exit $LASTEXITCODE" }
Get-Item "$dir/plan.html" | Select-Object -ExpandProperty FullName
```

用浏览器本地打开，回查[计划](plan.md)的合成价格与批量，不能把模拟报价当成可订或实收证明。A 的三种金额要分开看。

| 预算口径 | 金额 | 本次输入限额 | 余量 |
|---|---:|---:|---:|
| 单套净用 | 5.05 元 | 6.00 元 | 0.95 元 |
| 本批首次支出，不含板 | 25.20 元 | 34.00 元 | 8.80 元 |
| 含板总额，另加板费 8.00 元 | 33.20 元 | 未输入 | 未核 |

前两项通过。若另约定含板最多 33.00 元，仍会超出 0.20 元。此上限只用于演示人工补核，没有写入 A。先核页面列出的已提供和缺少项目，逐项对照实际要求，不能从汇总退出码推断整案满足约束。

## 第二步 · 为什么撤装后仍要改钢网

以下重新生成五份原报，需要 [NumPy 和 Shapely](../requirements-geometry.txt)。这是故意保留故障的补光灯案例。五条检查及汇总均应退出 1。只在这个例子中把六次拒绝当作预期。

```powershell
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
$dir=[IO.Directory]::CreateDirectory((Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))).FullName
function Save-EmrEvidence([string[]]$CommandArgs) {
    $name=$CommandArgs[0]
    $lines=& python -B -X utf8 emr.py @CommandArgs
    if ($LASTEXITCODE -ne 1) { throw "$name exit $LASTEXITCODE" }
    [IO.File]::WriteAllLines("$dir/$name.json",[string[]]$lines,$OutputEncoding)
}
Save-EmrEvidence @('plan','examples/plans/WU.json')
Save-EmrEvidence @('guard','examples/guard/WM-WU.json')
Save-EmrEvidence @('inspect','examples/WU/inspect.json','--full')
Save-EmrEvidence @('compare','examples/WM/inspect.json','examples/WU/inspect.json','--full')
Save-EmrEvidence @('fit','examples/worklight/costfit/fit-old.json')
& python -B -X utf8 emr.py report --plan "$dir/plan.json" --guard "$dir/guard.json" --inspect "$dir/inspect.json" --compare "$dir/compare.json" --fit "$dir/fit.json" --svg examples/worklight/cam/worklight.svg --output "$dir/WU.html"
if ($LASTEXITCODE -ne 1) { throw "report exit $LASTEXITCODE" }
Get-Item "$dir/WU.html" | Select-Object -ExpandProperty FullName
```

按下面次序读页面，并对照同目录原报。

1. **先停用旧治具。** J2 右移 2.54 mm。旧窗偏移 2.54 mm，超过 0.20 mm 容差 2.34 mm。最小净隙 −1.94 mm，距要求的 0.40 mm 也差 2.34 mm。偏移合格时仍可能因窗口太小而净隙不足。按[检具窗口对照](../examples/worklight/costfit/README.md)同步移窗后，名义偏移为零、净隙 0.60 mm，两项各余 0.20 mm。改到边界时须写明零余量。检具窗口只是机械假设，仍须核逐针电气落点。
2. **查残膏。** WM 全装，WU 撤装 Q2、R8、C7。改版保护应拦截，WU 实导 82 个膏窗中仍有七个残膏窗。另查 J1 四处阻焊不足与工艺警告。保留原始量值和未证条件。
3. **看可比性。** WM 到 WU 的 compare 输出包含 `comparable: false` 和 `after_evidence`。不能据此确认改版关系。随附的[三版图](../examples/worklight/cam/worklight.svg)画的是 WPT、WM 和 WD。WD 是从 WM 另派生的禁印版，不能用图中 WD 代替 WU 的实导证据。
4. **回看费用。** 保护与真实核价缺口仍在。按[演示步骤](DEMO.md)复核禁印版与故障反例。没有预算余量、实物测试和工厂受理证据，保留停点。

## 换成自己的原报

电路原报使用 `--circuit`，步骤见[电路审查](circuit.md)。传入独立 `circuit` 命令输出的 JSON。通用几何结果请直接查看原报。

JSON 原报选项至少给一个，对应同名命令的标准输出。先核工程、版次、输入摘要与比较顺序，再选同一任务的原报。需要细节时给 inspect 和 compare 加 `--full`。不要把标准错误并入 JSON。退出 2 时先修复生成步骤。缺项和未知量保留为未核实，不能填零。

`--svg` 可省略或重复，照度板用 [variants.svg](variants.svg)，补光灯用上例图。核原图标尺与视角，屏幕和纸张缩放后不能直接量板。输出指定未占用的 `.html` 文件，已有文件换新名。页面可断网查看，窄屏可横向滚动图表。打印前展开需要的明细并关闭浏览器页眉页脚，以免印出本机地址。页面只汇总所给证据，不会重新验板或核实输入间的来源关系。
