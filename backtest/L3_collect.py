#!/usr/bin/env python3
"""Retired destructive collector. Preserve raw assets; use invest stage/publish."""
def _retired(*args,**kwargs):
    raise RuntimeError('旧归集器已退役。用 python3 -m invest stage 校验，再用 publish 明确发布；历史源在 archives/legacy-code/backtest。')
cmd_A=cmd_B=cmd_C=cmd_D=cmd_fin=cmd_val=cmd_groups=_retired
if __name__=='__main__':
    import sys
    print('旧归集器已退役；不会写入任何文件。请运行 python3 -m invest --help',file=sys.stderr)
    sys.exit(2)
