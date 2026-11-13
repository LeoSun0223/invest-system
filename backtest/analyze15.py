#!/usr/bin/env python3
"""Current shared-policy replay. Original 8-slot model is archived as historical evidence."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
if __name__=='__main__':
    from invest.__main__ import main
    sys.exit(main(['research']+sys.argv[1:]))
