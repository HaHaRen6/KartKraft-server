"""Foreground Tk dashboard for the read-only KartKraft network probe."""
import argparse
from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import threading
import sys
_runtime = Path(sys.executable).parent
os.environ.setdefault('TCL_LIBRARY', str(_runtime/'tcl/tcl8.6'))
os.environ.setdefault('TK_LIBRARY', str(_runtime/'tcl/tk8.6'))
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import uuid

from kartkraft_net_monitor import WORKSPACE, LIMIT, load_history, queue_level, worker
from server_ui_language import chinese

BG, CARD, TEXT, MUTED = '#101923', '#1b2838', '#e7effa', '#9eb1c8'
COLORS = dict(none=MUTED,ok='#5cdbbd',warning='#f5c76b',danger='#ff8585')


class Monitor:
    def __init__(self, root, replay=None, profile=None, *, embedded=False, record_root=None, enable_worker=True,
                 translate=chinese):
        self.root = root
        self.window = root.winfo_toplevel()
        self.embedded = embedded
        self.tr = translate
        self.enable_worker = enable_worker
        self.record_base = Path(record_root) if record_root else WORKSPACE/'runs/net-monitor'
        self.record_root = self.record_base
        self.record_root.mkdir(parents=True,exist_ok=True)
        self.stop = threading.Event()
        self.closed = False
        self.profile = None
        self.pending_profile = None
        self.switch_pending = False
        self.waiting_message = '等待本机 KartKraft 启动 · 启动后自动连接'
        self.out = queue.Queue(maxsize=2)
        self.thread = None
        self.current = {}
        self.latest_live = {}
        self.history_file = None
        self.points = deque(maxlen=400)
        self.peak = None
        self.channel_peaks = {}
        self.table_rows = {}
        self.table_order = []
        self.process_key = None
        if not embedded:
            root.title('KartKraft 联机调试')
        # Geometry is in physical pixels after SetProcessDPIAware. Bound Tk's
        # point-to-pixel scale too, so 150% desktops do not hide bottom controls.
        if not embedded:
            root.tk.call('tk','scaling',min(float(root.tk.call('tk','scaling')),4/3))
        root.configure(bg=BG)
        if not embedded:
            root.geometry(f'{min(1120,root.winfo_screenwidth()-80)}x{min(820,root.winfo_screenheight()-100)}+60+40')
            root.minsize(850,680)
            root.protocol('WM_DELETE_WINDOW',self.close)
        style = ttk.Style(root)
        if not embedded: style.theme_use('clam')
        style.configure('Monitor.Treeview',background=CARD,foreground=TEXT,fieldbackground=CARD,
                        font=('Microsoft YaHei UI',10),rowheight=27,borderwidth=0)
        style.configure('Monitor.Treeview.Heading',background='#26394d',foreground=TEXT,
                        font=('Microsoft YaHei UI',10,'bold'),relief='flat')
        style.map('Monitor.Treeview',background=[('selected','#355577')])
        style.configure('Monitor.TButton',font=('Microsoft YaHei UI',10),padding=(10,5))
        self.build()
        if embedded:
            self.set_profile(profile)
        elif enable_worker:
            self._start_worker(profile)
        self.root.after(100,self.poll)
        if not embedded: self.root.after(200,lambda: (self.root.lift(),self.root.focus_force()))
        if replay:
            self.open_history(Path(replay))

    def label(self,parent,text='',size=10,color=TEXT,bg=BG,**kw):
        return tk.Label(parent,text=text,font=('Microsoft YaHei UI',size),fg=color,bg=bg,**kw)

    def build(self):
        outer = tk.Frame(self.root,bg=BG,padx=20,pady=14)
        outer.pack(fill='both',expand=True)
        top = tk.Frame(outer,bg=BG)
        top.pack(fill='x')
        self.label(top,'KartKraft 联机调试',20).pack(side='left')
        if not self.embedded:
            self.topmost = tk.BooleanVar(value=True)
            tk.Checkbutton(top,text='置顶',variable=self.topmost,command=lambda:self.root.attributes('-topmost',self.topmost.get()),
                           bg=BG,fg=MUTED,selectcolor=CARD,activebackground=BG,activeforeground=TEXT,
                           font=('Microsoft YaHei UI',10)).pack(side='right')
            self.root.attributes('-topmost',True)
        self.status = self.label(outer,'正在查找本机游戏…',11,color=MUTED,anchor='w')
        self.status.pack(fill='x',pady=(5,10))
        cards = tk.Frame(outer,bg=BG)
        cards.pack(fill='x')
        self.values = {}
        for n,(key,title,hint) in enumerate([
            ('current','当前最大通道占用','未确认可靠消息 · 每通道独立计数'),
            ('peak','本次监视采样峰值','短于采样间隔的峰值可能漏采'),
            ('connections','远端连接 / 通道','仅当前网络世界，排除旧连接对象')]):
            frame = tk.Frame(cards,bg=CARD,padx=16,pady=10)
            frame.grid(row=0,column=n,sticky='nsew',padx=(0,10 if n<2 else 0))
            cards.columnconfigure(n,weight=1)
            self.label(frame,title,11,MUTED,CARD,anchor='w').pack(fill='x')
            self.values[key] = self.label(frame,'—',27,TEXT,CARD,anchor='w')
            self.values[key].pack(fill='x')
            self.label(frame,hint,9,MUTED,CARD,anchor='w').pack(fill='x')
        self.info = self.label(outer,'地图 —   |   Tick 上限 —   |   碰撞 —',10,color=MUTED,anchor='w')
        self.info.pack(fill='x',pady=(10,4))
        self.graph = tk.Canvas(outer,height=135,bg=CARD,highlightthickness=0)
        self.graph.pack(fill='x')
        self.graph.bind('<Configure>',lambda _:self.draw_graph())
        self.label(outer,'普通发送溢出阈值 255 / 通道；黄线 192、红线 240 是窗口预警值。只读采样，不改游戏或扩大队列。',9,MUTED,anchor='w').pack(fill='x',pady=(4,7))
        table = tk.Frame(outer,bg=BG)
        table.pack(fill='both',expand=True)
        columns = ('connection','channel','actor','waiting','usage','peak')
        self.table = ttk.Treeview(table,columns=columns,show='headings',height=6,style='Monitor.Treeview')
        for key,title,width in zip(columns,('连接','通道','对象','排队数','占用 / 255','采样峰值'),(195,55,310,65,90,75)):
            self.table.heading(key,text=title)
            self.table.column(key,width=width,minwidth=50,anchor='w' if key in ('connection','actor') else 'center')
        for level,color in COLORS.items():
            self.table.tag_configure(level,foreground=color)
        self.table.pack(side='left',fill='both',expand=True)
        scroll = ttk.Scrollbar(table,orient='vertical',command=self.table.yview)
        scroll.pack(side='right',fill='y')
        self.table.configure(yscrollcommand=scroll.set)
        self.counters = self.label(outer,'本日志：溢出 —   |   连接关闭 —   |   加入 —   |   乱序快照 —',10,color=MUTED,anchor='w')
        self.counters.pack(fill='x',pady=(9,4))
        self.events = tk.Text(outer,height=4,bg=CARD,fg=MUTED,font=('Microsoft YaHei UI',9),
                              borderwidth=0,padx=10,pady=5,state='disabled',wrap='word')
        self.events.pack(fill='x')
        bottom = tk.Frame(outer,bg=BG)
        bottom.pack(fill='x',pady=(10,0))
        ttk.Button(bottom,text='导出当前快照',command=self.export,style='Monitor.TButton').pack(side='left')
        ttk.Button(bottom,text='打开历史采样',command=self.choose_history,style='Monitor.TButton').pack(side='left',padx=8)
        ttk.Button(bottom,text='返回实时',command=self.live,style='Monitor.TButton').pack(side='left')
        self.sample_status = self.label(bottom,'4 Hz 队列采样 · 1 Hz 写入记录',9,MUTED)
        self.sample_status.pack(side='right')
        self.path = self.label(outer,'记录目录：'+str(self.record_root),9,MUTED,anchor='w',wraplength=1000)
        self.path.pack(fill='x',pady=(6,0))

    def reset_view(self):
        self.points.clear()
        self.peak = None
        self.channel_peaks.clear()

    def consume(self, r):
        self.current = r
        key = json.dumps(r.get('process'),sort_keys=True)
        if r.get('process') is not None and key != self.process_key:
            self.reset_view()
            self.process_key = key
        value = r.get('max_queue')
        try:
            stamp = datetime.fromisoformat(r['utc']).timestamp()
        except (ValueError,KeyError):
            stamp = datetime.now().timestamp()
        self.points.append((stamp,value))
        if value is not None:
            self.peak = max(self.peak or 0,value)
        for c in r.get('channels',[]):
            self.channel_peaks[c['key']] = max(c['waiting'],self.channel_peaks.get(c['key'],0))

    def render(self):
        r = self.current
        value = r.get('max_queue')
        level = queue_level(value)
        color = COLORS[level]
        history = bool(self.history_file)
        role = self.tr(r.get('role') or '游戏')
        if history:
            status = self.tr('历史回放')+' · '+self.history_file.name+' · '+self.tr(r.get('scope','非实时数据'))
            status_color = COLORS['warning']
        elif r.get('status') == 'error':
            status,status_color = self.tr('采集暂停 · {error}',error=self.tr(r.get('message','未知错误'))),COLORS['danger']
        elif r.get('status') == 'waiting':
            status,status_color = self.tr(self.waiting_message),MUTED
        elif r.get('connection_count') == 0:
            status,status_color = self.tr('已读取{role} · 当前暂无远端连接',role=role),MUTED
        else:
            status,status_color = self.tr('实时监视 · {role} · {count} 个远端连接',role=role,count=r.get('connection_count','—')),color
        self.status.configure(text=status,fg=status_color)
        self.values['current'].configure(text=f'{value} / {LIMIT}' if value is not None else '— / 255',fg=color)
        self.values['peak'].configure(text=str(self.peak) if self.peak is not None else '—',fg=COLORS[queue_level(self.peak)])
        conns = r.get('connection_count')
        self.values['connections'].configure(text=f"{conns if conns is not None else '—'} / {len(r.get('channels',[]))}")
        log = r.get('log') or {}
        yesno = lambda v:self.tr('开启' if v is True else '关闭' if v is False else '—')
        runtime = r.get('runtime') or {}
        tick = runtime.get('tick',log.get('tick'))
        pid = (r.get('process') or {}).get('pid','—')
        self.info.configure(text=self.tr(
            '地图 {map}   |   本进程网络Tick上限 {tick}   |   当前阶段碰撞 {collision}   |   PID {pid}',
            map=r.get('world') or log.get('map') or '—',tick=tick if tick is not None else '—',
            collision=yesno(runtime.get('collision',log.get('collision'))),pid=pid))
        self.update_channels(r.get('channels',[]))
        self.counters.configure(text=self.tr('本日志累计')+' · '+'   |   '.join(f'{self.tr(label)} {log.get(k,"—")}' for k,label in
                                   [('overflows','溢出'),('closes','连接关闭'),('joins','加入'),('out_of_order','乱序快照')]))
        if log.get('caught_up') is False:
            self.counters.configure(text=self.counters.cget('text')+'   · '+self.tr('正在追读日志'))
        if self.events is not None:
            events = '\n'.join(f"{e['time']}  {e['text']}" for e in log.get('events',[])[-5:])
            if not events:
                events = '暂无日志事件。历史队列采样可能未包含事件日志。' if history else '等待游戏日志。连接数为0时，不显示虚构的队列占用。'
            self.events.configure(state='normal')
            self.events.delete('1.0','end')
            self.events.insert('end',events)
            self.events.configure(state='disabled')
        duration = r.get('sample_ms')
        self.sample_status.configure(text=('历史采样时间：'+r.get('utc','')) if history else
                                     f"4 Hz目标 · 本次读取 {duration if duration is not None else '—'} ms · 每5秒刷新对象")
        self.path.configure(text='记录目录：'+str(self.record_root))
        self.draw_graph()

    def update_channels(self, channels):
        rows={}
        for channel in channels:
            key=channel['key']
            count=channel['waiting']
            rows[f'channel-{key}']=(
                (channel['connection'],channel['channel'],channel['actor'],count,
                 f'{count/LIMIT:.1%}',self.channel_peaks.get(key,count)),
                (queue_level(count),),
            )
        for iid in self.table_rows.keys()-rows.keys():
            self.table.delete(iid)
        for iid, row in rows.items():
            if iid not in self.table_rows:
                self.table.insert('','end',iid=iid,values=row[0],tags=row[1])
            elif row!=self.table_rows[iid]:
                self.table.item(iid,values=row[0],tags=row[1])
        order=list(rows)
        if order!=self.table_order:
            self.table.set_children('',*order)
        self.table_rows=rows
        self.table_order=order

    def draw_graph(self):
        c = self.graph
        c.delete('all')
        w,h = c.winfo_width(),c.winfo_height()
        left,right,top,bottom = 45,w-18,25,h-24
        c.create_text(left,12,anchor='w',fill=MUTED,font=('Microsoft YaHei UI',9),text='最近 60 秒 · 最大单通道排队数')
        y = lambda v: bottom-min(v,LIMIT)/LIMIT*(bottom-top)
        for value,col in [(0,'#304458'),(192,'#665940'),(240,'#794a4c'),(255,'#485364')]:
            c.create_line(left,y(value),right,y(value),fill=col,dash=(3,4))
            c.create_text(left-7,y(value),text=str(value),anchor='e',fill=MUTED,font=('Segoe UI',8))
        valid = [(t,v) for t,v in self.points if v is not None]
        if not valid:
            c.create_text(w/2,h/2+5,text='尚未采集到通道队列',fill=MUTED,font=('Microsoft YaHei UI',11))
            return
        end = self.points[-1][0]
        previous = None
        for t,value in self.points:
            if t < end-60:
                continue
            if value is None:
                previous = None
                continue
            x = left+(t-(end-60))/60*(right-left)
            point = (x,y(value))
            if previous:
                c.create_line(*previous,*point,fill=COLORS[queue_level(value)],width=2)
            c.create_oval(x-2,point[1]-2,x+2,point[1]+2,fill=COLORS[queue_level(value)],outline='')
            previous = point
        c.create_text(left,h-9,anchor='w',text='−60 秒',fill=MUTED,font=('Microsoft YaHei UI',8))
        c.create_text(right,h-9,anchor='e',text='当前采样',fill=MUTED,font=('Microsoft YaHei UI',8))

    def poll(self):
        if self.closed: return
        if self.switch_pending:
            if self.thread is not None and self.thread.is_alive():
                self.root.after(200,self.poll)
                return
            self.switch_pending = False
            self.out = queue.Queue(maxsize=2)
            if self.pending_profile is not None and self.enable_worker:
                self._start_worker(self.pending_profile)
        changed = False
        while True:
            try:
                r = self.out.get_nowait()
            except queue.Empty:
                break
            self.latest_live = r
            if not self.history_file:
                if r.get('status')=='waiting' and self.current.get('status')=='waiting':
                    continue
                self.consume(r)
                changed = True
        if changed:
            self.render()
        if not self.closed:
            self.root.after(200,self.poll)

    def _start_worker(self,profile):
        self.stop = threading.Event()
        self.thread = threading.Thread(target=worker,args=(self.out,self.stop,self.record_root,profile),daemon=True)
        self.thread.start()

    def set_profile(self,profile,waiting_message=None):
        target = Path(profile).resolve() if profile is not None else None
        message_changed=waiting_message is not None and waiting_message!=self.waiting_message
        if waiting_message is not None: self.waiting_message = waiting_message
        if target == self.profile:
            if not self.history_file and (not self.current or (message_changed and self.current.get('status')=='waiting')):
                self.current = dict(status='waiting',channels=[],max_queue=None,utc=datetime.now().astimezone().isoformat())
                self.render()
            return
        self.stop.set()
        self.profile = target
        self.pending_profile = target
        self.switch_pending = True
        self.record_root = self.record_base/('target-'+target.name) if target else self.record_base
        self.record_root.mkdir(parents=True,exist_ok=True)
        self.latest_live = dict(status='waiting',channels=[],max_queue=None,utc=datetime.now().astimezone().isoformat())
        if not self.history_file:
            self.reset_view(); self.process_key = None; self.consume(self.latest_live); self.render()

    def choose_history(self):
        name = filedialog.askopenfilename(parent=self.window,title=self.tr('打开队列历史采样'),
                                          initialdir=WORKSPACE/'runs',filetypes=[(self.tr('JSONL 采样'),'*.jsonl')])
        if name:
            self.open_history(Path(name))

    def read_history(self,path):
        return load_history(path)

    def open_history(self,path):
        try:
            rows = self.read_history(path)
            self.history_file = Path(path)
            self.reset_view()
            for r in rows:
                self.consume(r)
            self.render()
        except Exception as exc:
            messagebox.showerror(self.tr('无法打开历史采样'),self.tr(str(exc)),parent=self.window)

    def live(self):
        self.history_file = None
        self.reset_view()
        self.consume(getattr(self,'latest_live',dict(status='waiting',channels=[],max_queue=None)))
        self.render()

    def export(self):
        path = self.record_root/(datetime.now().strftime('snapshot-%Y%m%d-%H%M%S-')+uuid.uuid4().hex[:6]+'.json')
        data = dict(snapshot=self.current,source='history' if self.history_file else 'live',
                    source_file=str(self.history_file) if self.history_file else None,
                    sampled_peak=self.peak,history_points=list(self.points),limit=LIMIT)
        path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        messagebox.showinfo(self.tr('已导出快照'),str(path),parent=self.window)

    def close(self):
        if not self.embedded: self.root.withdraw()
        self.shutdown(self.root.destroy)

    def shutdown(self,callback=None):
        self.closed = True
        self.stop.set()
        # Keep Python alive briefly so the worker can close its read-only handle/log.
        def finish():
            if self.thread is not None and self.thread.is_alive():
                self.root.after(100,finish)
            elif callback:
                callback()
        finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replay',type=Path)
    parser.add_argument('--profile',type=Path)
    args = parser.parse_args()
    import msvcrt
    state = WORKSPACE/'runs/net-monitor'
    state.mkdir(parents=True,exist_ok=True)
    lock = (state/'window.lock').open('a+b')
    lock.seek(0,2)
    if lock.tell() == 0:
        lock.write(b'0');lock.flush()
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,'联机调试监视器已打开，请切换到已有窗口。','KartKraft 联机调试',0x40)
        lock.close()
        return
    (state/'window.pid').write_text(str(os.getpid()),encoding='ascii')
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError,OSError):
        pass
    root = tk.Tk()
    Monitor(root,args.replay,args.profile)
    try:
        root.mainloop()
    finally:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
        lock.close()


if __name__ == '__main__':
    main()
