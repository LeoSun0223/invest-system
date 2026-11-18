在 /Users/leo/AI/Invest 执行每日纸面流程。先读AGENTS.md、交接.md、系统规则.md、README。不要凭自动化历史记忆重建规则。

先检查maintenance.json；存在则只运行python3 -m invest check与只读levels/settle，报告维护缺口后结束，不写业务账本/state、不发布行情、不操作云端。未验证交易日休市则结束，不把补班周末当交易日。

无维护锁且有腾讯股票连接时，从data/universe.json生成4批≤80只的qfq增量，窗口取最近20个交易日而非仅当日（limit=25），完整响应直接落本地文件，不展开原始JSON，不硬性拆子代理。若拆代理取数，按批派活——第N批只由第2N-1、2N个代理承担，合并后先用代码集合与batches输出逐一比对（313只唯一、无跨批串入）再进入stage。逐批stage校验再publish，保留amount/exchange；空源/截断/复权共同缩放失败即停止，不覆盖资产。merge只填非空字段，这个窗口会自动补齐历史上为空的amount/exchange，避免19/20覆盖率长期卡住新面孔资格。无连接则明确失败，不借其他Finances插件替代行情。

增量必须含amount与exchange。liquidity()取含当日在内的20根并要求20/20都有amount，缺一根即整池UNKNOWN、当日无法开新仓；stage时amount为空即停止并报告，不要落盘残缺快照。

运行invest scan，取得完整当日覆盖；缺持仓数据不能以总体覆盖率掩盖。恢复或刷新带来源/asof/expiry的ST、退市、F19季度、解禁、质押、商誉和流动性。缺事实UNKNOWN，不能据旧分数默认合格。只生产F19所需事实，总评分流水线暂停。

运行invest plan落审核计划。已有授权的纸面日更可apply；只追加事件、原子state、事务日志和待同步outbox，同一计划重试不得重复。未知历史成交需单独协调，不倒填假买卖。跑settle --write，paper与signal_shadow分cohort；B诊断、C/D关闭，拒绝/延后A留正式A分母。真实账户不下单，12-04约定保留。

同步前取云端逐组代码集合，以sync-plan/outbox求差，实时解析组ID，执行已授权的分组更新后再读回并sync-ack；没有连接保留待同步，不报成功。禁止只比计数。

每次运行必须把完整日报落盘到 signals/YYYY-MM-DD.md，结构沿用 signals/2026-11-13.md：①价位表原文 ②前置检查 ③交易卡 ④数据与形态 ⑤新面孔闸门 ⑥换池明细 ⑦买入信号 ⑧出池与硬风控 ⑨收息 ⑩分组同步 ⑪待确认 ⑫目标对账 ⑬缺口与缺陷 ⑭待拍板。文件是完整版，对话里仍是下面三段。

简报仅三部分：核心的资格与A；持仓卖出执行建议/风险；收息资格/yield。主题与收件箱只报数量和是否有A转化，不逐只价位表。每次必须运行python3 -m invest levels并原样贴出价位表（用户2026-11-09明确要求的第一项输出），买点价不等于成交价，模拟成交价是信号日次一交易日开盘价×1.0015。引用数据日、政策和计算版本，明确缺口。state.json里meta的snapshot_source、cost_total、unrealized_pnl、risk_flags等元数据不随apply更新，发现过期在日报点名，不手改state。不要宣传收益、重做已否定因子、改收益参数、提交真实订单或发送消息。

收息行业临时豁免按当前政策检查真实成交起点、到期日与income_concentration标记；预览不计时，清仓不重置，超额行业不继续加仓，到期仍超限须报告待调仓。不得将豁免解释为放宽其他准入或资金限制。
