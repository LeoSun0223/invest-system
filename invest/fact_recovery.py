"""Recover only directly evidenced facts. Never infer missing risk facts as zero."""
import re
from pathlib import Path
from .io import ROOT,read_json,atomic_json,digest
from .fundamentals import f19,report_pair,num

def mapping(data):
    if not isinstance(data,dict):return {}
    if any(re.fullmatch(r'(sh|sz)\d{6}',k) for k in data):return data
    return mapping(data.get('data',{}))

def recover(root=ROOT,asof='2026-11-13'):
    facts=read_json(root/'data/facts.json') if (root/'data/facts.json').exists() else {}
    latest={};sources={}
    for path in sorted((root/'backtest/raw').glob('*fin*.json')):
        data=mapping(read_json(path))
        for code,rows in data.items():
            if not isinstance(rows,list):continue
            try:cur,prev=report_pair(rows,asof);score,_=f19(rows,asof,'quarterly')
            except ValueError:continue
            if cur and score is not None:
                period=cur['EndDate'];when=cur['InfoPublDate'][:10]
                key=(period,when)
                if code not in latest or key>latest[code][0]:latest[code]=(key,score,cur,prev);sources[code]=path
    for code,(key,score,cur,prev) in latest.items():
        source={'path':str(sources[code].relative_to(root)),'sha256':digest(sources[code].read_bytes())}
        facts.setdefault(code,{})['f19']={'value':score,'basis':'quarterly','asof':key[1],'report_period':key[0],'source':source,
            'ingested':key[1],
            'components':{'revenue_growth_q':num(cur.get('TORGrowRate_Q')),'net_profit_growth_q':num(cur.get('NPParentCompanyYOY_Q')),
                          'previous_net_profit_growth_q':num(prev.get('NPParentCompanyYOY_Q')) if prev else None,'roe_ttm':num(cur.get('ROETTM')),
                          'previous_report_period':prev.get('EndDate') if prev else None}}
        facts[code]['logic']={'npg':num(cur.get('NPParentCompanyYOY_Q')),'roe_ttm':num(cur.get('ROETTM')),'asof':key[1],
            'ingested':key[1],'source':source}
    quote_count=0
    cache=Path.home()/'.workbuddy/projects/Users-leo-AI-Invest'
    for path in sorted(cache.rglob('*data_quote*.txt')):
        try:data=mapping(read_json(path))
        except (ValueError,OSError):continue
        for code,row in data.items():
            if not isinstance(row,dict) or not row.get('name'):continue
            time=str(row.get('time',''))[:10]
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',time) or time>asof:continue
            prior=facts.setdefault(code,{}).get('not_st',{})
            if prior.get('asof','')>time:continue
            name=row['name'].upper().replace(' ','')
            facts[code]['not_st']={'value':not name.startswith(('ST','*ST')),'asof':time,'ingested':time,
                                  'source':{'path':str(path),'sha256':digest(path.read_bytes())},'basis':'provider_security_name'}
            quote_count+=1
    atomic_json(root/'data/facts.json',facts)
    report={'asof':asof,'api_calls':0,'quarterly_f19_symbols':len(latest),'not_st_symbols':sum('not_st' in f for f in facts.values()),
            'unknown_fields':['not_delisting','pledge_pct','unlock_pct','goodwill_pct','income_dividend_and_yield_history'],
            'note':'Financial facts recovered from archived report rows; eligibility still UNKNOWN until all required sources and freshness pass.'}
    atomic_json(root/'修复/2026-11-14/资格事实恢复.json',report)
    return report
