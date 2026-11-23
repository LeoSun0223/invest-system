from .io import ROOT, read_json, digest

def load_policy(version=None, root=ROOT):
    index=read_json(root/'policies/index.json')
    version=version or index['active']
    p=read_json(root/'policies'/f'v{version}.json')
    if digest(p)!=index['snapshots'][version]: raise ValueError('policy hash mismatch: '+version)
    return p

def for_card(card, root=ROOT):
    version=card.get('policy_version')
    if not version: version='1.8.1-frozen' if str(card.get('rule_version','')).startswith('1.8') else None
    if not version: raise ValueError('card policy binding required')
    return load_policy(version,root)

def version_for_day(day, root=ROOT):
    """The snapshot in force on `day`: a policy activated early must not judge earlier days."""
    index=read_json(root/'policies/index.json')
    best=None
    for version in index['snapshots']:
        p=read_json(root/'policies'/f'v{version}.json')
        if digest(p)!=index['snapshots'][version]:raise ValueError('policy hash mismatch: '+version)
        if str(p.get('effective_from',''))<=str(day)[:10] and (best is None or str(p['effective_from'])>str(best['effective_from'])):
            best=p
    return best or load_policy(root=root)
