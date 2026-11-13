在 /Users/leo/AI/Invest 执行每日纸面流程。先读AGENTS.md、交接.md、系统规则.md、README。不要凭自动化历史记忆重建规则。

先检查maintenance.json；存在则只运行python3 -m invest check与只读levels/settle，报告维护缺口后结束，不写业务账本/state、不发布行情、不操作云端。未验证交易日休市则结束，不把补班周末当交易日。

无维护锁且有腾讯股票连接时，从data/universe.json生成4批≤80只的qfq增量，完整响应直接落本地文件，不展开原始JSON，不硬性拆子代理。逐批stage校验再publish，保留amount/exchange；空源/截断/复权共同缩放失败即停止，不覆盖资产。无连接则明确失败，不借其他Finances插件替代行情。

运行invest scan，取得完整当日覆盖；缺持仓数据不能以总体覆盖率掩盖。恢复或刷新带来源/asof/expiry的ST、退市、F19季度、解禁、质押、商誉和流动性。缺事实UNKNOWN，不能据旧分数默认合格。只生产F19所需事实，总评分流水线暂停。

运行invest plan落审核计划。已有授权的纸面日更可apply；只追加事件、原子state、事务日志和待同步outbox，同一计划重试不得重复。未知历史成交需单独协调，不倒填假买卖。跑settle --write，paper与signal_shadow分cohort；B诊断、C/D关闭，拒绝/延后A留正式A分母。真实账户不下单，12-04约定保留。

同步前取云端逐组代码集合，以sync-plan/outbox求差，实时解析组ID，执行已授权的分组更新后再读回并sync-ack；没有连接保留待同步，不报成功。禁止只比计数。

简报仅三部分：核心的资格与A；持仓卖出执行建议/风险；收息资格/yield。主题与收件箱只报数量和是否有A转化，不逐只价位表。引用数据日、政策和计算版本，明确缺口。不要宣传收益、重做已否定因子、改收益参数、提交真实订单或发送消息。
