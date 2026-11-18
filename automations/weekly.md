在 /Users/leo/AI/Invest 执行周日复盘。先读AGENTS.md、交接.md、系统规则.md、README；政策读policies/index.json，参数不从记忆拼接。

maintenance.json存在时只读check/levels/settle，报告未决事项，不写业务账本/state或同步云端。使用最近已覆盖交易日结算，周日不是新的行情日。

没有维护锁时，paper与signal_shadow分别settle --write，汇总完整有效outcomes，按账户/cohort/政策/计算版本分组；不到期不写结果，小于30笔不报胜率，笔数不得冒充独立时间窗口。更正用correction_of，只追加。

运行weekly-plan产生容量计划，核心15/主题20/收件箱30按距MA20从远到近出，同距离按代码，人工授权边界内apply。每日硬排除与观察计龄仍由daily处理。总评分流水线暂停，不再为M/V/一致预期补无决策价值的数据；保留季度F19与必要硬风险刷新。收息分红/3年yield中位数/来源不完整则UNKNOWN，不视作已通过。

云端按逐组代码集合diff并操作后读回，没有连接只记outbox；部署版本正文hash也需实际读回，不能从本地文件推断已部署。

报告实际纸面NAV与共同起点sh510300 qfq、滚动20交易日描述和累计净值；重叠窗口不做独立t。因子必须同时IC/极端组合，Student-t Bonf报告次数。旧负面研究保留，F仍假设，同数据不同切法不叫独立证据。禁止参数搜索、真实下单、向他人发送消息。

收息行业临时豁免按当前政策检查真实成交起点、到期日与income_concentration标记；预览不计时，清仓不重置，超额行业不继续加仓，到期仍超限须报告待调仓。不得将豁免解释为放宽其他准入或资金限制。
