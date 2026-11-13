"""Correctness recheck of historical F; not independent confirmation."""
import importlib.util
from .io import ROOT,atomic_json,digest
from .stats import extreme_weights,window_test,portfolio_metrics,rebalance_turnover,drift_weights

def run(out,root=ROOT):
    spec=importlib.util.spec_from_file_location('historical_a7',root/'backtest/analyze7.py')
    a7=importlib.util.module_from_spec(spec);spec.loader.exec_module(a7)
    comparisons=16+12+8+32+4
    report={'label':'同一历史数据的正确性重算，不是新证据','family':'历史列明16主检验+12门槛+8异象+32风险比较，加本次F累计x2层x(IC/极端收益)=4，合计72个探索性比较；不声称完整记录了所有隐性尝试。',
            'comparisons':comparisons,'source_hash':digest((root/'backtest/analyze7.py').read_bytes()),'layers':{}}
    report['data_hashes']={str(f.relative_to(root)):digest(f.read_bytes()) for f in sorted((root/'backtest/raw').glob('*.json'))}
    report['shared_code_hashes']={str(f.relative_to(root)):digest(f.read_bytes()) for f in sorted((root/'invest').glob('*.py'))}
    for layer in ('L1','L3'):
        data=a7.build(layer);ics=[];spread=[];dates=[];high=[];low=[];exclusion=[];weights={};turns=[];net=[]
        for day,recs in data:
            rs=[r for r in recs if r[2] is not None]
            if len(rs)<40:continue
            scores={r[0]:r[2] for r in rs};ret={r[0]:r[5] for r in rs};ex={r[0]:r[7] for r in rs}
            wh=extreme_weights(scores,.2,True);wl=extreme_weights(scores,.2,False)
            h=sum(w*ret[c] for c,w in wh.items());l=sum(w*ret[c] for c,w in wl.items())
            ic=a7.spearman([r[2] for r in rs],[r[7] for r in rs])
            if ic is None:continue
            ics.append(ic);spread.append(h-l);high.append(h);low.append(l);dates.append(day)
            selected=[r for r in rs if r[2]>5]
            exclusion.append(sum(r[5] for r in selected)/len(selected) if selected else None)
            turn=rebalance_turnover(weights,wh);turns.append(turn)
            net.append((1-turn*.0015)*(1+h)-1)
            weights=drift_weights(wh,ret)
        row={'independent_windows':len(dates),'IC':window_test(ics,comparisons),'extreme_spread':window_test(spread,comparisons),
             'IC_mean':sum(ics)/len(ics) if ics else None,'high_minus_low_mean':sum(spread)/len(spread) if spread else None,
             'high_monthly_returns':high,'low_monthly_returns':low,'f_gt5_monthly_returns':exclusion,
             'mean_traded_notional':sum(turns)/len(turns) if turns else None,
             'risk_limit':'只有月末快照，无法重建组内日线净值；此处不报日频最大回撤或可信Sharpe显著性。',
             'conclusion':'不支持' if not window_test(spread,comparisons)['supported'] else '探索性支持，须独立样本确认'}
        report['layers'][layer]=row
    atomic_json(out,report)
    return {'out':str(out),'comparisons':comparisons,'layers':{l:{k:v for k,v in r.items() if 'monthly_returns' not in k} for l,r in report['layers'].items()}}
