# 用嘉立创 EDA 专业版 CLI 核对合成板上的用料

`check` 演示一条有限的核对流程。它先让原厂 CLI 校验一份 `.epcb2`，再从同一文件的元件属性读取位号与料号，和计划的 `bom` 逐项比较。示例中 R1、R2 共用 `DEMO-R`，J1 使用 `DEMO-J`，U1 使用 `DEMO-U`。板外线缆只参加[费用计算](cost.md)。

**本版仅支持下述合成记录。** [示例文件](../examples/demo.epcb2)没有工程库、真实封装、板框和布线。请勿把常规工程删减成示例结构来取得通过结果。核对只能说明文件里声明的用料与计划是否相符，无法证明工程中的实际装配变体、完整 BOM 或实物装配情况。

## 复现与调用

从仓库根目录运行，使用 Python 3.10 及以上版本。Windows 下可用以下命令核实 CLI 版本和原始校验结果。每段 PowerShell 示例请从首行开始，在独立进程中将控制台输出和管道编码都设为无 BOM UTF-8。默认代码页 936 的无窗口进程也需保留该行，仅看退出码不能发现中文损坏。

```powershell
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
lceda-pro.exe --help | Out-String
lceda-pro.exe format validate --file examples/demo.epcb2 | Out-String
python -B emr.py check examples/ready.json --pcb examples/demo.epcb2
```

使用随包示例时，以上三条命令均应退出 0，下方七个类型查询也应逐条退出 0。还要逐条核对 JSON、类名、完整字段和中文注释。

程序默认从可执行文件搜索路径查找 `lceda-pro.exe`，非 Windows 环境查找 `lceda-pro`。可用 `--cli` 指定可信的可执行文件路径。程序不打开工程、不调用编辑器会话。要保留原始 CLI 诊断，可单独运行第二条命令，查看 `value.problems` 中的行号、字段和错误码。

直接调用时传入 `pathlib.Path`。`cli` 可省略，也可传程序路径字符串。失败抛出 `ValueError`，不会返回部分用料。

```python
from pathlib import Path
from eda import read_board

evidence = read_board(Path("examples/demo.epcb2"))
print(evidence["parts"], evidence["sha256"], evidence["cli_version"])
```

`check` 通过时退出码为 `0`。费用未通过或计划与板上用料有差异时为 `1`。输入不受支持、CLI 不可用或校验失败时为 `2`。详见[示例与退出码](../README.md)。

## 支持的记录

以下限制只用于这个成本对账示例。其他有效的 EDA 文件也可能超出范围。

- 文件扩展名为小写 `.epcb2`，使用无 BOM 的 UTF-8。每条记录为两个 JSON 对象，中间用 `||` 分隔，末尾为 `|` 和 LF。保留最后一个 LF，拒绝 CRLF、重复 JSON 键、非有限数值和未知字段。
- 前三行依次为 `DOCHEAD`、`CANVAS`、`META`。只接受一份 `PCB` 文档，文档 UUID 与 client 各为 16 位小写十六进制。`META` 的 `board`、`parent` 和 `source` 为空串。所有行的 `ticket` 从 1 连续递增，必须等于行号。图元 id 唯一，不支持历史覆盖、删除、编辑头、分板和多变体。
- 至少一组元件。每组依次为 1 行 `COMPONENT`、4 行 `ATTR`、1 行 `PAD_NET`。各类可用字段与示例相同。元件 id 为 16 位小写十六进制，未分组，位于第 1 或 2 层。`attrs` 只含三个逐键序列化的空占位值，`DeviceName` 为 `"{}"`，`Devices` 和 `Footprints` 均为 `"[]"`。
- 每条 `ATTR` 的 `parentId` 必须等于本组元件 id，属性 id 为元件 id 后接 6 位小写十六进制。按键读取下表四项，各出现一次。末行 `PAD_NET` 的键式 id 为紧凑 JSON 数组串 `["PAD_NET","元件id","1",""]`，`padNet` 为空串，`padLen` 为整数 0。它仅用于演示记录归属，不能据此推断焊盘数或网络。

| 属性键 | 本例约定 |
|---|---|
| `Designator` | 唯一位号，匹配 `[A-Z]+[1-9][0-9]*` |
| `EMR_Part` | 自定义对账料号，匹配 `[A-Za-z0-9][A-Za-z0-9._+/-]*`，保留大小写和前导零，拒绝 `DNP`、`DNI`、`DNL` 及其大小写变体 |
| `EMR_Fitted` | 自定义实装声明，只接受 `yes` |
| `Add into BOM` | 计入 BOM 的声明，只接受 `yes` |

本版只支持全装的一种方案。两个声明均需明确给出。缺值、重复、冲突或多出其他属性均停止核对。

## 哪些证据才会被接受

每次调用 CLI 限时 30 秒。程序检查 `--help` 版本行、进程退出码、标准错误、校验 JSON 的外层 `ok` 与内层 `value.ok`。两层都须为布尔真，日志与问题列表须为空，`summary` 的错误、警告、提示数须全部为零，`byCode` 须为空对象。

本版要求外层字段恰为 `ok`、`value`、`logs`、`durationMs`（非负数），`value` 内恰为 `ok`、`input`、`docs`、`summary`、`problems`，任一层出现额外的 `error` 等字段都会拒收。

程序还核对 CLI 报告的文件路径、字节数、记录数、换行标记、文档类型、UUID、图元数、起始行和删除状态。比较校验前后的文件内容与文件状态，发现变化就拒读。SHA-256 由 Python 对本次读取的原始字节计算，CLI 的上述输出没有提供散列值。检查过程中请勿编辑文件，前后比对不提供排他锁。

## 实跑记录

在 Windows 上使用嘉立创 EDA 专业版 `4.1.128.eafc08c8` 和 Python 3.12.16 实跑。格式依据为本机原厂的 `format validate --help` 和 `doc format --class-name` 静态文档。可按需查阅如下类型。

```powershell
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
foreach ($typeName in 'TPcbBase','TDocHead','TCanvas','TMPcb','TMPcbComponent','TPcbAttr','TPadNetWire') {
    lceda-pro.exe doc format --class-name $typeName | Out-String
}
```

以下三次均用 `lceda-pro.exe format validate --file examples/demo.epcb2` 校验，分别对应示例的不同构造阶段。仓库只保留最终文件。

| 输入 | 字节数 / 记录数 | 退出码 | 外层 / 内层 ok | 结果 |
|---|---:|---:|---|---|
| 缺项反例 | 7433 / 25 | 0 | true / false | 2 错误、1 警告。缺 `META`、首条属性缺 `key`，并缺少 `CANVAS` |
| 带外部板引用的反例 | 7851 / 27 | 0 | true / true | 1 条 `REF_UNVERIFIABLE` 提示，本例约定拒收 |
| 最终示例 | 7835 / 27 | 0 | true / true | 1 份 PCB、26 个图元，错误、警告、提示均为 0 |

复核反例时可分别使用最终示例的独立副本，保留其余字节不变。

- 缺项反例去掉第 2、3 行，按新行号重排 `ticket`，再去掉第一条 `ATTR` 中的 `"key":"Designator",`。对应的诊断码为 `COMPANION_MISSING` 和 `SCHEMA_REQUIRED`。输入 SHA-256 为 `a7e16e624bc201f41376edc054dd42cc8cdd2599e89d723173f7402db80c953c`。
- 外部引用反例只将 `META.board` 改为 `"a19eb5d9317c8ac2"`。输入 SHA-256 为 `cb8a5a4bbc4548eea011ec4262f8cd14e8c5e91d1dd1052925142cffea59ff0d`。

最终示例 SHA-256 为 `925a239b12c936303865a076181067fd0c6fe261a27329eb81fc9fe01f0e66f6`。上面的 `check` 命令实跑退出码为 `0`，板上 4 件，差异为空。换用不存在的 CLI 程序名时退出码为 `2`。

`python -B -m unittest discover -s tests -p test_eda.py` 用模拟进程回包测试读取与拒绝路径，无须安装 EDA。上述实跑仅覆盖静态文件校验和用料核对。这份合成文件不验证原生工程的保存重开、编辑器 BOM 导出、DRC 或制造文件。[补光灯五态](worklight-native.md)另有 `.eprj3` 工程、重开记录与同版导出，首件仍未实测。
