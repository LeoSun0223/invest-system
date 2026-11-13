# 只读项目审计：不修改业务数据、规则或账本；仅在/tmp写结果。
from pathlib import Path as _AuditPath
_AuditPath("/tmp/invest-audit-20261114").mkdir(parents=True, exist_ok=True)
import json,sys,importlib.util,collections,io,contextlib,tempfile
from pathlib import Path
from datetime import date,timedelta
sys.dont_write_bytecode=True
R=Path('/Users/leo/AI/Invest')
def mod(n):
 s=importlib.util.spec_from_file_location(n,R/'backtest'/f'{n}.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
out={}
for p in sorted((R/'backtest/snap').glob('*/kline.json')):
 d=json.loads(p.read_text());arr=d if isinstance(d,list) else d.get('data',[]);cs=collections.Counter()
 if not isinstance(arr,list):continue
 for x in arr:
  for b in x.get('bars',[]):
   cs['bars']+=1;cs['amount_nonnull']+=b.get('amount') is not None;cs['exchange_nonnull']+=b.get('exchange') is not None
 out.setdefault('snap_recoverability',{})[p.parent.name]=dict(cs)
a=mod('scan_daily');bs=[{'date':str(i),'open':100,'high':101,'low':99,'close':100,'volume':100} for i in range(61)];bs[-1]['close']=101;bs[-1]['volume']=0
out['missing_volume_zero_A']=a.judge('x',bs)['signals']
a=mod('settle');ds=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(200)];bars={d:{'open':100.,'high':100.,'low':100.,'close':100.} for d in ds};stock={d:dict(b) for d,b in bars.items()};stock.pop(ds[100]);card={'fill_date':ds[60],'fill_price':100.,'stop_loss':80.,'first_trim':120.,'second_trim':140.};z,e=a.simulate(card,ds,stock,bars,60);out['suspended_on_day40']={'available_windows':list(z),'still_open_day60':z[60]['still_open'],'time_exempt_day60':z[60]['time_exempt'],'exit_reason':z[60]['exit_reason']}
a=mod('L3_collect')
with tempfile.TemporaryDirectory() as td:
 a.RAW=td;a.TOOLGLOBS=[td+'/absent/*'];p=Path(td)/f'L3-{a.DATES[0]}-t1.json';p.write_text('{"marker":"existing"}')
 with contextlib.redirect_stdout(io.StringIO()):a.cmd_A()
 out['collector_empty_source_replaces_existing']={'existing_file_after':json.loads(p.read_text()),'generated_file_count':len(list(Path(td).glob('*.json')))}
a=mod('analyze7')
bylayer={}
for layer in ('L1','L3'):
 data=a.build(layer);fin=a.load_fin('f') if layer=='L1' else a.load_fin_s();changed=flips=comp=0;orig=[];rev=[];fair=[];sp=[]
 for D,rec in data:
  g=[x for x in rec if x[2] is not None];k=int(len(g)*.2);gg=sorted(g,key=lambda x:x[2]);gg2=sorted(reversed(g),key=lambda x:x[2]);cut=gg[-k][2];hi=[x for x in g if x[2]>cut];ties=[x for x in g if x[2]==cut]
  import statistics as st,math
  orig.append(st.mean(x[5] for x in gg[-k:]));rev.append(st.mean(x[5] for x in gg2[-k:]));fair.append((sum(x[5] for x in hi)+(k-len(hi))*st.mean(x[5] for x in ties))/k)
  sp.append(st.mean(x[5] for x in g if x[2]>5)-st.mean(x[5] for x in g if x[2]<=5))
  for x in rec:
   rr=[r for r in fin.get(x[0],[]) if (r.get('InfoPublDate') or '')[:10]<=D]
   rr=sorted(rr,key=lambda r:(r.get('EndDate') or '',r.get('InfoPublDate') or ''));u={r.get('EndDate'):r for r in rr};rr=[u[k] for k in sorted(u)]
   if len(rr)<2 or x[2] is None:continue
   cur,prev=rr[-1],rr[-2];v,n,r,p=(a.num(cur.get('TORGrowRate')),a.num(cur.get('NPParentCompanyYOY')),a.num(cur.get('ROETTM')),a.num(prev.get('NPParentCompanyYOY')))
   if any(z is None for z in (v,n,r,p)):continue
   f=(6 if v>0 else 0)+(8 if n>0 and n>p else 0)+(5 if r>8 else 0);comp+=1;changed+=f!=x[2];flips+=(f>5)!=(x[2]>5)
 def sharp(v):return st.mean(v)/st.stdev(v)*math.sqrt(12)
 bylayer[layer]={'score_changes':changed,'F_gt5_flips':flips,'compared':comp,'original_top20_sharpe':round(sharp(orig),5),'reversed_input_top20_sharpe':round(sharp(rev),5),'fair_ties_top20_sharpe':round(sharp(fair),5),'monthly_spread':sp}
x=bylayer['L1'].pop('monthly_spread');y=bylayer['L3'].pop('monthly_spread');mx=st.mean(x);my=st.mean(y);cor=sum((p-mx)*(q-my) for p,q in zip(x,y))/math.sqrt(sum((p-mx)**2 for p in x)*sum((q-my)**2 for q in y));out['F_current_audit']={'layers':bylayer,'cross_layer_spread_correlation':round(cor,5)}
# Source availability and policy/metadata coverage.
stt=json.loads((R/'state.json').read_text());out['account_lots']={'unexecutable_exact_thirds':[h['code'] for h in stt['holdings'] if h['shares']%3!=0]}
raw_fin=next(iter(a.load_fin('f').values()));out['finance_field_names']=sorted(raw_fin[0])
out['policy_literals']={'rule_header':(R/'系统规则.md').read_text().splitlines()[0],'ledger_version_counts':dict(collections.Counter(json.loads(l).get('rule_version') for l in (R/'ledger/trades.jsonl').read_text().splitlines() if l.strip()))}
Path('/tmp/invest-audit-20261114/extra-evidence.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False))
