"""Light, compact view of the existing read-only network monitor."""
import tkinter as tk
from tkinter import ttk
import re

from kartkraft_net_monitor_ui import Monitor
from kartkraft_net_monitor import LIMIT, queue_level
from server_ui_language import UiText
from server_ui_style import SoftCard

BG = '#ffffff'
INK = '#172b46'
MUTED = '#65758b'
BLUE = '#1765e8'
LINE = '#d9e2ef'
COLORS = dict(none=MUTED, ok=BLUE, warning='#a96908', danger='#c33139')


class ServerMonitorPanel(Monitor):
    def __init__(self, root, *, on_events=None, translate=None, **kwargs):
        self.on_events = on_events
        self.seen_events = set()
        self.seen_profile = None
        super().__init__(root, embedded=True, translate=translate or UiText(), **kwargs)

    def label(self, parent, text='', size=9, color=INK, bg=BG, **kw):
        return tk.Label(parent, text=text, font=('Microsoft YaHei UI', size+3), fg=color, bg=bg, **kw)

    def build(self):
        self.root.configure(bg=BG)
        self.scale=float(self.root.tk.call('tk','scaling'))/(4/3)
        dp=lambda value:round(value*self.scale)
        style = ttk.Style(self.root)
        style.configure('ServerMonitor.Treeview', background=BG, fieldbackground=BG,
                        foreground=INK, font=('Microsoft YaHei UI', 12), rowheight=dp(33),
                        borderwidth=0)
        style.configure('ServerMonitor.Treeview.Heading', background='#edf2f8',
                        foreground=INK, font=('Microsoft YaHei UI', 12, 'bold'), relief='flat')
        style.map('ServerMonitor.Treeview', background=[('selected', '#deebff')],
                  foreground=[('selected', INK)])
        outer = tk.Frame(self.root, bg=BG)
        outer.pack(fill='both', expand=True)
        self.detail = tk.Frame(outer,bg=BG)
        self.status = self.label(self.detail,size=8,color=MUTED,anchor='w')
        self.cards = cards = tk.Frame(outer, bg=BG)
        cards.pack(fill='x')
        self.values = {}
        for i, (key, title) in enumerate([('connections', '连接数'), ('channels', '通道数'),
                                          ('current', '当前排队'), ('peak', '采样峰值')]):
            cards.columnconfigure(i, weight=1, uniform='metrics')
            card = SoftCard(cards,scale=self.scale,canvas_bg=BG,fill='#f2f6fd',padx=14,pady=6)
            card.grid(row=0, column=i, sticky='nsew', padx=(0, 8 if i < 3 else 0))
            self.tr.caption(self.label(card.content,color=MUTED,bg='#f2f6fd',anchor='w'),title).pack(fill='x')
            self.values[key] = self.label(card.content,'—',19,bg='#f2f6fd',anchor='w')
            self.values[key].pack(fill='x')
        self.info = self.label(self.detail,'',size=8,color=MUTED,anchor='w')
        self.sample_status = self.label(self.detail,'',size=8,color=MUTED)
        self.sample_status.pack(side='right',padx=(8,0))
        self.info.pack(side='left')
        direction_row=tk.Frame(outer,bg=BG)
        direction_row.pack(fill='x',pady=(4,5))
        self.tr.caption(self.label(direction_row,color=MUTED),'发送方向').pack(side='left',padx=(0,8))
        self.direction=self.tr.caption(self.label(direction_row,color=BLUE),'独服 → 客机')
        self.direction.pack(side='left')
        plots = tk.Frame(outer,bg=BG)
        plots.pack(fill='both',expand=True)
        self.plots=plots
        chart_head=tk.Frame(plots,bg=BG)
        chart_head.pack(fill='x',padx=2,pady=(0,4))
        self.tr.caption(self.label(chart_head,size=8),'可靠消息队列 · 最近 60 秒').pack(side='left')
        for title,command in [('返回实时',self.live),('历史采样',self.choose_history),
                              ('导出快照',self.export)]:
            button=ttk.Button(chart_head,command=command,style='Small.TButton')
            self.tr.caption(button,title).pack(side='right',padx=(4,0))
        panels=tk.Frame(plots,bg=BG)
        panels.pack(fill='both',expand=True)
        panels.columnconfigure(0,weight=3,uniform='panels')
        panels.columnconfigure(1,weight=7,uniform='panels')
        panels.rowconfigure(0,weight=1)
        chart_card=SoftCard(panels,scale=self.scale,canvas_bg=BG,fill=BG,border=LINE,padx=6,pady=6)
        chart_card.grid(row=0,column=0,sticky='nsew',padx=(0,dp(8)))
        self.graph = tk.Canvas(chart_card.content,height=dp(113),width=dp(180),bg=BG,highlightthickness=0)
        self.graph.pack(fill='both',expand=True)
        self.graph_redraw=None
        self.graph.bind('<Configure>',self.schedule_graph)
        table_card=SoftCard(panels,scale=self.scale,canvas_bg=BG,fill=BG,border=LINE,padx=6,pady=6)
        table_card.grid(row=0,column=1,sticky='nsew')
        table=table_card.content
        columns = ('connection', 'channel', 'actor', 'waiting', 'usage', 'peak')
        self.table = ttk.Treeview(table, columns=columns,
                                 displaycolumns=('channel', 'actor', 'waiting', 'peak'),
                                 show='headings', height=2, style='ServerMonitor.Treeview')
        for key, width in [('channel', 32), ('actor', 146), ('waiting', 65), ('peak', 46)]:
            self.table.column(key, width=dp(width), minwidth=dp(width if key != 'actor' else 80),
                              stretch=key == 'actor', anchor='w' if key == 'actor' else 'center')
        self.localize_headings()
        for level, color in COLORS.items():
            self.table.tag_configure(level, foreground=color)
        self.table.pack(side='left', fill='both', expand=True)
        scroll = ttk.Scrollbar(table, command=self.table.yview)
        scroll.pack(side='right', fill='y')
        self.table.configure(yscrollcommand=scroll.set)
        self.empty_table=self.tr.caption(self.label(table,color=MUTED),'暂无数据')
        self.counters=self.label(plots,size=8,anchor='w')
        self.counters.pack(before=panels,side='bottom',fill='x',pady=(4,0))
        self.events = None
        self.path = self.label(outer, '')

    def localize_headings(self):
        for key, title in [('channel','#'),('actor','对象'),('waiting','排队'),('peak','峰值')]:
            self.table.heading(key,text=self.tr(title))

    def refresh_language(self):
        self.localize_headings()
        self.render()

    def read_history(self, path):
        rows=[row for row in super().read_history(path) if row.get('role')=='独立服务器']
        if not rows:
            raise ValueError('请选择含独立服务器记录的采样文件。')
        return rows

    def render(self):
        super().render()
        r = self.current
        if self.history_file or r.get('status')=='error' or r.get('runtime') or r.get('world') or (
                r.get('status')=='waiting' and self.status.cget('text')):
            show_status=self.history_file or r.get('status') in ('error','waiting')
            if show_status:
                self.info.pack_forget()
                if not self.status.winfo_manager():
                    self.status.pack(side='left')
            else:
                self.status.pack_forget()
                if not self.info.winfo_manager():
                    self.info.pack(side='left')
            if not self.detail.winfo_manager():
                self.detail.pack(before=self.plots,fill='x',pady=(4,0))
        else:
            self.detail.pack_forget()
        value = r.get('max_queue')
        self.values['current'].configure(text=str(value) if value is not None else '—', fg=COLORS[queue_level(value)])
        self.values['peak'].configure(fg=COLORS[queue_level(self.peak)])
        connections = r.get('connection_count')
        self.values['connections'].configure(text=str(connections) if connections is not None else '—')
        self.values['channels'].configure(text=str(len(r.get('channels', []))) if connections is not None else '—')
        self.status.configure(fg=COLORS['warning'] if self.history_file else
                              COLORS['danger'] if r.get('status') == 'error' else MUTED)
        self.sample_status.configure(text=self.tr('历史回放' if self.history_file else '4 Hz 采样 · 1 Hz 记录'))
        if r.get('channels'):
            self.empty_table.place_forget()
        elif not self.empty_table.winfo_manager():
            self.empty_table.place(relx=.5,rely=.65,anchor='center')
        if self.on_events and not self.history_file:
            profile_key = str(self.profile)
            if profile_key != self.seen_profile:
                self.seen_events.clear()
                self.seen_profile = profile_key
            for event in (r.get('log') or {}).get('events', []):
                key = ('seq', event['seq']) if 'seq' in event else ('text', event.get('time'), event.get('text'))
                if key not in self.seen_events:
                    self.seen_events.add(key)
                    text=event.get('text','')
                    scene=re.fullmatch(r'场景 (.+) · Tick上限 (.+)',text)
                    if scene:
                        text=self.tr('场景 {map} · Tick上限 {tick}',map=scene[1],tick=scene[2])
                    elif text.startswith('可靠队列溢出'):
                        text=self.tr('可靠队列溢出')+text[len('可靠队列溢出'):]
                    else:
                        text=self.tr(text)
                    self.on_events(self.tr('网络')+' · '+event.get('time','')+'  '+text)

    def schedule_graph(self,_event):
        if self.graph_redraw is None:
            self.graph_redraw=self.graph.after_idle(self.draw_graph)

    def draw_graph(self):
        c = self.graph
        if self.graph_redraw is not None:
            c.after_cancel(self.graph_redraw)
            self.graph_redraw=None
        c.delete('all')
        w, h = c.winfo_width(), c.winfo_height()
        if w < 90 or h < 42:
            return
        dp=lambda value:round(value*self.scale)
        left, right, top, bottom = dp(43), w - dp(13), dp(14), h - dp(23)
        y = lambda value: bottom - min(value, LIMIT) / LIMIT * (bottom - top)
        for value in (0, 128, 255):
            c.create_line(left, y(value), right, y(value), fill=LINE, dash=(3, 4))
            c.create_text(left - dp(5), y(value), text=str(value), anchor='e', fill=MUTED, font=('Segoe UI', 11))
        valid = [(t, v) for t, v in self.points if v is not None]
        if not valid:
            c.create_text((left + right) / 2, (top + bottom) / 2,
                          text=self.tr('暂无采样'), fill=MUTED, font=('Microsoft YaHei UI', 12))
        else:
            end = self.points[-1][0]
            coordinates=[]
            level=None

            def draw_segment():
                if len(coordinates)>=4:
                    c.create_line(*coordinates,fill=COLORS[level],width=2)
                elif coordinates:
                    x,y=coordinates
                    c.create_oval(x-1,y-1,x+1,y+1,fill=COLORS[level],outline='')

            for stamp, value in self.points:
                if stamp < end - 60:
                    continue
                if value is None:
                    draw_segment()
                    coordinates=[]
                    level=None
                    continue
                point = (left + (stamp - end + 60) / 60 * (right - left), y(value))
                next_level=queue_level(value)
                if level is not None and next_level!=level:
                    draw_segment()
                    coordinates=coordinates[-2:]
                level=next_level
                coordinates.extend(point)
            draw_segment()
        c.create_text(left, h-dp(12), anchor='w', text=self.tr('−60 秒'), fill=MUTED, font=('Segoe UI', 11))
        c.create_text(right, h-dp(12), anchor='e', text=self.tr('现在'), fill=MUTED, font=('Microsoft YaHei UI', 11))
