---
name: 股票投资
description: 本地A股/ETF纸面决策、行情、交易卡、结算与研究入口。
---
# 股票投资系统入口 · 软件2.0.1

先读AGENTS.md、交接.md、系统规则.md、README。机器政策policies/index.json；执行细则docs/runtime.md。原规则、旧回测与历史数字在archives/与复盘/，不能当现行策略证据。

maintenance.json存在时只读，禁止写业务账本/state、发布行情或云端同步。当前有数据/来源/外部部署缺口，见修复/2026-11-14/待确认事项.md。本轮用户已明确授权48项修复，原“先批准再改”已由该授权满足；今后新政策另行授权，禁止用旧技能重复索要本轮批准。

原始响应直接落本地文件，主会话只看聚合；不硬性要求子代理。复用已有资产，不重采全量。唯一采集清单data/universe.json，4批≤80，0个全市场策略筛选接口。交易日由本地验证日历检查，不把补班日当交易日。

正式信号只有A，B诊断、C/D关闭；总分生产暂停，不再周日追齐M/V/一致预期。保留季度F19的资格约定，历史累计F证据不能冒充它已被验证。统计结论只说“不支持”，不能说已证明所有选股都无效。F仍是假设。

用python3 -m invest scan/levels/plan/apply/settle/weekly-plan；默认只读或落计划，apply/settle --write受维护锁约束。禁止运行日期专用tmp脚本或旧归集器写资产。backtest/analyze15.py转接共享research引擎，缺历史资格不生成有效策略证据。

账本只追加，card_id/ref_id/correction_of正确关联。持仓paper与real独立，真实7ETF的12-04约定不动。云端按逐组代码集合差异和操作后读回核验，无连接只记outbox，不能只凭计数写“已同步”。两个自动化正文应读automations/daily.md与weekly.md并验证部署hash；未读回就是待部署。

日常简报三部分：核心资格/A；持仓卖出与风险；收息资格/yield。主题/收件箱只报总数和有无A，不逐只展开；底层仍完整扫描。
