# Invest · 本地投资决策系统

软件 **2.0.3**；政策 **v1.9.4，2026-11-25起生效**（收息首批真建卡、质押补充来源、yield 交叉验证；其余同 v1.9.3）。三张既有模拟卡保留原始价位，绑定1.8.1-frozen。真实7只ETF独立，2026-12-04复核约定保留。本系统不下真实订单。

**维护锁已解除**（2026-11-15），业务写入恢复；原锁归档在`archives/maintenance-lock-20261115.json`。池内资格已落地：core 6/6、theme 2/2、income 4/6 PASS。解锁依据见[资格解锁验收](修复/2026-11-15/资格解锁验收.md)。先读[交接](交接.md)、[系统规则](系统规则.md)、[原审计验收](修复/2026-11-14/修复验收报告.md)、[收息豁免验收](修复/2026-11-15/收息豁免验收.md)。

Python 3.10+，只用标准库，无需安装服务。

```bash
cd /Users/leo/AI/Invest
python3 -m unittest discover -s tests -v
python3 -m invest check
python3 -m invest policy-status
python3 -m invest levels --date 2026-11-13
python3 -m invest settle --asof 2026-11-13 --dry-run
python3 -m invest settle --asof 2026-11-13 --cohort signal_shadow --dry-run
python3 -m invest income-exit --dry-run      # 收息池 FAIL 成员出池（同日修补用，幂等）
python3 -m invest income-cross --source backtest/raw/div-YYYYMMDD.json --date YYYY-MM-DD --dry-run  # 收息 yield 分红记录交叉验证
python3 -m invest pledge-fallback --source backtest/raw/pledge-YYYYMMDD.json --dry-run              # 质押主源为 null 时的报告上界补充来源
python3 -m invest f19-rescore --dry-run      # 按当前政策口径从已存组件重算 F19
```

日常使用唯一manifest生成4批≤80只，原始响应直接落本地。校验通过后明确发布，所有活跃标的有当日bar才能扫描成功：

```bash
python3 -m invest batches
python3 -m invest stage --source /tmp/batch1.json --date 2026-11-16 --batch 1 --out staging/batch1.json
python3 -m invest publish --packet staging/batch1.json
python3 -m invest scan --date 2026-11-16
python3 -m invest plan --date 2026-11-16 --out staging/plan-20261116.json
python3 -m invest apply --plan staging/plan-20261116.json
python3 -m invest settle --asof 2026-11-16 --write
```

维护锁未解除时publish/apply/settle --write被拒绝。相同计划重试不重复追加；中断使用同一计划前滚恢复，不重算同名计划。runs/与outbox/是本地持久运行资产，须随账本备份。未知/坏JSON非零退出。

研究：`python3 -m invest research --start 2024-11-01 --end 2026-11-13 --out backtest/experiments/新实验ID`；`python3 -m invest factors --out /tmp/F正确性重算.json`。输出带冻结manifest与覆盖闸门。缺历史资格不能声称验证当前策略。--diagnostic仅为探索价格回放。旧脚本原件在archives/legacy-code；旧文档在archives/docs，旧7份复盘保留并附[勘误](复盘/口径勘误-2026-11-14.md)。

t按独立时间窗口，多重比较报次数与双侧Student-t临界。IC与极端组合同时看。原始数据永不在主会话展开。账本只追加，不覆盖纠错。

隐私：远端当前为私有；.workbuddy/skills/与.workbuddy/memory/确实在Git白名单，后者包含决策记忆。其余运行配置、凭据和原始工具响应不应提交。backups/被忽略，本轮备份backups/repair-20261114/。私有仓库也不存凭据。
