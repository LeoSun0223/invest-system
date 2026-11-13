# 只读项目审计：不修改业务数据、规则或账本；仅在/tmp写结果。
from pathlib import Path as _AuditPath
_AuditPath("/tmp/invest-audit-20261114").mkdir(parents=True, exist_ok=True)
import os,sys,json,ast,math,hashlib,collections,importlib.util,tempfile,contextlib,io
from pathlib import Path
from datetime import date,timedelta
ROOT=Path('/Users/leo/AI/Invest')
sys.dont_write_bytecode=True
out={}
def mod(name):
 s=importlib.util.spec_from_file_location(name,ROOT/'backtest'/f'{name}.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
scan,settle,levels,a15=map(mod,('scan_daily','settle','levels','analyze15'))
files=[p for p in ROOT.rglob('*') if p.is_file() and '.git' not in p.parts]
out['inventory']={'files':len(files),'extensions':dict(collections.Counter(p.suffix or '<none>' for p in files))}
invalid=[];dups=collections.defaultdict(list)
for p in files:
 if p.suffix=='.py':
  try:ast.parse(p.read_text())
  except Exception as e:invalid.append([str(p.relative_to(ROOT)),str(e)])
 if p.suffix=='.json':
  try:json.loads(p.read_text())
  except Exception as e:invalid.append([str(p.relative_to(ROOT)),str(e)])
 if p.suffix in ('.json','.txt'):
  b=p.read_bytes();dups[hashlib.sha256(b).hexdigest()].append(p)
out['parse_errors']=invalid
same=[g for g in dups.values() if len(g)>1]
out['duplicates']={'groups':len(same),'redundant_bytes':sum((len(g)-1)*g[0].stat().st_size for g in same),'examples':[[str(p.relative_to(ROOT)) for p in g] for g in same[:15]]}

# Persisted data checks: only aggregate diagnostics leave this process.
daily={};perdate=collections.defaultdict(collections.Counter);badbars=[];schemas=collections.Counter();meta_stale=[];duplicates=[];volumezero=0
for p in sorted((ROOT/'backtest/daily').glob('*.json')):
 d=json.loads(p.read_text());rows=d.get('rows',[]) if isinstance(d,dict) else d
 schemas.update(tuple(sorted(r)) for r in rows)
 seen=set()
 for r in rows:
  day=r.get('date');perdate[day]['rows']+=1
  if r.get('amount') is None:perdate[day]['amount_missing']+=1
  if r.get('exchange') is None:perdate[day]['exchange_missing']+=1
  if day in seen:duplicates.append([p.stem,day])
  seen.add(day)
  o,h,l,c=(r.get('open'),r.get('high'),r.get('low'),r.get('last',r.get('close')))
  if all(isinstance(v,(int,float)) for v in (o,h,l,c)):
   if min(o,h,l,c)<=0 or h+1e-8<max(o,l,c) or l-1e-8>min(o,h,c):badbars.append([p.stem,day])
  if not r.get('volume'):volumezero+=1
 daily[p.stem]=rows
 if isinstance(d,dict):
  for k in ('end','end_date','last_date','count','total','days','row_count'):
   if k in d:meta_stale.append([p.stem,k,d[k],rows[-1].get('date') if rows else None,len(rows)])
out['daily']={'files':len(daily),'min_end':min(r[-1]['date'] for r in daily.values()),'max_end':max(r[-1]['date'] for r in daily.values()),'end_dates':dict(collections.Counter(r[-1]['date'] for r in daily.values())),'schemas':[[list(k),v] for k,v in schemas.items()],'invalid_ohlc_count':len(badbars),'invalid_ohlc_examples':badbars[:12],'duplicate_dates':duplicates[:12],'recent_fields':{k:dict(v) for k,v in sorted(perdate.items()) if k>='2026-10-29'},'metadata_examples':meta_stale[:4]}

snap=[]
for p in sorted((ROOT/'backtest/snap').glob('*/signals.json')):
 d=json.loads(p.read_text());rs=d.get('rows',[]) if isinstance(d,dict) else []
 snap.append({'folder_date':p.parent.name,'claimed_date':d.get('date') if isinstance(d,dict) else None,'rows':len(rs),'row_dates':dict(collections.Counter(r.get('date') for r in rs)),'missing':len(d.get('no_data',[])) if isinstance(d,dict) else None})
out['snapshots']=snap

st=json.loads((ROOT/'state.json').read_text());meta=st['meta'];pools=('core','theme','inbox','income','holdings')
out['state']={'updated':st.get('updated'),'meta_updated':meta.get('updated'),'rule_version':st.get('rule_version'),'counts':{k:len(st.get(k,[])) for k in pools},'positions_sum':round(sum(h.get('market_value',0) for h in st['holdings']),4),'meta_market_value':meta.get('market_value'),'cash_plus_positions':round(meta['cash']+sum(h.get('market_value',0) for h in st['holdings']),4),'meta_total':meta.get('total_capital'),'risk_flags':meta.get('risk_flags'),'phase_age':{k:{f:dict(collections.Counter(str(r.get(f)) for r in st.get(k,[]))) for f in ('days_in_pool','close_days','holding_days')} for k in pools},'missing_theme_in_pools':sum(not x.get('theme') and not x.get('theme_tag') for k in ('core','theme','inbox') for x in st[k])}

ledgers={}
for p in sorted((ROOT/'ledger').glob('*.jsonl')):
 rows=[];errors=[]
 for i,line in enumerate(p.read_text().splitlines(),1):
  if not line.strip():continue
  try:rows.append((i,json.loads(line)))
  except Exception as e:errors.append([i,str(e)])
 exact=collections.defaultdict(list)
 for i,r in rows:exact[json.dumps(r,sort_keys=True,ensure_ascii=False)].append(i)
 ledgers[p.stem]={'rows':len(rows),'parse_errors':errors,'exact_duplicate_lines':[v for v in exact.values() if len(v)>1],'versions':dict(collections.Counter(r.get('rule_version') for _,r in rows))}
 if p.stem=='scores':
  keys=collections.defaultdict(list)
  for i,r in rows:keys[(r.get('date'),r.get('code'),r.get('rule_version'))].append(i)
  ledgers[p.stem]['duplicate_business_keys']=[{'key':k,'lines':v} for k,v in keys.items() if len(v)>1]
out['ledgers']=ledgers
cards=settle.load_cards(str(ROOT/'ledger/trades.jsonl'));lcards=levels.load_cards()
active={i:c for i,c in cards.items() if c.get('status') in ('OPEN','READY','PENDING_FILL','PENDING_STOP')}
bycode=collections.defaultdict(list)
for cid,c in active.items():bycode[c.get('code')].append([cid,c.get('status')])
out['cards']={'folded_by_id':len(cards),'active_by_id':len(active),'by_code_collisions':{k:v for k,v in bycode.items() if len(v)>1},'levels_count':len(lcards),'active_statuses':dict(collections.Counter(c.get('status') for c in active.values())),'orphan_corrections':[cid for cid,c in cards.items() if c.get('status')=='CORRECTION'],'levels_open_codes':sorted(c for c,r in lcards.items() if r.get('status')=='OPEN'),'state_holding_codes':sorted(h['code'] for h in st['holdings'])}
opens=[c for c in active.values() if c.get('status')=='OPEN'];cash_by_cards=meta.get('paper_capital',0)-sum(c.get('amount',0) for c in opens)
out['account_check']={'cash_by_open_card_amounts':round(cash_by_cards,4),'state_cash':meta.get('cash'),'open_amount_sum':round(sum(c.get('amount',0) for c in opens),4),'holding_days_expected':[{ 'code':h['code'],'stored':h.get('holding_days'),'expected_after_fill':sum(h.get('entry_date','9999')<d<='2026-11-13' for d in sorted(r['date'] for r in daily['sh510300']))} for h in st['holdings']]}

# Synthetic invariant checks; no writes to the project.
repro={}
b=[{'date':'2026-11-13','close':10.,'amount':1.}]
scan.merge(b,[{'date':'2026-11-13','close':20.,'amount':2.}]);repro['same_date_merge_close']=b[0]['close']
with tempfile.TemporaryDirectory() as td:
 t=Path(td);(t/'backtest/daily').mkdir(parents=True)
 bars=[{'date':(date(2026,1,1)+timedelta(days=i)).isoformat(),'open':100.,'high':101.,'low':99.,'last':100.,'volume':100.,'amount':10000.} for i in range(70)]
 (t/'backtest/daily/sh600000.json').write_text(json.dumps({'code':'sh600000','rows':bars}))
 (t/'hs.json').write_text(json.dumps({'stocks':[{'code':'sh600000'}]}));(t/'state.json').write_text('{}')
 old=scan.ROOT,scan.DAILY,scan.HS300,scan.STATE,sys.argv
 scan.ROOT=str(t);scan.DAILY=str(t/'backtest/daily');scan.HS300=str(t/'hs.json');scan.STATE=str(t/'state.json')
 for requested in ('2026-01-30','2026-04-01'):
  sys.argv=['scan_daily.py','--date',requested]
  with contextlib.redirect_stderr(io.StringIO()):scan.main()
  z=json.loads((t/'backtest/snap'/requested/'signals.json').read_text())
  repro['scan_'+requested]={'out_date':z['date'],'actual_row_date':z['rows'][0]['date'],'scanned':z['scanned']}
 scan.ROOT,scan.DAILY,scan.HS300,scan.STATE,sys.argv=old
 # CLOSED / event patches folding
 p=t/'trades.jsonl';p.write_text('\n'.join(json.dumps(r) for r in [{'id':'x','code':'sh600000','status':'OPEN','stop_loss':90},{'id':'x','code':'sh600000','status':'CLOSED','exit_price':95}]))
 old=levels.TRADES;levels.TRADES=str(p);repro['closed_card_retained_by_levels']=levels.load_cards().get('sh600000',{}).get('status');levels.TRADES=old

dates=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(200)]
flat={d:{'open':100.,'high':100.,'low':100.,'close':100.} for d in dates}
card={'fill_date':dates[60],'fill_price':100.,'stop_loss':95.,'first_trim':120.,'second_trim':140.}
# Day trades through stop intraday, recovers by close; active rule 5.1 requires a stop.
stock={d:dict(b) for d,b in flat.items()};stock[dates[61]].update(low=90.)
r,_=settle.simulate(card,dates,stock,flat,5);repro['intraday_stop_ignored']={'hit_stop':r[5]['hit_stop'],'exit_reason':r[5]['exit_reason']}
# Flat 20 days must halve under 5.3; current model keeps the whole position.
r,_=settle.simulate(card,dates,flat,flat,20);repro['time_20_flat']={'trims_done':r[20]['trims_done'],'still_open':r[20]['still_open'],'ret_pct':r[20]['ret_pct']}
# Prices after exit must not alter realized drawdown/excursion.
stock={d:dict(b) for d,b in flat.items()};stock[dates[61]].update(low=90.,close=90.)
stock[dates[63]].update(high=500.,low=1.)
r,_=settle.simulate(card,dates,stock,flat,5);repro['post_exit_excursion']={k:r[5][k] for k in ('ret_pct','max_gain_pct','max_dd_pct','exit_reason','carried')}
# Final patched stop is incorrectly treated as if effective from day 1.
base={d:dict(b) for d,b in flat.items()};base[dates[61]].update(low=94.,close=94.)
r,_=settle.simulate(dict(card,stop_loss=95.),dates,base,flat,5);repro['retroactive_stop_patch_hit']=r[5]['hit_stop']
# Funding from a close sale is made available for a same-day opening purchase.
raw=[{'entry_date':'2026-01-01','code':'a','buy':100.,'events':[('2026-01-02',1.,100.)],'closes':{'2026-01-01':100.,'2026-01-02':100.}}, {'entry_date':'2026-01-02','code':'b','buy':100.,'events':[('2026-01-03',1.,100.)],'closes':{'2026-01-02':100.,'2026-01-03':100.}}]
nav,n,skip,_,_=a15.simulate(raw,{},['2026-01-01','2026-01-02','2026-01-03'],slots=1,cost=0)
repro['same_day_funding']={'taken':n,'skipped':skip,'expected_taken_with_close_sale':1}
out['synthetic_reproductions']=repro

# Exact coverage of fallback blackout months in the stored full 2025 calendar.
cal=sorted(r['date'] for r in daily['sh510300']);cal25=[d for d in cal if d.startswith('2025-')]
blocked=[d for d in cal25 if int(d[5:7]) in (1,4,7,8,10)]
out['earnings_blackout_2025']={'trading_days':len(cal25),'individual_fallback_blocked':len(blocked),'fraction':round(len(blocked)/len(cal25),5),'market_last5_is_subset':True}

Path('/tmp/invest-audit-20261114/evidence.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
for k in out:
 if k not in ('duplicates','state','daily'):print(k,json.dumps(out[k],ensure_ascii=False))
print('daily',json.dumps(out['daily'],ensure_ascii=False))
print('state',json.dumps(out['state'],ensure_ascii=False))
print('duplicates',json.dumps(out['duplicates'],ensure_ascii=False))
