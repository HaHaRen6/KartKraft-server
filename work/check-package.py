import ctypes, hashlib, json, os, pathlib, sys, tempfile
root = pathlib.Path(__file__).resolve().parent.parent
os.environ['TCL_LIBRARY'] = str(root/'runtime/tcl/tcl8.6')
os.environ['TK_LIBRARY'] = str(root/'runtime/tcl/tk8.6')
import frida, pefile, tkinter, ssl, bz2, lzma, sqlite3
assert all(pathlib.Path(p).resolve().is_relative_to(root) for p in sys.path if p), sys.path
assert frida.__version__ == '17.26.3'
tcl = tkinter.Tcl()
for source in (root/'work').glob('*.py'):
    compile(source.read_text(encoding='utf-8-sig'), str(source), 'exec')
print(json.dumps(dict(status='ok', python=sys.version.split()[0], frida=frida.__version__, tcl=tcl.eval('info patchlevel'), independent_paths=True)))
