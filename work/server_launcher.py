"""Portable KartKraft launcher: settings, live status, logs and actions."""
import ctypes
from collections import deque
from datetime import datetime, timezone, timedelta
import json
from math import ceil, sqrt
import msvcrt
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
import uuid

RUNTIME = Path(sys.executable).parent
os.environ.setdefault('TCL_LIBRARY', str(RUNTIME/'tcl/tcl8.6'))
os.environ.setdefault('TK_LIBRARY', str(RUNTIME/'tcl/tk8.6'))
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from server_launcher_model import (
    PACKAGE, DEFAULTS, PORT_ERROR, RACE_WAIT_ERROR, RACE_LAPS_ERROR, RACE_MIN_DRIVERS_ERROR, SESSION_MODES,
    MAPS, VEHICLES, load_settings, save_settings, launch, request_stop, describe_event, current_profile, ready_settings,
    remote_setup_command, remote_steam_options, race_start_status, request_race_start,
)
from server_ui_language import UiText
from server_ui_style import SoftCard

BG='#edf3fa'; CARD='#ffffff'; INK='#101f37'; MUTED='#4e6079'; BLUE='#1262eb'; GREEN='#168047'; LINE='#cbdcf2'
TITLE='KartKraft 服务器启动器'
FORM_FONT=('Microsoft YaHei UI',13)
LANGUAGES={'中文':'zh','English':'en'}
SESSION_FILL='#e4eeff'
RACE_PHASES={'pre_race':'赛前等待','rolling':'滚动发车','racing':'正赛进行中'}
PHASE_LABELS={**RACE_PHASES,'preparing':'正在准备','practice':'练习中','results':'赛后结果'}
TIMING_COLUMNS={'position':'名次','driver':'车手','laps':'已完成圈数','last':'上一圈','validity':'上一圈状态','best':'最快有效圈'}
RESULT_COLUMNS={'position':'名次','driver':'车手','grid':'发车位','status':'完赛状态','laps':'已完成圈数',
                'time':'用时','gap':'距榜首','best':'最快有效圈'}
RESULT_STATUS={'Finished':'完赛','DidNotFinish':'未完赛','DidNotStart':'未发车','Disqualified':'取消资格'}
LAP_COLUMNS={'number':'圈次','time':'单圈用时','validity':'有效性'}


def lap_time_text(seconds):
    if seconds is None:
        return '—'
    millis=round(seconds*1000)
    return f'{millis//60000}:{millis//1000%60:02d}.{millis%1000:03d}'


def switch_image(root, scale, selected, disabled):
    radius=max(8,round(11*scale))
    width=4*radius
    label_gap=max(6,round(8*scale))
    image=tk.PhotoImage(master=root,width=width+label_gap,height=radius*2)

    def capsule(x, y, w, r, color):
        for row in range(2*r):
            inset=r-round(sqrt(r*r-(row-r+.5)**2))
            image.put(color,to=(x+inset,y+row,x+w-inset,y+row+1))

    track=('#9fbce5' if selected else '#d9e2ef') if disabled else (BLUE if selected else '#a5b4c7')
    capsule(0,0,width,radius,track)
    gap=max(2,round(3*scale))
    diameter=2*(radius-gap)
    offset=width-diameter-gap if selected else gap
    capsule(offset,gap,diameter,radius-gap,'#f3f6fa' if disabled else CARD)
    return image


def log_level(text):
    if re.search(r'\b(error|fatal|failed|failure|overflow)\b|失败|溢出|无法', text, re.I): return '错误'
    if re.search(r'\bwarn(ing)?\b|警告', text, re.I): return '警告'
    return '信息'


class Launcher:
    def __init__(self, root):
        self.root=root; self.messages=queue.Queue(); self.process=None; self.profile=None
        self.started_at=None; self.ready=False; self.stopping=False; self.closing=False; self.helper_busy=False
        self.inputs=[]; self.log_records=deque(maxlen=1000)
        self.pending_logs=deque(maxlen=1000)
        self.log_flush_id=None
        self.monitor=None; self.last_monitor_follow=0
        self.active_settings=None; self.session_rendered=None; self.timing_rendered=None
        self.result_rows=(); self.result_window=None
        self.session_profile=None; self.cleared_profile=None
        self.timing_drivers={}; self.lap_window=None; self.lap_target=None
        self.ready_since=None
        self.log_filter=tk.StringVar(value='全部'); self.autoscroll=tk.BooleanVar(value=True)
        load_error=None
        try:
            settings=load_settings()
        except (ValueError,OSError) as e:
            settings=DEFAULTS
            load_error=str(e)
        self.tr=UiText(settings['Language'])
        self.language=tk.StringVar(value=next(name for name,code in LANGUAGES.items() if code==self.tr.language))
        self.status_text='●  未启动'
        self.clock_value='—'
        self.catalog_widgets=[]
        self.track_options={self.tr(label):code for label,code in MAPS.items()}
        self.vehicle_options={self.tr(label):code for label,code in VEHICLES.items()}
        root.title(self.tr(TITLE))
        self.ui_scale=float(root.tk.call('tk','scaling'))/(4/3)
        root.configure(bg=BG)
        self.configure_styles()
        outer=tk.Frame(root,bg=BG,padx=14,pady=14); outer.pack(fill='both',expand=True)
        outer.columnconfigure(0,weight=1)
        header=tk.Frame(outer,bg=BG); header.grid(row=0,column=0,sticky='ew',padx=2,pady=(0,10))
        heading=tk.Frame(header,bg=BG)
        heading.pack(side='left')
        self.label(heading,TITLE,20,bg=BG,bold=True).pack(anchor='w')
        self.label(heading,'首次加入前，请先单人驾驶所选车型并退出。',9,MUTED,BG).pack(anchor='w',pady=(2,0))
        language=ttk.Combobox(header,textvariable=self.language,values=list(LANGUAGES),
                              state='readonly',width=9,font=FORM_FONT)
        language.pack(side='right',anchor='n')
        language.bind('<<ComboboxSelected>>',self.change_language)
        self.label(header,'语言/Language',9,MUTED,BG).pack(side='right',anchor='n',padx=(0,8),pady=7)
        outer.rowconfigure(2,weight=3)
        outer.rowconfigure(3,weight=1,minsize=round(220*self.ui_scale))
        command_card=self.card(outer)
        command_card.grid(row=1,column=0,sticky='ew',pady=(0,10))
        bar=command_card.content
        self.status=self.label(bar,'',14,MUTED,bold=True)
        self.status.pack(side='left')
        self.set_status(self.status_text,MUTED)
        tk.Frame(bar,bg='#a5b6cf',width=1,height=round(24*self.ui_scale)).pack(side='left',padx=(12,0))
        self.endpoint=self.label(bar,'',10)
        self.endpoint.pack(side='left',padx=10)
        tk.Frame(bar,bg='#a5b6cf',width=1,height=round(24*self.ui_scale)).pack(side='left')
        actions=tk.Frame(bar,bg=CARD)
        actions.pack(side='right')
        self.start=self.tr.caption(ttk.Button(actions,command=self.start_server,style='Command.Primary.TButton'),'启动服务器')
        self.start.pack(side='left',padx=(0,6))
        self.stop=self.tr.caption(ttk.Button(actions,command=self.stop_server,state='disabled',style='Command.Danger.TButton'),'停止服务器')
        self.stop.pack(side='left',padx=(0,6))
        self.client=self.tr.caption(ttk.Button(actions,command=self.start_client,state='disabled',style='Command.TButton'),'启动本机客机')
        self.client.pack(side='left',padx=(0,8))
        self.check=self.tr.caption(ttk.Button(actions,style='Command.TButton',
                                             command=lambda:self.helper('Check-Package.ps1','环境检查')),'检查环境')
        self.check.pack(side='left',padx=(0,6))
        self.save=self.tr.caption(ttk.Button(actions,command=self.save_form,style='Command.TButton'),'保存设置')
        self.save.pack(side='left',padx=(0,6))
        self.inputs.append(self.save)
        self.copy_remote=self.tr.caption(ttk.Button(actions,command=self.open_remote_launch_options,
                                                    style='Command.TButton'),'复制远程启动项')
        self.copy_remote.pack(side='left')

        body=tk.Frame(outer,bg=BG)
        body.grid(row=2,column=0,sticky='nsew',pady=(0,10))
        body.columnconfigure(0,weight=2,uniform='main')
        body.columnconfigure(1,weight=1,uniform='main')
        body.rowconfigure(0,weight=1)
        status_card=self.card(body)
        status_card.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        self.status_area=status_card.content
        self.tabs=ttk.Notebook(self.status_area,style='Launcher.TNotebook')
        self.tabs.pack(fill='both',expand=True)
        self.tabs.enable_traversal()
        self.session_page=tk.Frame(self.tabs,bg=CARD)
        self.monitor_surface=tk.Frame(self.tabs,bg=CARD,pady=12)
        self.tabs.add(self.session_page,text=self.tr('赛场信息'))
        self.tabs.add(self.monitor_surface,text=self.tr('联机调试'))
        self.build_session_panel()

        settings_card=self.card(body)
        settings_card.grid(row=0,column=1,sticky='nsew')
        form=settings_card.content
        form.columnconfigure(1,weight=1)
        self.label(form,'设置',14,bold=True).grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,7))
        self.label(form,'基础设置',12,BLUE,bold=True).grid(row=1,column=0,columnspan=2,sticky='w',pady=(0,3))
        self.track=tk.StringVar()
        self.vehicle=tk.StringVar()
        self.session_mode=tk.StringVar(value=DEFAULTS['SessionMode'])
        self.minutes=tk.StringVar(value='15')
        self.race_wait=tk.StringVar()
        self.race_laps=tk.StringVar()
        self.race_min_drivers=tk.StringVar()
        self.tick=tk.StringVar(value='30')
        self.listen_address=tk.StringVar(value=DEFAULTS['ListenAddress'])
        self.listen_port=tk.StringVar(value=str(DEFAULTS['ListenPort']))
        self.collisions=tk.BooleanVar(value=True)
        self.exe=tk.StringVar()
        self.label(form,'场次模式',color=MUTED).grid(row=2,column=0,sticky='w',padx=(0,10),pady=3)
        mode_row=tk.Frame(form,bg=CARD)
        mode_row.grid(row=2,column=1,sticky='ew',pady=3)
        for column,(mode,title) in enumerate(SESSION_MODES.items()):
            mode_row.columnconfigure(column,weight=1,uniform='session_mode')
            button=ttk.Radiobutton(mode_row,variable=self.session_mode,value=mode,
                                   command=self.refresh_mode_fields,style='SessionMode.TRadiobutton')
            self.tr.caption(button,title).grid(row=0,column=column,sticky='ew',padx=(0,2 if column==0 else 0))
            self.inputs.append(button)
        self.catalog_widgets.append(self.add_choice(form,3,'地图',self.track,list(self.track_options)))
        self.catalog_widgets.append(self.add_choice(form,4,'车辆级别',self.vehicle,list(self.vehicle_options)))
        self.add_choice(form,5,'练习时长 / 分钟',self.minutes,[str(x) for x in range(3,16)])
        practice_fields=form.grid_slaves(row=5)
        race_row=self.race_settings_row=tk.Frame(form,bg=CARD)
        race_row.grid(row=5,column=0,columnspan=2,sticky='ew',pady=3)
        self.mode_fields={'practice':practice_fields,'race':[race_row]}
        for column,title,variable,minimum,maximum,step in (
            (0,'等待 / 秒',self.race_wait,30,300,5),
            (2,'圈数',self.race_laps,1,99,1),
        ):
            self.label(race_row,title,8,MUTED).grid(row=0,column=column,sticky='w',padx=(0,4))
            entry=ttk.Spinbox(race_row,textvariable=variable,from_=minimum,to=maximum,increment=step,width=3)
            entry.grid(row=0,column=column+1,sticky='w',padx=(0,5))
            self.inputs.append(entry)
        threshold=tk.Frame(race_row,bg=CARD)
        threshold.grid(row=1,column=0,columnspan=6,sticky='w',pady=(4,0))
        self.label(threshold,'发车人数门槛',8,MUTED).pack(side='left',padx=(0,5))
        minimum=ttk.Spinbox(threshold,textvariable=self.race_min_drivers,from_=0,to=24,width=3)
        minimum.pack(side='left',padx=(0,8))
        self.inputs.append(minimum)
        self.label(threshold,'0 = 按倒计时',8,MUTED).pack(side='left')
        self.collision_label=self.label(form,'',color=MUTED)
        self.collision_text=tk.StringVar()
        self.collisions.trace_add('write',self.refresh_collision_text)
        self.refresh_collision_text()
        self.collision_check=ttk.Checkbutton(form,textvariable=self.collision_text,variable=self.collisions,
                                             style='Switch.TCheckbutton')
        self.inputs.append(self.collision_check)

        tk.Frame(form,bg=LINE,height=1).grid(row=8,column=0,columnspan=2,sticky='ew',pady=10)
        advanced=tk.Frame(form,bg=CARD)
        advanced.grid(row=9,column=0,columnspan=2,sticky='ew')
        self.label(advanced,'进阶设置',12,BLUE,bold=True).pack(side='left')
        path_button=self.tr.caption(ttk.Button(advanced,command=self.toggle_game_path,style='Small.TButton'),'游戏路径…')
        path_button.pack(side='right')
        self.inputs.append(path_button)
        network_row=tk.Frame(form,bg=CARD)
        network_row.grid(row=10,column=0,columnspan=2,sticky='ew',pady=3)
        network_row.columnconfigure(1,weight=1)
        self.label(network_row,'IP',color=MUTED).grid(row=0,column=0,sticky='w',padx=(0,8))
        listen_entry=ttk.Entry(network_row,textvariable=self.listen_address,width=15,font=FORM_FONT)
        listen_entry.grid(row=0,column=1,sticky='ew',padx=(0,12))
        self.label(network_row,'PORT',color=MUTED).grid(row=0,column=2,sticky='w',padx=(0,8))
        port_entry=ttk.Entry(network_row,textvariable=self.listen_port,width=6,font=FORM_FONT)
        port_entry.grid(row=0,column=3,sticky='ew')
        self.inputs.extend((listen_entry,port_entry))
        self.add_choice(form,11,'网络 Tick / 秒',self.tick,['30','45','60'])

        path_label=self.label(form,'游戏路径',color=MUTED)
        path_label.grid(row=14,column=0,sticky='w',pady=3)
        pathbox=tk.Frame(form,bg=CARD)
        pathbox.grid(row=14,column=1,sticky='ew',pady=3)
        pathbox.columnconfigure(0,weight=1)
        ent=ttk.Entry(pathbox,textvariable=self.exe,width=8,font=FORM_FONT)
        ent.grid(row=0,column=0,sticky='ew')
        browse=self.tr.caption(ttk.Button(pathbox,command=self.browse,style='Small.TButton'),'浏览')
        browse.grid(row=0,column=1,padx=(6,0))
        path_hint=self.label(form,'留空自动检测 Steam 库。',8,MUTED)
        path_hint.grid(row=15,column=0,columnspan=2,sticky='w',pady=(1,0))
        self.path_fields=(path_label,pathbox,path_hint)
        self.path_inputs=(ent,browse)
        for widget in self.path_fields:
            widget.grid_remove()
        log_card=self.card(outer)
        log_card.grid(row=3,column=0,sticky='nsew',pady=(0,10))
        log_area=log_card.content
        loghead=tk.Frame(log_area,bg=CARD); loghead.pack(fill='x',pady=(0,8))
        self.label(loghead,'日志区',16,bold=True).pack(side='left',padx=(0,20))
        for name in ('全部','警告','错误'):
            button=ttk.Radiobutton(loghead,value=name,variable=self.log_filter,command=self.render_logs,
                                   style='Filter.TRadiobutton')
            self.tr.caption(button,name).pack(side='left',padx=(0,6))
        auto=ttk.Checkbutton(loghead,variable=self.autoscroll,style='Switch.TCheckbutton')
        self.tr.caption(auto,'自动滚动').pack(side='left',padx=12)
        self.tr.caption(ttk.Button(loghead,command=self.open_logs,style='Small.TButton'),'打开日志目录').pack(side='right')
        logbox=tk.Frame(log_area,bg=CARD,highlightbackground=LINE,highlightthickness=1)
        logbox.pack(fill='both',expand=True)
        self.log=tk.Text(logbox,wrap='word',height=8,bg=CARD,fg=INK,font=('Consolas',13),
                         relief='flat',padx=10,pady=4,state='disabled')
        self.log.pack(side='left',fill='both',expand=True)
        self.log.bind('<Destroy>',self.cancel_log_flush)
        self.log.tag_configure('警告',foreground='#94600c'); self.log.tag_configure('错误',foreground='#b92c39')
        scroll=ttk.Scrollbar(logbox,command=self.log.yview); scroll.pack(side='right',fill='y')
        self.log.configure(yscrollcommand=scroll.set)

        footer=tk.Frame(outer,bg=BG)
        footer.grid(row=4,column=0,sticky='ew')
        self.clock=self.label(footer,'',8,MUTED,BG)
        self.clock.pack(side='left')
        self.label(footer,'单次服务最长 20 分钟',8,MUTED,BG).pack(side='right')
        self.refresh_clock()
        if load_error:
            self.append(self.tr('配置读取失败，暂用默认值：{error}',error=self.tr(load_error)))
        self.apply_form(settings)
        self.append(self.tr('准备就绪。请保持 Steam 登录；默认车型为 KA100，可按需选择其他级别。'))
        self.build_monitor(); self.fit_window()
        root.protocol('WM_DELETE_WINDOW',self.close); root.after(150,self.poll)

    def configure_styles(self):
        style=ttk.Style(self.root); style.theme_use('clam')
        style.configure('.',font=FORM_FONT)
        self.root.option_add('*TCombobox*Listbox.font',FORM_FONT)
        style.configure('TCombobox',padding=7,fieldbackground=CARD,foreground=INK,arrowcolor=MUTED,bordercolor=LINE)
        style.map('TCombobox',fieldbackground=[('readonly',CARD),('disabled','#eef1f5')],foreground=[('disabled','#8c97a6')])
        style.configure('TEntry',padding=7,fieldbackground=CARD,bordercolor=LINE)
        style.configure('TCheckbutton',background=CARD,foreground=INK)
        style.map('TCheckbutton',background=[('active',CARD)],foreground=[('disabled','#8c97a6')])
        off,on,disabled_off,disabled_on=self.switch_images=[
            switch_image(self.root,self.ui_scale,selected,disabled)
            for disabled in (False,True) for selected in (False,True)
        ]
        # Keep the image at its native size when the text needs a taller row.
        style.element_create('Switch.indicator','image',off,('disabled','selected',disabled_on),
                             ('disabled',disabled_off),('selected',on),sticky='')
        style.layout('Switch.TCheckbutton',[('Checkbutton.padding',{'sticky':'nswe','children':[
            ('Switch.indicator',{'side':'left','sticky':''}),
            ('Checkbutton.focus',{'side':'left','children':[('Checkbutton.label',{'sticky':'w'})]})
        ]})])
        style.configure('Switch.TCheckbutton',padding=(0,2))
        style.configure('TButton',padding=(14,9),background='#f8faff',foreground=INK,bordercolor=LINE,lightcolor=CARD,darkcolor=LINE,relief='flat')
        style.map('TButton',background=[('disabled','#eef1f5'),('active','#e7effc')],foreground=[('disabled','#98a2b0')])
        style.configure('Small.TButton',padding=(9,5),font=('Microsoft YaHei UI',12))
        style.configure('Primary.TButton',background=BLUE,foreground='white',bordercolor=BLUE,font=(*FORM_FONT,'bold'))
        style.map('Primary.TButton',background=[('disabled','#e8edf4'),('active','#0f53c6')],foreground=[('disabled','#98a2b0'),('!disabled','white')],bordercolor=[('disabled',LINE),('!disabled',BLUE)])
        style.configure('Danger.TButton',background=CARD,foreground='#c3323c',bordercolor='#dc5961')
        style.map('Danger.TButton',background=[('disabled','#f4f5f7'),('active','#ffedef')],foreground=[('disabled','#a1a8b2')],bordercolor=[('disabled',LINE)])
        style.layout('Filter.TRadiobutton',style.layout('TButton'))
        style.configure('Filter.TRadiobutton',padding=(14,5),background='#f8faff',foreground=MUTED,bordercolor=LINE)
        style.map('Filter.TRadiobutton',background=[('selected',BLUE),('active','#e7effc')],foreground=[('selected','white')])
        style.layout('SessionMode.TRadiobutton',style.layout('TButton'))
        style.configure('SessionMode.TRadiobutton',padding=(7,4),background='#e7effa',foreground=INK,anchor='center')
        style.map('SessionMode.TRadiobutton',background=[('selected',BLUE),('active','#d9e8fd')],
                  foreground=[('selected','white'),('disabled',MUTED)])
        style.configure('Session.Horizontal.TProgressbar',background=BLUE,troughcolor='#d6e4f7',bordercolor=SESSION_FILL,thickness=6)
        style.configure('Session.Treeview',rowheight=max(24,round(self.ui_scale*27)),
                        background=CARD,fieldbackground=CARD,foreground=INK,font=('Microsoft YaHei UI',11))
        style.configure('Session.Treeview.Heading',background=SESSION_FILL,foreground=INK,font=('Microsoft YaHei UI',10,'bold'))
        height=max(3,round(self.ui_scale*4))
        plain,selected=self.tab_images=[tk.PhotoImage(master=self.root,width=4,height=height) for _ in range(2)]
        plain.put(LINE,to=(0,height-1,4,height))
        selected.put(BLUE,to=(0,0,4,height))
        style.element_create('LauncherTab.underline','image',plain,('selected',selected),sticky='ew')
        style.layout('Launcher.TNotebook.Tab',[
            ('Notebook.padding',{'sticky':'nswe','children':[
                ('LauncherTab.underline',{'side':'bottom','sticky':'ew'}),
                ('Notebook.label',{'sticky':'nsew'}),
            ]}),
        ])
        # Keep the native page background to avoid delaying the first window redraw.
        style.configure('Launcher.TNotebook',background=CARD,bordercolor=CARD,lightcolor=CARD,
                        darkcolor=CARD,borderwidth=0,tabmargins=0)
        style.configure('Launcher.TNotebook.Tab',background=CARD,padding=(16,4,16,2),
                        font=('Microsoft YaHei UI',16,'bold'),foreground=MUTED)
        style.map('Launcher.TNotebook.Tab',foreground=[('selected',BLUE),('active',INK)])
        style.configure('Command.TButton',padding=(10,7),font=('Microsoft YaHei UI',12))
        style.configure('Command.Primary.TButton',padding=(10,7),font=('Microsoft YaHei UI',12,'bold'))
        style.configure('Command.Danger.TButton',padding=(10,7),font=('Microsoft YaHei UI',12))

    def card(self,parent):
        return SoftCard(parent,scale=self.ui_scale,canvas_bg=BG,fill=CARD,border=LINE,
                        shadow=True,padx=16,pady=10)

    def build_session_panel(self):
        page=self.session_page
        ttk.Separator(page).pack(fill='x')
        card=SoftCard(page,scale=self.ui_scale,canvas_bg=CARD,fill=SESSION_FILL,padx=16,pady=18)
        card.pack(fill='x',pady=(23,16))
        band=card.content
        band.columnconfigure(0,weight=2,uniform='timing')
        band.columnconfigure(2,weight=4,uniform='timing')
        phase=tk.Frame(band,bg=SESSION_FILL)
        phase.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        badge=SoftCard(phase,scale=self.ui_scale,canvas_bg=SESSION_FILL,fill=BLUE,padx=13,pady=4)
        badge.place(relx=.5,rely=.5,anchor='center')
        self.session_phase=self.label(badge.content,'',12,CARD,BLUE,bold=True)
        self.session_phase.pack()
        tk.Frame(band,bg='#a5b6cf',width=1).grid(row=0,column=1,sticky='ns',pady=7)
        timing=tk.Frame(band,bg=SESSION_FILL,padx=10)
        timing.grid(row=0,column=2,sticky='nsew')
        clock=tk.Frame(timing,bg=SESSION_FILL)
        clock.pack(expand=True)
        self.session_time_title=self.label(clock,'',9,MUTED,SESSION_FILL)
        self.session_time_title.pack(side='left',padx=(0,16))
        self.session_time=self.label(clock,'',23,INK,SESSION_FILL,bold=True)
        self.session_time.pack(side='left')
        self.race_detail=tk.Frame(page,bg=CARD)
        self.race_steps=tk.Frame(self.race_detail,bg=CARD)
        self.step_labels={}
        for index,(key,title) in enumerate((('pre_race','赛前等待'),('rolling','滚动发车'),('racing','正赛'))):
            if index:
                self.label(self.race_steps,'→',7,MUTED).pack(side='left')
            label=self.label(self.race_steps,title,7,MUTED,padx=3)
            label.pack(side='left')
            self.step_labels[key]=label
        self.session_progress=ttk.Progressbar(self.race_detail,style='Session.Horizontal.TProgressbar',
                                              maximum=100,length=150)
        self.lap_limit_row=tk.Frame(self.race_detail,bg=CARD)
        self.lap_limit_row.pack(side='right')
        self.label(self.lap_limit_row,'正赛圈数',8,MUTED).pack(side='left')
        self.session_lap_limit=self.label(self.lap_limit_row,'',9,INK,bold=True)
        self.session_lap_limit.pack(side='left',padx=(7,0))
        self.race_steps.pack(side='left')
        self.start_race_button=self.tr.caption(ttk.Button(self.race_detail,command=self.start_race,
                                               style='Small.TButton',state='disabled'),'开始正赛')

        self.session_summary=tk.Frame(page,bg=CARD)
        self.session_summary.pack(fill='x')
        self.session_best=self.label(self.session_summary,'',9,BLUE,bold=True,anchor='e',
                                     justify='right',wraplength=round(280*self.ui_scale))
        self.session_best.pack(side='right',padx=(10,0))
        self.session_overview=self.label(self.session_summary,'',9,INK,anchor='w',justify='left')
        self.session_overview.pack(side='left',fill='both',expand=True)
        self.session_overview.bind('<Configure>',self.fit_session_overview)
        self.timing_panel=tk.Frame(page,bg=CARD)
        self.timing_panel.pack(fill='both',expand=True,pady=(8,0))
        self.timing_panel.columnconfigure(0,weight=1)
        self.timing_panel.rowconfigure(0,weight=1)
        self.timing_table=ttk.Treeview(self.timing_panel,columns=tuple(TIMING_COLUMNS),show='headings',
                                       height=5,selectmode='browse',style='Session.Treeview')
        self.timing_table.grid(row=0,column=0,sticky='nsew')
        self.bind_driver_laps(self.timing_table)
        scroll=ttk.Scrollbar(self.timing_panel,orient='vertical',command=self.timing_table.yview)
        scroll.grid(row=0,column=1,sticky='ns')
        self.timing_table.configure(yscrollcommand=scroll.set)
        self.timing_empty=self.label(self.timing_panel,'',9,MUTED)
        self.timing_empty.grid(row=1,column=0,sticky='w',pady=(5,0))
        actions=tk.Frame(self.timing_panel,bg=CARD)
        actions.grid(row=1,column=0,columnspan=2,sticky='e',pady=(5,0))
        self.clear_data_button=self.tr.caption(ttk.Button(actions,command=self.clear_session_data,
                                                         style='Small.TButton',state='disabled'),'清除数据')
        self.clear_data_button.pack(side='left',padx=(0,6))
        self.results_button=self.tr.caption(ttk.Button(actions,command=self.show_results,
                                                      style='Small.TButton',state='disabled'),'赛后成绩')
        self.results_button.pack(side='left')

    def fit_session_overview(self,event):
        wrap=max(1,event.width-6)
        if int(self.session_overview.cget('wraplength'))!=wrap:
            self.session_overview.configure(wraplength=wrap)

    def refresh_driver_timing(self, drivers, mode):
        rows=[]
        if mode=='race':
            drivers=sorted(drivers,key=lambda driver:driver.get('position') or 256)
        for driver in drivers:
            validity=driver.get('last_lap_valid')
            laps=driver.get('laps')
            rows.append((driver['id'],driver.get('position') or '—',driver['name'] or '—',laps if laps is not None else '—',
                         lap_time_text(driver.get('last_lap')),
                         '—' if validity is None else self.tr('有效' if validity else '无效'),
                         lap_time_text(driver.get('best_lap'))))
        view=(self.tr.language,mode,tuple(rows))
        if view==self.timing_rendered:
            return
        if self.timing_rendered is None or self.timing_rendered[0]!=self.tr.language:
            for column,title in TIMING_COLUMNS.items():
                self.timing_table.heading(column,text=self.tr(title),anchor='w' if column=='driver' else 'center')
        if self.timing_rendered is None or self.timing_rendered[1]!=mode:
            self.timing_table.configure(displaycolumns=tuple(TIMING_COLUMNS) if mode=='race' else tuple(TIMING_COLUMNS)[1:])
            for column,width in zip(TIMING_COLUMNS,(56,150,86,90,95,100)):
                anchor='w' if column=='driver' else 'center'
                self.timing_table.column(column,width=round(width*self.ui_scale),minwidth=35,anchor=anchor)
            self.timing_table.xview_moveto(0)
        self.timing_rendered=view
        existing=set(self.timing_table.get_children())
        for index,(driver_id,*values) in enumerate(rows):
            key=str(driver_id)
            if key in existing:
                self.timing_table.item(key,values=values)
                self.timing_table.move(key,'',index)
                existing.remove(key)
            else:
                self.timing_table.insert('',index,iid=key,values=values)
        self.timing_table.delete(*existing)

    def session_table_window(self,title,height,*,horizontal=False):
        window=tk.Toplevel(self.root)
        window.title(title)
        window.transient(self.root)
        body=tk.Frame(window,bg=CARD,padx=12,pady=12)
        body.pack(fill='both',expand=True)
        body.columnconfigure(0,weight=1)
        body.rowconfigure(0,weight=1)
        table=ttk.Treeview(body,show='headings',style='Session.Treeview',selectmode='browse',height=height)
        table.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(body,orient='vertical',command=table.yview)
        scroll.grid(row=0,column=1,sticky='ns')
        table.configure(yscrollcommand=scroll.set)
        if horizontal:
            x_scroll=ttk.Scrollbar(body,orient='horizontal',command=table.xview)
            x_scroll.grid(row=1,column=0,sticky='ew')
            table.configure(xscrollcommand=x_scroll.set)
        ttk.Button(body,text=self.tr('关闭窗口'),command=window.destroy,style='Small.TButton').grid(
            row=2,column=0,columnspan=2,sticky='e',pady=(9,0))
        window.bind('<Escape>',lambda _:window.destroy())
        return window,table,body

    def set_session_columns(self,table,columns,widths):
        table.configure(columns=tuple(columns))
        for (column,title),width in zip(columns.items(),widths):
            anchor='w' if column=='driver' else 'center'
            table.heading(column,text=self.tr(title),anchor=anchor)
            table.column(column,width=round(width*self.ui_scale),minwidth=35,anchor=anchor)

    def show_results(self):
        if not self.result_rows:
            return
        if self.result_window is not None and self.result_window.winfo_exists():
            self.result_window.lift()
            return
        self.result_window,table,_=self.session_table_window(self.tr('赛后成绩'),min(12,max(4,len(self.result_rows))))
        self.set_session_columns(table,RESULT_COLUMNS,(55,145,65,100,95,100,95,105))
        self.bind_driver_laps(table,official=True)
        for row in sorted(self.result_rows,key=lambda result:result.get('position') or 256):
            laps=row.get('laps')
            gap=row.get('gap')
            table.insert('','end',iid=str(row['id']),values=(row.get('position') or '—',row['name'] or '—',row.get('grid') or '—',
                         self.tr(RESULT_STATUS.get(row.get('status'),'—')),laps if laps is not None else '—',
                         lap_time_text(row.get('finish_time')),f'+{gap:.3f}' if gap is not None else '—',
                         lap_time_text(row.get('best_lap'))))

    def bind_driver_laps(self,table,official=False):
        def open_row(event):
            if table.identify_region(event.x,event.y)=='cell':
                self.show_driver_laps(table.identify_row(event.y),official)
        table.bind('<ButtonRelease-1>',open_row)
        table.bind('<Return>',lambda _:self.show_driver_laps(table.focus(),official))

    def lap_driver(self,key,official):
        if official:
            return next((row for row in self.result_rows if str(row['id'])==key),None)
        return self.timing_drivers.get(key)

    def show_driver_laps(self,key,official=False):
        if self.lap_driver(key,official) is None:
            return
        if self.lap_window is None or not self.lap_window.winfo_exists():
            self.lap_window,self.lap_table,body=self.session_table_window(self.tr('逐圈信息'),8,horizontal=True)
            self.lap_window.maxsize(self.root.winfo_screenwidth()-80,self.root.winfo_screenheight()-80)
            self.lap_empty=self.label(body,'',9,MUTED)
            self.lap_empty.grid(row=2,column=0,sticky='w',padx=(2,0),pady=(9,0))
            self.lap_rendered=None
        if self.lap_target!=(key,official):
            self.lap_table.yview_moveto(0)
        self.lap_target=(key,official)
        self.refresh_lap_window()
        if official and self.result_window is not None and self.result_window.winfo_exists():
            self.lap_window.transient(self.result_window)
        else:
            self.lap_window.transient(self.root)
        self.lap_window.lift()

    def refresh_lap_window(self):
        if self.lap_window is None or not self.lap_window.winfo_exists():
            return
        driver=self.lap_driver(*self.lap_target)
        if driver is None:
            return
        details=driver.get('lap_details') or ()
        name=driver.get('name') or '—'
        count=max((len(lap.get('sectors',())) for lap in details),default=0)
        view=(self.tr.language,count,name,details)
        if view==self.lap_rendered:
            return
        table=self.lap_table
        if self.lap_rendered is None or view[:2]!=self.lap_rendered[:2]:
            columns={**LAP_COLUMNS,**{f'sector{i}':f'S{i}' for i in range(1,count+1)}}
            self.set_session_columns(table,columns,(65,120,92,*(90 for _ in range(count))))
        self.lap_rendered=view
        self.lap_window.title(self.tr('{driver} · 逐圈信息',driver=name))
        self.lap_empty.configure(text='' if details else self.tr('暂无完整圈速'))
        y=table.yview()[0]
        table.delete(*table.get_children())
        for lap in details:
            validity=lap.get('valid')
            sectors=list(lap.get('sectors',()))
            values=(lap['number'],lap_time_text(lap.get('seconds')),
                    '—' if validity is None else self.tr('有效' if validity else '无效'),
                    *(f'{value:.3f}' for value in sectors),*('—' for _ in range(count-len(sectors))))
            table.insert('','end',values=values)
        table.yview_moveto(y)

    def close_session_windows(self):
        for window in (self.lap_window,self.result_window):
            if window is not None and window.winfo_exists():
                window.destroy()
        self.lap_window=self.result_window=None
        self.lap_target=None

    def clear_session_data(self):
        if self.session_profile is None:
            return
        self.cleared_profile=self.session_profile
        self.close_session_windows()
        self.refresh_session_panel()

    def refresh_mode_fields(self):
        mode=self.session_mode.get()
        for key,widgets in self.mode_fields.items():
            for widget in widgets:
                if key==mode: widget.grid()
                else: widget.grid_remove()
        if mode=='race':
            self.collision_label.configure(text=self.tr('碰撞'),font=('Microsoft YaHei UI',11))
            self.collision_label.grid(in_=self.race_settings_row,row=0,column=4,sticky='w',padx=(0,4),pady=0)
            self.collision_check.grid(in_=self.race_settings_row,row=0,column=5,sticky='w',pady=0)
        else:
            form=self.collision_label.master
            self.collision_label.configure(text=self.tr('车辆碰撞'),font=FORM_FONT)
            self.collision_label.grid(in_=form,row=7,column=0,sticky='w',padx=0,pady=3)
            self.collision_check.grid(in_=form,row=7,column=1,sticky='w',pady=3)
        self.refresh_session_panel()

    def refresh_session_panel(self):
        sample=self.monitor.latest_live if self.monitor else {}
        profile=self.profile if self.active_settings else (self.monitor.profile if self.monitor else None) or self.profile
        if profile!=self.session_profile:
            self.close_session_windows()
            self.session_profile=profile
        if not profile or sample.get('profile')!=str(profile):
            sample={}
        cleared=profile is not None and profile==self.cleared_profile
        recorded=(sample.get('log') or {}).get('results') or ()
        self.result_rows=() if cleared else recorded
        saved=(sample.get('result_settings') or {}) if recorded else {}
        active=self.active_settings or {}
        mode=active.get('SessionMode') or saved.get('session_mode') or self.session_mode.get()
        live=sample if self.ready and self.active_settings else {}
        log=live.get('log',{})
        data=live.get('session',{})
        phase=log.get('phase') if live else 'results' if self.result_rows else None
        if not phase and self.active_settings:
            phase='preparing'
        drivers=() if cleared else self.result_rows if phase=='results' and self.result_rows else data.get('drivers',())
        self.timing_drivers={str(driver['id']):driver for driver in drivers}
        self.refresh_driver_timing(drivers,mode)
        self.refresh_lap_window()
        minimum=active.get('RaceMinDrivers',0)
        gated=mode=='race' and minimum>0 and phase in ('preparing','pre_race')
        gate=race_start_status(profile) if gated and self.ready and profile else {}
        pending=bool(gate) and not gate['released'] and (profile/'START-RACE.request').is_file()
        can_start=bool(gate and gate['count'] and not gate['released'] and not pending and not self.stopping)
        timed=phase in ('practice','pre_race') and not gated
        limit=data.get('time_limit')
        remaining=data.get('remaining') if timed else None
        stamp=log.get('phase_utc')
        elapsed=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds()) if stamp else None
        # Dedicated mode can leave the replicated countdown at zero during pre-race.
        # Use the server's state-entry timestamp and its actual configured time limit.
        if timed and limit and elapsed is not None and (not remaining or remaining > limit):
            remaining=max(0,limit-elapsed)
        seconds=ceil(remaining) if remaining is not None else int(elapsed) if phase=='racing' and elapsed is not None else None
        if phase=='results' and mode=='race' and self.result_rows:
            finish=max((row.get('finish_time') or 0 for row in self.result_rows),default=0)
            seconds=int(finish) if finish else None
        timer=f'{seconds//60:02d}:{seconds%60:02d}' if seconds is not None else '—'
        if gate and not gate['released']:
            timer=f"{gate['count']}/{minimum}"
        progress=round(100*min(1,remaining/limit)) if remaining is not None and limit else 0
        laps=data.get('lap_limit') or active.get('RaceLaps') or saved.get('race_laps') or self.race_laps.get()
        track_id=active.get('Track') or saved.get('track')
        vehicle_id=active.get('VehicleClass') or saved.get('vehicle_class')
        track=next((label for label,code in self.track_options.items() if code==track_id),self.track.get())
        vehicle=next((label for label,code in self.vehicle_options.items() if code==vehicle_id),self.vehicle.get())
        overview=[track,vehicle,self.tr(SESSION_MODES.get(mode,'练习赛'))]
        if mode=='race':
            overview.append(self.tr('{laps} 圈',laps=laps))
        if (online:=live.get('connection_count')) is not None:
            overview.append(self.tr('{count} 人在线',count=online))
        if (registered:=data.get('registered')) is not None:
            overview.append(self.tr('{count} 名参赛车手',count=registered))
        elif self.result_rows and not live:
            overview.append(self.tr('{count} 名参赛车手',count=len(self.result_rows)))
        fastest=min((row for row in drivers if row.get('best_lap') is not None),
                    key=lambda row:row['best_lap'],default=None)
        best=f"{lap_time_text(fastest['best_lap'])} · {fastest['name'] or '—'}" if fastest else '—'
        footnote='已清除当前场次显示' if cleared else '点击车手查看逐圈' if drivers else '暂无车手计时'
        view=(self.tr.language,mode,phase,timer,timed,progress,laps,tuple(overview),best,bool(self.result_rows),
              footnote,gated,can_start,bool(gate.get('released')))
        if view==self.session_rendered: return
        self.session_rendered=view
        self.session_phase.configure(text=self.tr(PHASE_LABELS.get(phase,'未开始')))
        if gated:
            heading='正在发车' if gate.get('released') else '就位车手'
        else:
            heading='已比赛时间' if phase in ('racing','results') and mode=='race' else '发车倒计时' if mode=='race' else '剩余时间'
        self.session_time_title.configure(text=self.tr(heading))
        self.session_time.configure(text=timer)
        self.session_overview.configure(text=self.tr('赛场概况')+'  '+' · '.join(value for value in overview if value))
        self.session_best.configure(text=self.tr('全场最快圈')+'  '+best)
        self.timing_empty.configure(text=self.tr(footnote))
        self.results_button.configure(state='normal' if self.result_rows else 'disabled')
        self.clear_data_button.configure(state='normal' if drivers or self.result_rows else 'disabled')
        if timed and mode=='race':
            self.session_progress.pack(side='left',padx=10)
            self.session_progress.configure(value=progress)
        else:
            self.session_progress.pack_forget()
        if gated:
            self.start_race_button.pack(side='left',padx=(10,0))
            self.start_race_button.configure(state='normal' if can_start else 'disabled')
        else:
            self.start_race_button.pack_forget()
        if mode=='race':
            self.race_detail.pack(fill='x',pady=(0,8),before=self.session_summary)
            self.session_lap_limit.configure(text=self.tr('{laps} 圈',laps=laps))
            for step,label in self.step_labels.items():
                label.configure(bg=BLUE if step==phase else CARD,fg=CARD if step==phase else MUTED)
        else:
            self.race_detail.pack_forget()

    def add_choice(self, parent, row, title, variable, choices):
        self.label(parent,title,color=MUTED).grid(row=row,column=0,sticky='w',padx=(0,10),pady=4)
        widget=ttk.Combobox(parent,textvariable=variable,values=choices,
                            state='readonly',width=20,font=FORM_FONT)
        widget.grid(row=row,column=1,sticky='ew',pady=4)
        self.inputs.append(widget)
        return widget

    def label(self,parent,text,size=10,color=INK,bg=CARD,bold=False,**kw):
        widget=tk.Label(parent,bg=bg,fg=color,font=('Microsoft YaHei UI',size+3,'bold' if bold else 'normal'),**kw)
        return self.tr.caption(widget,text) if text else widget

    def refresh_collision_text(self,*_):
        self.collision_text.set(self.tr('开启' if self.collisions.get() else '关闭'))

    def set_status(self,text,color):
        self.status_text=text
        self.status.configure(text=self.tr(text),fg=color)

    def refresh_clock(self):
        self.clock.configure(text=self.tr('运行  {time}',time=self.clock_value))

    def change_language(self,_event=None):
        track=self.track_options[self.track.get()]
        vehicle=self.vehicle_options[self.vehicle.get()]
        self.tr.change(LANGUAGES[self.language.get()])
        self.root.title(self.tr(TITLE))
        self.tabs.tab(self.session_page,text=self.tr('赛场信息'))
        self.tabs.tab(self.monitor_surface,text=self.tr('联机调试'))
        self.track_options={self.tr(label):code for label,code in MAPS.items()}
        self.vehicle_options={self.tr(label):code for label,code in VEHICLES.items()}
        for combo,options,selected in zip(self.catalog_widgets,(self.track_options,self.vehicle_options),(track,vehicle)):
            combo.configure(values=list(options))
            combo.set(next(label for label,code in options.items() if code==selected))
        self.status.configure(text=self.tr(self.status_text))
        self.refresh_clock()
        self.refresh_collision_text()
        self.refresh_mode_fields()
        self.monitor.refresh_language()

    def fit_window(self):
        width=min(round(1510*self.ui_scale),self.root.winfo_screenwidth()-70)
        height=min(round(985*self.ui_scale),self.root.winfo_screenheight()-100)
        self.root.minsize(min(round(1250*self.ui_scale),width),min(round(840*self.ui_scale),height))
        self.root.geometry(f'{width}x{height}+24+24')

    def show_monitor(self):
        self.tabs.select(self.monitor_surface)
        self.monitor_surface.focus_set()

    def build_monitor(self):
        if self.monitor is not None: return
        from server_monitor_panel import ServerMonitorPanel
        self.monitor=ServerMonitorPanel(self.monitor_surface,on_events=self.append,translate=self.tr,
                                        record_root=PACKAGE/'runs/launcher-monitor')
        self.monitor_direction=self.monitor.direction
        self.follow_monitor()

    def follow_monitor(self):
        if self.monitor is None: return
        waiting=''
        try:
            profile=self.profile if self.process and self.process.poll() is None else current_profile('server')
        except (OSError,ValueError,KeyError,TypeError) as e:
            profile=None
            waiting=self.tr('无法读取独服场次：{error}',error=self.tr(str(e)))
        if self.ready and profile!=self.monitor.profile and (not self.process or self.process.poll() is not None):
            self.ready=False; self.active_settings=None; self.set_running(False)
            self.set_status('●  未启动',MUTED)
        self.monitor.set_profile(profile,waiting)

    def sync_server_state(self):
        if self.monitor is None:
            return
        sample=self.monitor.latest_live
        profile=self.monitor.profile
        wrapper_running=self.process is not None and self.process.poll() is None
        if profile is None or (wrapper_running and profile!=self.profile):
            return
        if (self.ready or self.stopping) and profile==self.profile:
            if wrapper_running:
                return  # The process exit message owns the state of a run started here.
            checked=sample.get('checked_utc')
            if (sample.get('profile')==str(profile) and sample.get('status')=='waiting' and checked and
                self.ready_since and checked>self.ready_since):
                self.ready=False; self.stopping=False; self.active_settings=None; self.set_running(False)
                self.set_status('●  已停止',MUTED)
                if self.closing and (not self.process or self.process.poll() is not None):
                    self.finish_close()
                    return True
            return
        if self.stopping:
            return
        settings=ready_settings(profile,sample)
        if settings is None:
            return
        self.profile=profile
        if self.active_settings is None:
            settings={**settings,'GameExe':self.exe.get(),'Language':self.tr.language}
            seconds=sample.get('session',{}).get('time_limit')
            if (settings['SessionMode']=='practice' and isinstance(seconds,(int,float)) and
                    not isinstance(seconds,bool) and 180<=seconds<=900 and float(seconds).is_integer()):
                settings['PracticeSeconds']=int(seconds)
            self.active_settings=settings
            self.apply_form(settings)
        self.ready=True
        self.ready_since=sample['utc']
        if self.started_at is None:
            born=datetime(1601,1,1,tzinfo=timezone.utc)+timedelta(microseconds=sample['process']['creation_time_filetime']//10)
            self.started_at=time.monotonic()-max(0,(datetime.now(timezone.utc)-born).total_seconds())
        self.endpoint.configure(text=f"{settings['ListenAddress']}:{settings['ListenPort']}")
        self.set_status('●  可加入',GREEN); self.set_running(True)
        self.append(self.tr('服务器已就绪，监听地址为 {address}。',address=self.endpoint.cget('text')))

    def finish_close(self):
        if self.monitor is not None:
            self.root.withdraw(); self.monitor.shutdown(self.root.destroy)
        else: self.root.destroy()

    def append(self,text):
        record=(datetime.now().strftime('%H:%M:%S'),log_level(text),text)
        self.log_records.append(record)
        self.pending_logs.append(record)
        if self.log_flush_id is None:
            self.log_flush_id=self.root.after_idle(self.flush_logs)

    def flush_logs(self):
        self.log_flush_id=None
        self.write_logs(self.pending_logs)
        self.pending_logs.clear()

    def cancel_log_flush(self,_event=None):
        if self.log_flush_id is not None:
            self.root.after_cancel(self.log_flush_id)
            self.log_flush_id=None

    def write_logs(self, records, *, replace=False):
        selected=self.log_filter.get()
        segments=[]
        for stamp,level,text in records:
            if selected in ('全部',level):
                segments.extend((f'{stamp}  {text}\n',(level,)))
        if not segments and not replace:
            return
        self.log.configure(state='normal')
        if replace:
            self.log.delete('1.0','end')
        if segments:
            self.log.insert('end',*segments)
            lines=int(self.log.index('end-1c').split('.')[0])-1
            if lines>1000:
                self.log.delete('1.0',f'{lines-999}.0')
        if self.autoscroll.get():
            self.log.see('end')
        self.log.configure(state='disabled')

    def render_logs(self):
        self.cancel_log_flush()
        self.pending_logs.clear()
        self.write_logs(self.log_records,replace=True)

    def apply_form(self,data):
        self.track.set(next(k for k,v in self.track_options.items() if v==data['Track']))
        self.vehicle.set(next(k for k,v in self.vehicle_options.items() if v==data['VehicleClass']))
        self.minutes.set(str(data['PracticeSeconds']//60)); self.tick.set(str(data['TickRate']))
        self.collisions.set(data['Collisions']); self.exe.set(data['GameExe'])
        self.listen_address.set(data['ListenAddress'])
        self.listen_port.set(str(data['ListenPort']))
        self.endpoint.configure(text=f"{data['ListenAddress']}:{data['ListenPort']}")
        self.session_mode.set(data['SessionMode'])
        self.race_settings={key:data[key] for key in ('RaceWaitSeconds','RaceLaps','RaceMinDrivers')}
        self.race_wait.set(str(self.race_settings['RaceWaitSeconds']))
        self.race_laps.set(str(self.race_settings['RaceLaps']))
        self.race_min_drivers.set(str(self.race_settings['RaceMinDrivers']))
        self.refresh_mode_fields()

    def form(self):
        port=self.listen_port.get().strip()
        if not port.isascii() or not port.isdecimal() or len(port)>5:
            raise ValueError(PORT_ERROR)
        mode=self.session_mode.get()
        race_settings=self.race_settings
        if mode=='race':
            race_settings={}
            for key,field,error in (
                ('RaceWaitSeconds',self.race_wait,RACE_WAIT_ERROR),
                ('RaceLaps',self.race_laps,RACE_LAPS_ERROR),
                ('RaceMinDrivers',self.race_min_drivers,RACE_MIN_DRIVERS_ERROR),
            ):
                value=field.get().strip()
                if not value.isascii() or not value.isdecimal() or len(value)>3:
                    raise ValueError(error)
                race_settings[key]=int(value)
        return dict(Mode='Dedicated',GameExe=self.exe.get().strip(),Track=self.track_options[self.track.get()],
                    VehicleClass=self.vehicle_options[self.vehicle.get()],PracticeSeconds=int(self.minutes.get())*60,
                    TickRate=int(self.tick.get()),Collisions=self.collisions.get(),Language=self.tr.language,
                    ListenAddress=self.listen_address.get().strip(),ListenPort=int(port),
                    SessionMode=mode,**race_settings)

    def save_form(self):
        try: self.apply_form(save_settings(self.form())); self.append(self.tr('设置已保存。'))
        except (OSError,ValueError,KeyError) as e: messagebox.showerror(self.tr('设置未保存'),self.tr(str(e)),parent=self.root)

    def open_remote_launch_options(self):
        title=self.tr('复制远程启动项')
        window=tk.Toplevel(self.root)
        window.title(title)
        window.transient(self.root)
        window.resizable(False,False)
        window.bind('<Escape>',lambda _:window.destroy())
        window.grab_set()
        body=tk.Frame(window,bg=CARD,padx=14,pady=14)
        body.pack(fill='both',expand=True)
        body.columnconfigure(0,weight=1)
        active=self.active_settings or {}
        host=active.get('ListenAddress',self.listen_address.get().strip())
        port=str(active.get('ListenPort',self.listen_port.get().strip()))
        address=tk.StringVar(master=window,value='' if host in ('0.0.0.0','127.0.0.1') else host)
        profile=tk.StringVar(master=window)
        status=tk.StringVar(master=window)

        def copy(make_text, success):
            try:
                clipboard=make_text()
                self.root.clipboard_clear()
                self.root.clipboard_append(clipboard)
            except (OSError, ValueError, tk.TclError) as exc:
                status.set(self.tr(str(exc)))
            else:
                status.set(self.tr(success))

        def setup():
            if not port.isascii() or not port.isdecimal() or len(port)>5:
                raise ValueError(PORT_ERROR)
            return remote_setup_command(address.get().strip(),int(port))

        tk.Label(body,text=self.tr('已有远程 Guest 路径或启动项'),bg=CARD,fg=MUTED,font=FORM_FONT).grid(
            row=0,column=0,columnspan=2,sticky='w')
        ttk.Entry(body,textvariable=profile,width=45).grid(row=1,column=0,sticky='ew',padx=(0,8),pady=(3,10))
        ttk.Button(body,text=self.tr('复制 Steam 启动项'),style='Small.TButton',command=lambda:copy(
            lambda:remote_steam_options(profile.get()),'已复制，可粘贴到 Steam 启动选项。')).grid(row=1,column=1,pady=(3,10),sticky='ew')
        tk.Label(body,text=self.tr('首次连接或更换地址时，在远程电脑运行配置命令。'),bg=CARD,fg=MUTED,font=FORM_FONT).grid(
            row=2,column=0,columnspan=2,sticky='w')
        endpoint=tk.Frame(body,bg=CARD)
        endpoint.grid(row=3,column=0,sticky='w',pady=(3,6))
        tk.Label(endpoint,text='IP',bg=CARD,fg=MUTED,font=FORM_FONT).pack(side='left')
        host_entry=ttk.Entry(endpoint,textvariable=address,width=16)
        host_entry.pack(side='left',padx=(6,10))
        tk.Label(endpoint,text=f'PORT  {port}',bg=CARD,fg=MUTED,font=FORM_FONT).pack(side='left')
        ttk.Button(body,text=self.tr('复制 PowerShell 命令'),style='Small.TButton',command=lambda:copy(
            setup,'已复制。请在远程电脑的 PowerShell 中运行。')).grid(row=3,column=1,sticky='ew')
        self.label(body,'',9,BLUE,textvariable=status,wraplength=round(490*self.ui_scale),justify='left').grid(
            row=4,column=0,columnspan=2,sticky='w')
        host_entry.focus_set()

    def browse(self):
        file=filedialog.askopenfilename(parent=self.root,title=self.tr('选择 KartKraft Shipping 程序'),filetypes=[('KartKraft','project_k-Win64-Shipping.exe')])
        if file: self.exe.set(file)

    def toggle_game_path(self):
        open_path=not self.path_fields[0].grid_info()
        for widget in self.path_fields:
            if open_path: widget.grid()
            else: widget.grid_remove()

    def set_running(self,running):
        self.start.configure(state='disabled' if running else 'normal')
        self.stop.configure(state='normal' if running and not self.stopping else 'disabled')
        for widget in (*self.inputs,*self.path_inputs):
            widget.configure(state=('disabled' if running else ('readonly' if isinstance(widget,ttk.Combobox) else 'normal')))
        self.client.configure(state='normal' if self.ready and not self.stopping and not self.helper_busy else 'disabled')


    def start_server(self):
        if self.ready or (self.process and self.process.poll() is None): return
        try:
            settings=save_settings(self.form())
            self.apply_form(settings)
            name='server-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]
            profile=PACKAGE/'runs'/name
            self.process=launch('Start-Server.ps1','-RunName',name,
                                '-ListenAddress',settings['ListenAddress'],'-Port',settings['ListenPort'],
                                '-SessionMode',settings['SessionMode'])
            self.profile=profile
        except (ValueError,KeyError,OSError) as e:
            messagebox.showerror(self.tr('无法启动'),self.tr(str(e)),parent=self.root); return
        self.active_settings=settings
        self.ready=False; self.stopping=False; self.started_at=time.monotonic(); self.set_running(True)
        self.refresh_session_panel()
        self.set_status('●  启动中',BLUE)
        self.append(self.tr('正在启动 {track} 场次…',track=self.track.get()))
        self.follow_monitor()
        threading.Thread(target=self.read_process,args=(self.process,'server'),daemon=True).start()

    def read_process(self,process,role):
        file=None
        try:
            folder=PACKAGE/'runs/launcher'; folder.mkdir(parents=True,exist_ok=True)
            file=(folder/(role+'-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.log')).open('w',encoding='utf-8')
            for line in process.stdout:
                file.write(line); file.flush(); self.messages.put(('line',role,line.rstrip(),process))
            process.wait()
        except Exception as e: self.messages.put(('line',role,str(e),process))
        finally:
            if file: file.close()
            if process.stdout: process.stdout.close()
            self.messages.put(('exit',role,process.wait(),process))

    def helper(self,script,title):
        if self.helper_busy: return
        try: process=launch(script)
        except OSError as e: messagebox.showerror(self.tr(title),str(e),parent=self.root); return
        self.helper_busy=True; self.check.configure(state='disabled'); self.client.configure(state='disabled')
        self.append(self.tr(title)+'…'); threading.Thread(target=self.read_process,args=(process,'helper'),daemon=True).start()

    def start_client(self):
        if self.ready and not self.stopping: self.helper('Start-Client.ps1','启动本机客机')

    def start_race(self):
        if not self.ready or self.stopping or not self.profile:
            return
        try:
            request_race_start(self.profile)
        except (ValueError,OSError) as error:
            self.append(self.tr(str(error)))
        self.refresh_session_panel()

    def stop_server(self):
        if not self.ready and (not self.process or self.process.poll() is not None): return
        try: request_stop(self.profile)
        except (ValueError,OSError) as e: messagebox.showerror(self.tr('停止失败'),self.tr(str(e)),parent=self.root); return
        self.stopping=True; self.ready=False; self.set_status('●  正在停止',MUTED); self.set_running(True)
        self.append(self.tr('已请求停止本窗口启动的服务端。'))

    def open_logs(self):
        path=self.profile if self.profile and self.profile.is_dir() else PACKAGE/'runs'
        path.mkdir(parents=True,exist_ok=True); os.startfile(path)

    def close(self):
        if self.ready or (self.process and self.process.poll() is None):
            if not messagebox.askyesno(self.tr('结束本次服务'),self.tr('停止本窗口的服务器并退出？客机窗口请正常关闭。'),parent=self.root): return
            self.closing=True; self.stop_server()
        else: self.finish_close()

    def poll(self):
        for _ in range(200):
            try: kind,role,value,*source=self.messages.get_nowait()
            except queue.Empty: break
            if role=='server' and source and source[0] is not self.process:
                continue
            if kind=='exit':
                if role=='server':
                    self.active_settings=None
                    self.ready=False; self.stopping=False; self.set_running(False); self.client.configure(state='disabled')
                    self.set_status('●  已停止' if value==0 else '●  启动／运行失败',MUTED if value==0 else '#c34242')
                    self.append(self.tr('本次服务已结束。' if value==0 else '服务退出，请查看上方错误或打开日志目录。'))
                    if self.closing: self.finish_close(); return
                else:
                    self.helper_busy=False; self.check.configure(state='normal')
                    self.client.configure(state='normal' if self.ready and not self.stopping else 'disabled')
                    self.append(self.tr('操作完成。' if value==0 else '操作失败，请查看日志。'))
            elif value:
                if role=='server' and value.startswith('SERVER READY') and not self.stopping:
                    self.ready=True; self.set_status('●  可加入',GREEN); self.set_running(True)
                    self.ready_since=datetime.now(timezone.utc).isoformat()
                    self.append(self.tr('服务器已就绪，监听地址为 {address}。',address=self.endpoint.cget('text')))
                elif value.startswith('{'):
                    try: message=describe_event(json.loads(value),self.tr)
                    except ValueError: message=value
                    if message: self.append(message)
                elif role=='server' or 'UserDir=' not in value:
                    self.append(value)
        if self.started_at and (self.ready or (self.process and self.process.poll() is None)):
            seconds=int(time.monotonic()-self.started_at)
            clock=f'{seconds//60:02d}:{seconds%60:02d}'
            if clock!=self.clock_value:
                self.clock_value=clock
                self.refresh_clock()
        if self.monitor is not None and time.monotonic()-self.last_monitor_follow>=1:
            self.last_monitor_follow=time.monotonic(); self.follow_monitor()
        if self.sync_server_state(): return
        self.refresh_session_panel()
        self.root.after(150,self.poll)


def main():
    try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (OSError,AttributeError): pass
    (PACKAGE/'runs').mkdir(exist_ok=True)
    lock=(PACKAGE/'runs/launcher.lock').open('a+b'); lock.seek(0,2)
    if lock.tell()==0: lock.write(b'0'); lock.flush()
    lock.seek(0)
    try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        ctypes.windll.user32.MessageBoxW(None,'本包的启动器已打开，请切换到已有窗口。','KartKraft',0x40); lock.close(); return
    try:
        root=tk.Tk()
        root.withdraw()
        Launcher(root)
        root.deiconify()
        root.mainloop()
    finally:
        lock.seek(0); msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1); lock.close()


if __name__=='__main__': main()
