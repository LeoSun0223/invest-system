"""Strict local IO; journaled, idempotent append-only transactions."""
import contextlib
import fcntl
import hashlib
import json
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def digest(value):
    data = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()

def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))

def atomic_json(path, value, indent=2):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.'+path.name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(value, f, ensure_ascii=False, indent=indent, allow_nan=False)
            f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def read_jsonl(path):
    path = Path(path)
    if not path.exists(): return []
    rows = []
    with path.open(encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            if not line.strip(): continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict): raise ValueError('expected object')
            except (ValueError, TypeError) as e:
                raise ValueError(f'{path}:{n}: invalid ledger row: {e}') from e
            rows.append(row)
    return rows

@contextlib.contextmanager
def lock(path):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(f, fcntl.LOCK_UN)

def assert_writable(root=ROOT):
    if (Path(root)/'maintenance.json').exists():
        raise ValueError('maintenance.json present: business writes disabled')

def append_events(path, rows):
    """Identical event_id is a no-op. Conflicting identity fails before writing."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with lock(str(path)+'.lock'):
        # Complete only a byte-for-byte matching torn journal event. Never delete or rewrite bytes.
        if path.exists():
            raw=path.read_bytes()
            if raw and not raw.endswith(b'\n'):
                tail=raw.rsplit(b'\n',1)[-1]
                try: json.loads(tail)
                except (ValueError,UnicodeDecodeError):
                    candidates=[json.dumps(r,ensure_ascii=False,allow_nan=False).encode() for r in rows]
                    matches=[b for b in candidates if b.startswith(tail)]
                    if len(matches)!=1:raise ValueError('torn ledger tail does not match journal event')
                    with path.open('ab') as f:f.write(matches[0][len(tail):]+b'\n');f.flush();os.fsync(f.fileno())
                else:
                    with path.open('ab') as f:f.write(b'\n');f.flush();os.fsync(f.fileno())
        existing = read_jsonl(path)
        ids = {r['event_id']: r for r in existing if r.get('event_id')}
        pending = []
        for row in rows:
            eid = row.get('event_id')
            if not eid: raise ValueError('new events require event_id')
            if eid in ids:
                if ids[eid] != row: raise ValueError(f'event_id collision: {eid}')
            else: pending.append(row); ids[eid] = row
        with path.open('a', encoding='utf-8') as f:
            for row in pending: f.write(json.dumps(row, ensure_ascii=False, allow_nan=False)+'\n')
            f.flush(); os.fsync(f.fileno())
    return len(pending)

def transact(root, plan, maintenance=False):
    """Roll forward a durable plan after a crash; ledger additions precede state.

    plan: run_id, input_state_hash, state, events {relative_path: [event]}, outbox.
    Retry by run_id uses the exact journaled payload, never recalculates events.
    """
    root = Path(root)
    if not maintenance: assert_writable(root)
    rid = plan['run_id']
    if not rid or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in rid):
        raise ValueError('invalid run_id')
    with lock(root/'runs/.lock'):
        jp = root/'runs'/f'{rid}.json'
        if jp.exists():
            journal = read_json(jp)
            if digest(journal['plan']) != digest(plan): raise ValueError('run_id payload changed')
            if journal['status'] == 'committed': return journal
            current_hash=digest(read_json(root/'state.json'))
            if current_hash not in (plan['input_state_hash'],digest(plan['state'])):raise ValueError('recovery state diverged; reconcile explicitly')
        else:
            for other in (root/'runs').glob('*.json'):
                if read_json(other).get('status')=='prepared':raise ValueError('unfinished journal must be recovered first: '+other.name)
            current = read_json(root/'state.json')
            if digest(current) != plan['input_state_hash']: raise ValueError('stale state plan')
            if 'state' not in plan: raise ValueError('state missing')
            for rel in plan.get('events', {}):
                if not rel.startswith('ledger/') or '..' in Path(rel).parts: raise ValueError('invalid ledger path')
            journal = {'status':'prepared', 'plan':plan}; atomic_json(jp, journal)
        for rel, rows in plan.get('events', {}).items(): append_events(root/rel, rows)
        atomic_json(root/'state.json', plan['state'])
        atomic_json(root/'outbox'/f'{rid}.json', plan.get('outbox', {'status':'not_requested'}))
        journal['status'] = 'committed'; atomic_json(jp, journal)
        return journal
