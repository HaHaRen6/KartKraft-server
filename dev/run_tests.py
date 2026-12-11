"""Run launcher regressions with the bundled runtime; never start the game."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'work'))
os.environ['TCL_LIBRARY'] = str(root / 'runtime/tcl/tcl8.6')
os.environ['TK_LIBRARY'] = str(root / 'runtime/tcl/tk8.6')
scratch = root / 'dev/local-evidence/test-tmp'
scratch.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(scratch)
tests = unittest.defaultTestLoader.discover(str(root / 'tests'), pattern='test_*.py')
result = unittest.TextTestRunner(verbosity=2).run(tests)
sys.exit(0 if result.wasSuccessful() else 1)
