# 历史快照采集规程（供采集代理执行）

目标：为 300 只沪深300 成分股采集 24 个月末的日线技术快照（MA + MACD），用于趋势分回测。

## 每个日期执行三步

设 D 为你负责的日期（YYYY-MM-DD）。

1. 读取 `/Users/leo/AI/Invest/backtest/codes_a.txt`，把文件内容（形如 `sh600519,sz000001,...`）作为 `codes` 参数，
   调用 `mcp__westock-mcp__data_technical`，参数：
   `codes=<文件内容>`, `date=D`, `group="ma,macd"`
   把工具返回的**完整 JSON 原样**写入 `/Users/leo/AI/Invest/backtest/raw/D-a.json`

2. 用 `codes_b.txt` 做同样的事，写入 `/Users/leo/AI/Invest/backtest/raw/D-b.json`

3. 调用 `mcp__westock-mcp__data_quote`，参数 `codes="sh000300"`, `date=D`，
   返回 JSON 原样写入 `/Users/leo/AI/Invest/backtest/raw/D-idx.json`

## 硬性要求

- **必须原样完整复制**工具返回的 JSON，不得改写、四舍五入、删字段、截断、概括。
- 文件里只能有那一个 JSON，不要加说明文字、不要加 markdown 代码块。
- 一个文件必须包含全部股票记录（约 150 只）。若某次调用返回的股票数明显少于 150（例如只有 100 只），
  把该批拆成两半（各约 75 只）分别调用，写 `D-a1.json` 和 `D-a2.json`（同理 b1/b2），并在汇报里说明。
- 若调用报错，重试一次；仍失败则记录错误到 `/Users/leo/AI/Invest/backtest/raw/ERRORS.md` 并继续下一个日期。
- 不要做任何分析、评分或解读，只做采集与落盘。

## 汇报格式（最后一句）

列出：日期 | a 文件股票数 | b 文件股票数 | 工具回显的 date 字段。
若某日期实际回显的 date 与请求日期不同（说明当天非交易日，返回了前一交易日），必须明确指出。
