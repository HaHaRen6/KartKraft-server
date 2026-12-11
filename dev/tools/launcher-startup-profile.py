import sys, time
from pathlib import Path
from unittest.mock import patch
start=time.perf_counter()
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'work'))
from server_launcher import Launcher, tk
from server_launcher_model import DEFAULTS
import server_ui_style
import server_launcher
original=Launcher.configure_styles
def measured(self):
    begin=time.perf_counter(); original(self); print('styles_ms',round(1000*(time.perf_counter()-begin),1))
Launcher.configure_styles=measured
if hasattr(server_launcher,'round_controls'):
    native=server_launcher.round_controls
    def controls(*args):
        begin=time.perf_counter(); v=native(*args); print('custom_images_ms',round(1000*(time.perf_counter()-begin),1)); return v
    server_launcher.round_controls=controls
with patch('server_launcher.current_profile',return_value=None),patch('server_launcher.load_settings',return_value=DEFAULTS),patch('server_launcher.PACKAGE',Path(__file__).resolve().parents[2]/'dev/local-evidence/bench'):
    t=time.perf_counter()
    root=tk.Tk(); root.withdraw()
    print('tk_setup_ms',round(1000*(time.perf_counter()-t),1))
    t=time.perf_counter()
    app=Launcher(root)
    print('launcher_ms',round(1000*(time.perf_counter()-t),1))
    root.deiconify()
    root.update()
    print('first_paint_ms',round(1000*(time.perf_counter()-start),1))
    print('native_label_hit',app.start.identify(app.start.winfo_width()//2,app.start.winfo_height()//2))
    app.monitor.shutdown()
    root.destroy()
