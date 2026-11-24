import argparse,json,sys
from pathlib import Path
from .io import ROOT,read_json,atomic_json

def main(argv=None):
    ap=argparse.ArgumentParser(description='Invest 本地行情、纸面流程、结算与研究（无真实下单功能）')
    sp=ap.add_subparsers(dest='command',required=True)
    sp.add_parser('check');sp.add_parser('batches');sp.add_parser('policy-status');sp.add_parser('selfcheck')
    a=sp.add_parser('income-exit');a.add_argument('--date');a.add_argument('--dry-run',action='store_true')
    a=sp.add_parser('f19-rescore');a.add_argument('--date');a.add_argument('--dry-run',action='store_true');a.add_argument('--out')
    a=sp.add_parser('income-refresh');a.add_argument('--source',required=True);a.add_argument('--date',required=True);a.add_argument('--dry-run',action='store_true')
    a=sp.add_parser('income-cross');a.add_argument('--source',required=True);a.add_argument('--date',required=True);a.add_argument('--dry-run',action='store_true')
    a=sp.add_parser('pledge-fallback');a.add_argument('--source',required=True);a.add_argument('--dry-run',action='store_true')
    a=sp.add_parser('factors');a.add_argument('--out',required=True)
    a=sp.add_parser('scan');a.add_argument('--date',required=True);a.add_argument('--snap');a.add_argument('--write-daily',action='store_true');a.add_argument('--out')
    a=sp.add_parser('levels');a.add_argument('--date')
    a=sp.add_parser('settle');a.add_argument('--asof');a.add_argument('--trades');a.add_argument('--out');a.add_argument('--write',action='store_true');a.add_argument('--dry-run',action='store_true');a.add_argument('--cohort',choices=['paper','live','signal_shadow'],default='paper')
    a=sp.add_parser('plan');a.add_argument('--date',required=True);a.add_argument('--out',required=True)
    a=sp.add_parser('weekly-plan');a.add_argument('--date',required=True);a.add_argument('--out',required=True)
    a=sp.add_parser('apply');a.add_argument('--plan',required=True)
    a=sp.add_parser('repair-meta');a.add_argument('--date');a.add_argument('--dry-run',action='store_true')
    a=sp.add_parser('backfill-ingest');a.add_argument('--write',action='store_true')
    a=sp.add_parser('recover-fields');a.add_argument('--cache');a.add_argument('--apply',action='store_true')
    a=sp.add_parser('research');a.add_argument('--start',required=True);a.add_argument('--end',required=True);a.add_argument('--out',required=True);a.add_argument('--diagnostic',action='store_true')
    a=sp.add_parser('stage');a.add_argument('--source',required=True);a.add_argument('--date',required=True);a.add_argument('--batch',required=True,type=int);a.add_argument('--out',required=True)
    a=sp.add_parser('publish');a.add_argument('--packet',required=True)
    a=sp.add_parser('sync-plan');a.add_argument('--remote');a.add_argument('--out',required=True)
    a=sp.add_parser('sync-ack');a.add_argument('--outbox',required=True);a.add_argument('--remote',required=True)
    args=ap.parse_args(argv)
    try:
        if args.command=='check':
            from .report import check
            result=check();print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['ok'] else 2
        if args.command=='batches':result=read_json(ROOT/'data/universe.json')['batches']
        elif args.command=='income-refresh':
            from .income_refresh import apply as income_refresh
            result=income_refresh(args.source,args.date,write=not args.dry_run)
        elif args.command=='income-cross':
            from .income_cross import apply as income_cross
            result=income_cross(args.source,args.date,write=not args.dry_run)
        elif args.command=='pledge-fallback':
            from .pledge import apply as pledge_fallback
            result=pledge_fallback(args.source,write=not args.dry_run)
        elif args.command=='income-exit':
            from .runner import apply_income_exits
            result=apply_income_exits(args.date,root=ROOT,dry_run=args.dry_run)
        elif args.command=='f19-rescore':
            from .f19_rescore import rescore
            result=rescore(ROOT,day=args.date,write=not args.dry_run,out=args.out)
            result={k:v for k,v in result.items() if k!='rows'}|{'changed_codes':[r['code'] for r in result['rows']]}
        elif args.command=='selfcheck':
            from .selfcheck import run as selfcheck_run
            result=selfcheck_run();print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['ok'] else 2
        elif args.command=='policy-status':
            from .policy_status import status
            result=status();print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['ok'] else 2
        elif args.command=='factors':
            from .factors import run
            result=run(args.out)
        elif args.command=='scan':
            from .scanner import scan
            dest=args.out or ROOT/'backtest/snap'/args.date/'signals-v2.json'
            result=scan(args.date,snap=args.snap,write_daily=args.write_daily,out=dest)
            result={k:v for k,v in result.items() if k!='rows'}|{'out':str(dest),'A':sum('A' in r['signals'] for r in result['rows'])}
        elif args.command=='levels':
            from .report import levels
            print(levels(args.date));return 0
        elif args.command=='settle':
            from .settlement import settle
            asof=args.asof or read_json(ROOT/'state.json')['updated'][:10]
            result=settle(asof,trades=args.trades,out=args.out,write=args.write and not args.dry_run,cohort=args.cohort)
            result={k:v for k,v in result.items() if k!='rows'}
        elif args.command=='plan':
            from .runner import make_plan
            result=make_plan(args.date);atomic_json(args.out,result)
            result={'out':args.out,'run_id':result['run_id'],'event_counts':{k:len(v) for k,v in result['events'].items()},'diagnostics':result['diagnostics']}
        elif args.command=='weekly-plan':
            from .runner import weekly_plan
            result=weekly_plan(args.date);atomic_json(args.out,result);result={'out':args.out,'capacity_events':len(result['events']['ledger/pools.jsonl'])}
        elif args.command=='apply':
            from .runner import apply_plan
            result=apply_plan(read_json(args.plan));result={'status':result['status'],'run_id':result['plan']['run_id']}
        elif args.command=='repair-meta':
            from .runner import repair_meta
            result=repair_meta(args.date,dry_run=args.dry_run)
        elif args.command=='backfill-ingest':
            from .facts import backfill
            result=backfill(write=args.write)
        elif args.command=='recover-fields':
            from .recovery import recover_fields
            result=recover_fields(cache=args.cache,apply=args.apply)
        elif args.command=='research':
            from .research import run
            result=run(args.start,args.end,args.out,diagnostic=args.diagnostic)
        elif args.command=='stage':
            from .ingest import stage
            batches=read_json(ROOT/'data/universe.json')['batches']
            if not 1<=args.batch<=len(batches):raise ValueError('batch index out of range')
            result=stage(args.source,args.date,batches[args.batch-1],args.out)
        elif args.command=='publish':
            from .ingest import publish
            result=publish(args.packet)
        elif args.command=='sync-plan':
            from .sync import outbox
            result=outbox(read_json(ROOT/'state.json'),read_json(args.remote) if args.remote else None);atomic_json(args.out,result)
            result={'out':args.out,'status':result['status']}
        elif args.command=='sync-ack':
            from .sync import acknowledge
            result=acknowledge(read_json(args.outbox),read_json(args.remote));atomic_json(args.outbox,result)
            result={'status':result['status']}
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except (ValueError,KeyError,TypeError,OSError) as e:
        print(f'ERROR: {e}',file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
