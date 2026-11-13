"""Read-only preservation/restore checks; writes only the aggregate evidence file."""
import sys,shutil,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from invest.io import ROOT,read_json,atomic_json,digest
from invest.market import rows_of
from invest.report import check

def main():
    backup=ROOT/'backups/repair-20261114'
    result={'ledger_prefixes':{},'daily_files_checked':0,'daily_bars_checked':0,'changed_fields':{},'errors':[]}
    for old in (backup/'ledger').glob('*.jsonl'):
        ok=(ROOT/'ledger'/old.name).read_bytes().startswith(old.read_bytes());result['ledger_prefixes'][old.name]=ok
        if not ok:result['errors'].append('ledger prefix changed '+old.name)
    if not result['ledger_prefixes']:raise ValueError('baseline backup missing')
    for old in (backup/'backtest/daily').glob('*.json'):
        a=read_json(old);b=read_json(ROOT/'backtest/daily'/old.name);ra=rows_of(a);rb=rows_of(b)
        if len(ra)!=len(rb):result['errors'].append('row count '+old.name);continue
        for x,y in zip(ra,rb):
            result['daily_bars_checked']+=1
            for key in set(x)|set(y):
                if x.get(key)!=y.get(key):
                    if key not in ('amount','exchange') or x.get(key) is not None or y.get(key) is None:result['errors'].append('unauthorized field '+old.name+' '+key)
                    result['changed_fields'][key]=result['changed_fields'].get(key,0)+1
        result['daily_files_checked']+=1
    old=read_json(backup/'state.json');current=read_json(ROOT/'state.json')
    result['existing_holdings_unchanged']=old['holdings']==current['holdings'];result['real_account_unchanged']=old['real_account']==current['real_account']
    result['money_unchanged']=all(old['meta'][k]==current['meta'][k] for k in ('cash','market_value','total_capital','paper_capital'))
    with tempfile.TemporaryDirectory(prefix='invest-restore-') as td:
        dst=Path(td)/'restored';shutil.copytree(backup,dst);files=[p for p in backup.rglob('*') if p.is_file()]
        result['restore_rehearsal']={'files':len(files),'sha256_match':all(digest(p.read_bytes())==digest((dst/p.relative_to(backup)).read_bytes()) for p in files)}
    result['integrity']=check()
    atomic_json(Path(__file__).parent/'最终数据与恢复验收.json',result)
    print({k:v for k,v in result.items() if k!='integrity'})
    if result['errors'] or not all(result['ledger_prefixes'].values()) or not result['restore_rehearsal']['sha256_match']:return 2
    return 0

if __name__=='__main__':sys.exit(main())
