from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'work'))
from server_launcher import Launcher
from server_launcher_model import DEFAULTS
scale=float(sys.argv[1])
with patch('server_launcher.current_profile',return_value=None),patch('server_launcher.load_settings',return_value=DEFAULTS):
 root=tk.Tk(); root.withdraw(); root.tk.call('tk','scaling',scale*4/3); app=Launcher(root)
 w,h=root.minsize(); root.geometry(f'{w}x{h}'); root.deiconify(); root.update()
 def visible(t):
    x=t.winfo_rootx()-root.winfo_rootx(); y=t.winfo_rooty()-root.winfo_rooty()
    assert t.winfo_ismapped() and t.winfo_height()>10 and t.winfo_width()>12,(str(t),t.winfo_geometry())
    assert 0<=x<=root.winfo_width()-t.winfo_width() and 0<=y<=root.winfo_height()-t.winfo_height(),(str(t),x,y)
 def children(t):
    for child in t.winfo_children():
        yield child
        yield from children(child)
 for code in ('zh','en'):
    if code=='en':
        app.language.set('English'); app.change_language()
    app.monitor.consume(dict(utc='2026-11-16T08:00:00+00:00',status='connected',role='\u72ec\u7acb\u670d\u52a1\u5668',
        connection_count=1,world='AMSP_Parent',runtime={'tick':30,'collision':True},max_queue=1,
        channels=[dict(key='1',connection='remote',channel=2,actor='RaceGameState',waiting=1)]))
    app.monitor.render(); root.update_idletasks()
    app.messages.put(('line','server','SERVER READY - AMSP')); app.poll(); root.update_idletasks()
    assert all(t.winfo_width()>=t.winfo_reqwidth() for t in (app.start,app.stop,app.client,app.check,app.save,app.copy_remote))
    assert app.copy_remote.winfo_rootx()>app.save.winfo_rootx()
    assert 'disabled' in app.catalog_widgets[0].state()
    app.messages.put(('exit','server',0)); app.poll(); root.update_idletasks()
    combo=app.catalog_widgets[0]
    print(scale,code,root.geometry(),[t.winfo_geometry() for t in (combo,app.monitor.graph,app.log,app.save)])
    for t in [*(w for w in app.inputs if w.master is not app.race_settings_row and w.master.master is not app.race_settings_row),
              app.session_time,app.log,app.start,app.stop,app.client,app.copy_remote]:
        visible(t)
    ip,port=[entry for entry in app.inputs if isinstance(entry,ttk.Entry) and
             str(entry.cget('textvariable')) in (str(app.listen_address),str(app.listen_port))]
    assert ip.master is port.master and ip.grid_info()['row']==port.grid_info()['row']
    assert [child.cget('text') for child in ip.master.winfo_children() if isinstance(child,tk.Label)]==['IP','PORT']
    app.session_mode.set('race'); app.refresh_mode_fields(); root.update_idletasks()
    for t in (*app.mode_fields['race'],app.session_lap_limit,app.race_steps,app.log):
        visible(t)
    threshold,=app.race_settings_row.grid_slaves(row=1)
    controls=[t for t in app.race_settings_row.winfo_children() if t is not threshold]+[app.collision_label,app.collision_check]
    for t in controls:
        visible(t)
        assert str(t.grid_info()['in'])==str(app.race_settings_row)
        assert t.grid_info()['row']==0
        assert t.winfo_width()>=t.winfo_reqwidth(),(scale,code,t.cget('text') if isinstance(t,tk.Label) else str(t))
        assert t.winfo_rootx()+t.winfo_width()<=app.race_settings_row.winfo_rootx()+app.race_settings_row.winfo_width()
    for t in threshold.winfo_children():
        visible(t)
    app.active_settings={**DEFAULTS,'SessionMode':'race','RaceMinDrivers':3}
    app.profile=Path('server-layout-smoke')
    app.ready=True
    with patch('server_launcher.race_start_status',return_value={'count':1,'released':False}):
        app.refresh_session_panel(); root.update_idletasks()
        visible(app.start_race_button)
        assert app.start_race_button.winfo_width()>=app.start_race_button.winfo_reqwidth()
    app.ready=False; app.active_settings=None; app.profile=None
    app.session_mode.set('practice'); app.refresh_mode_fields(); root.update_idletasks()
    visible(app.collision_check)
    assert str(app.collision_check.grid_info()['in'])==str(app.collision_check.master)
    app.show_monitor(); root.update_idletasks()
    for t in (app.monitor.graph,app.monitor.table,app.monitor.counters,app.monitor_direction):
        visible(t)
    graph,table=app.monitor.graph,app.monitor.table
    assert graph.winfo_rooty()==table.winfo_rooty()
    assert graph.winfo_rootx()+graph.winfo_width()<table.winfo_rootx()
    assert abs(graph.winfo_width()/(graph.winfo_width()+table.winfo_width())-.3)<.03
    assert app.monitor.graph.find_all()
    assert combo.identify(combo.winfo_width()-11,combo.winfo_height()//2).endswith('downarrow')
    root.tk.call('ttk::combobox::Post',str(combo)); root.update_idletasks()
    assert root.tk.call('winfo','ismapped',str(combo)+'.popdown')
    root.tk.call('ttk::combobox::Unpost',str(combo))
    app.tabs.select(app.session_page); root.update_idletasks()
 assert app.form()['Track']=='AMSP' and app.form()['Language']=='en'
 assert app.monitor.table.item(app.monitor.table.get_children()[0],'values')[2]=='RaceGameState'
 for t in children(root):
    if isinstance(t,ttk.Checkbutton):
        assert 'selected' in t.state()
        t.invoke(); assert 'selected' not in t.state()
 assert not app.form()['Collisions'] and not app.autoscroll.get()
 app.monitor.shutdown(); root.destroy()
