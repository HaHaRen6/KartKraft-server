from pathlib import Path
import sys, tkinter as tk
from unittest.mock import patch
from time import perf_counter
from statistics import median
from datetime import datetime,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'work'))
from server_launcher import Launcher
from server_launcher_model import DEFAULTS
with patch('server_launcher.current_profile',return_value=None),patch('server_launcher.load_settings',return_value=DEFAULTS),patch('server_launcher.PACKAGE',Path(__file__).resolve().parents[2]/'dev/local-evidence/bench'):
    root=tk.Tk(); root.withdraw(); app=Launcher(root)
    root.geometry('1500x950'); root.deiconify(); root.update()
    start=datetime.fromisoformat('2026-11-16T08:00:00+00:00')
    channels=[dict(key=str(i),connection='Peer',channel=i,actor='RaceGameState',waiting=i%4) for i in range(24)]
    for i in range(240):
        app.monitor.consume(dict(utc=(start+timedelta(seconds=i*.25)).isoformat(),
            status='connected',connection_count=1,max_queue=i%4,channels=channels))
    app.monitor.render(); root.update_idletasks()
    assert app.monitor.graph.find_all(),app.monitor.graph.winfo_geometry()
    ticks=[]
    for _ in range(20):
        t=perf_counter()
        app.monitor.render()
        root.update_idletasks()
        ticks.append((perf_counter()-t)*1000)
    print('render_ms_median',round(median(ticks),2),'max',round(max(ticks),2),'canvas_items',len(app.monitor.graph.find_all()))
    for i in range(1000): app.messages.put(('line','server','[INFO] joined race session / '+str(i)+' sample text '*5))
    t=perf_counter()
    for _ in range(5):
        app.poll(); root.update_idletasks()
    print('log_1000_ms',round((perf_counter()-t)*1000,2))
    app.monitor.shutdown(); root.destroy()
