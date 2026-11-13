"""Card IDs are permanent; patches take effect at their recorded time, not entry."""
from copy import deepcopy
from .io import read_jsonl, digest

CONTROL = {'id','card_id','event_id','status','action','ref_id','correction_of','ts','date','effective_at','schema_version'}

def event_date(row):
    return str(row.get('effective_at') or row.get('date') or row.get('ts') or '')[:10]

def card_id(row):
    return row.get('card_id') or row.get('ref_id') or row.get('id')

def fold(rows, asof=None):
    cards = {}; seen = {}; issues = []
    for n,row in enumerate(rows,1):
        if asof and event_date(row)>asof: continue
        eid = row.get('event_id')
        if eid in seen and eid:
            if seen[eid]!=row: raise ValueError(f'conflicting event_id {eid}')
            continue
        if eid: seen[eid]=row
        cid = card_id(row)
        if not cid or not row.get('code'): continue
        status, action = row.get('status'), row.get('action','').upper()
        ispatch = status=='CORRECTION' or action in ('STOP_RAISE','STOP_LOWER','CARD_BIND')
        if ispatch and cid not in cards:
            issues.append({'line':n,'kind':'orphan_patch','card_id':cid}); continue
        if cid not in cards:
            cards[cid]={'id':cid, '_events':[],'account_id':row.get('account_id','paper')}
        c = cards[cid]; c['_events'].append(deepcopy(row))
        patch = row.get('changes') or {k:v for k,v in row.items() if v is not None}
        if ispatch: patch={k:v for k,v in patch.items() if k not in CONTROL}
        c.update(patch); c['id']=cid
        if status=='VOID' or action=='CARD_VOID': c['status']='VOID'
        if action in ('CLOSED','STOP_FILLED') or status=='CLOSED': c['status']='CLOSED'
        elif status=='PARTIAL' or action=='PARTIAL_SELL':c['status']='OPEN'
        if action=='PENDING_STOP': c['status']='PENDING_STOP'
        if action=='STOP_LOWER': c['rule_break']=True
    return cards,issues

def load_cards(path, asof=None):
    return fold(read_jsonl(path), asof)[0]

def initial_card(card):
    """Preserve the entry snapshot; later stop/target edits stay in _events."""
    events=card.get('_events',[])
    if not events: return deepcopy(card)
    initial={}; opened=False
    for r in events:
        if opened: break
        if r.get('status')=='CORRECTION':
            initial.update({k:v for k,v in (r.get('changes') or r).items() if k not in CONTROL and v is not None})
        else: initial.update({k:v for k,v in r.items() if v is not None})
        if r.get('status') in ('OPEN','CLOSED'): opened=True
    initial['id']=card['id'];initial['_events']=events
    return initial

def effective_rows(rows, keys, adjudications=()):
    """Append corrections resolve explicitly by event_id; legacy business duplicates stay flagged."""
    byid={r.get('event_id',f'legacy:{i+1}'):r for i,r in enumerate(rows)}
    superseded={r['correction_of'] for r in rows if r.get('correction_of')}
    excluded={h for a in adjudications for h in a.get('exclude_sha256',[])}
    active=[r for i,r in byid.items() if i not in superseded and r.get('action')!='ADJUDICATION' and digest(r) not in excluded]
    groups={}
    for r in active: groups.setdefault(tuple(r.get(k) for k in keys),[]).append(r)
    return active,[k for k,v in groups.items() if len(v)>1]
