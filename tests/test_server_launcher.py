import json, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, Mock
import server_launcher_model as model


class SettingsTests(unittest.TestCase):
    def test_old_config_keeps_baseline(self):
        value=model.validate({'Track':'GENK','PracticeSeconds':900})
        self.assertEqual(value['VehicleClass'],'KA100'); self.assertTrue(value['Collisions'])
        self.assertEqual(value['ListenAddress'],'0.0.0.0')
        self.assertEqual(value['SessionMode'],'practice')
        self.assertEqual(value['RaceMinDrivers'],0)

    def test_invalid_types_and_choices_rejected(self):
        for field,value in [('Track','unknown'),('VehicleClass','fake'),('Collisions','false'),('TickRate',True),('TickRate',120),('PracticeSeconds',60),('GameExe','bad\npath'),('ListenAddress','0.1.2.3'),('ListenAddress','224.1.2.3'),('ListenAddress','192.168.1.10:18886')]:
            with self.subTest(field=field), self.assertRaises(ValueError): model.validate({field:value})

    def test_roundtrip_settings_in_portable_directory(self):
        with tempfile.TemporaryDirectory(prefix='kk launcher ') as tmp:
            root=Path(tmp); original={**model.DEFAULTS,'Track':'AMSP','VehicleClass':'KA100','Collisions':False,'TickRate':45,'ListenAddress':'0.0.0.0'}
            model.save_settings(original,root); self.assertEqual(model.load_settings(root),original)
            self.assertEqual(len(list(root.iterdir())),1)

    def test_explicit_other_vehicles_remain_selectable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for vehicle in ('Any','X30'):
                (root/'settings.json').write_text(json.dumps({**model.DEFAULTS,'VehicleClass':vehicle,'Track':'AMSP','TickRate':45}))
                settings=model.load_settings(root)
                self.assertEqual(settings['VehicleClass'],vehicle)
                self.assertEqual(settings['Track'],'AMSP'); self.assertEqual(settings['TickRate'],45)

    def test_command_keeps_path_as_one_argument(self):
        root=Path('E:/space folder/独服')
        cmd=model.command('Start-Server.ps1','-RunName','server-test',package=root)
        self.assertIn(str(root/'scripts/Start-Server.ps1'),cmd); self.assertEqual(cmd[-2:],['-RunName','server-test'])

    def test_remote_options_preserve_remote_profile_path(self):
        profile=r'C:\Users\Kart Player\AppData\Local\KartKraft-Client\Guest-local'
        options=f'-UserDir="{profile}" -EnableGRPC=false'
        self.assertEqual(model.remote_steam_options(profile),options)
        self.assertEqual(model.remote_steam_options(options),options)
        for value in ('', 'Guest-local', profile+'" -server'):
            with self.subTest(value=value),self.assertRaises(ValueError): model.remote_steam_options(value)

    def test_remote_setup_uses_reachable_address_and_port(self):
        command=model.remote_setup_command('192.168.1.10',18887)
        self.assertIn("-Address '192.168.1.10' -Port 18887",command)
        self.assertIn('Set-Clipboard -Value $launch',command)
        self.assertIn('EnableGRPC=false',command)
        for address,port in (('0.0.0.0',18887),('127.0.0.2',18887),('192.168.1.10',65536)):
            with self.subTest(address=address,port=port),self.assertRaises(ValueError): model.remote_setup_command(address,port)

    def test_stop_is_limited_to_own_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); valid=root/'runs/server-test'
            model.request_stop(valid,root); self.assertTrue((valid/'STOP.request').is_file())
            for invalid in [root/'outside/server-test',root/'runs/Guest-test']:
                with self.assertRaises(ValueError): model.request_stop(invalid,root)

    def test_race_start_request_requires_an_own_waiting_grid_with_drivers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); profile=root/'runs/server-test'; profile.mkdir(parents=True)
            status=profile/'race-start.json'; request=profile/'START-RACE.request'
            for state in ({'count':0,'released':False},{'count':1,'released':True}):
                status.write_text(json.dumps(state),encoding='utf-8')
                with self.assertRaises(ValueError): model.request_race_start(profile,root)
            status.write_text(json.dumps({'count':1,'released':False}),encoding='utf-8')
            with self.assertRaises(ValueError): model.request_race_start(profile,root/'other')
            model.request_race_start(profile,root)
            model.request_race_start(profile,root)
            self.assertTrue(request.is_file())


class UiTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from server_launcher import Launcher
        self.worker_patch=patch('kartkraft_net_monitor_ui.Monitor._start_worker'); self.worker_patch.start()
        self.root=tk.Tk(); self.root.withdraw(); self.app=Launcher(self.root)
        self.root.update_idletasks()

    def tearDown(self):
        self.app.monitor.shutdown(); self.root.destroy(); self.worker_patch.stop()

    def test_settings_fields_match_choices(self):
        settings={**model.DEFAULTS,'Track':'AMSP','VehicleClass':'X30','Collisions':False,'TickRate':45,'PracticeSeconds':300,'ListenAddress':'192.168.1.10','ListenPort':18887}
        self.app.apply_form(settings)
        self.assertEqual(self.app.form(),settings)
        self.assertEqual(self.app.endpoint.cget('text'),'192.168.1.10:18887')

    def test_first_start_without_previous_profile_binds_monitor_and_reads_output(self):
        import tkinter as tk
        from server_launcher import Launcher
        with patch('server_launcher.current_profile',return_value=None),patch('server_launcher.load_settings',return_value=model.DEFAULTS):
            root=tk.Tk(); root.withdraw(); app=Launcher(root)
        try:
            process=Mock(poll=lambda:None)
            with patch('server_launcher.save_settings',side_effect=model.validate),patch('server_launcher.launch',return_value=process),patch('server_launcher.threading.Thread') as reader:
                app.start_server()
            self.assertIs(app.process,process)
            self.assertEqual(app.monitor.profile,app.profile)
            self.assertFalse(app.ready)
            reader.return_value.start.assert_called_once()
        finally:
            app.monitor.shutdown(); root.destroy()

    def test_race_switch_shows_settings_and_live_timing(self):
        settings={**model.DEFAULTS,'SessionMode':'race','RaceWaitSeconds':105,'RaceLaps':5}
        self.app.apply_form(settings)
        self.assertEqual(self.app.form(),settings)
        self.assertTrue(all(widget.grid_info() for widget in self.app.mode_fields['race']))
        self.assertFalse(any(widget.grid_info() for widget in self.app.mode_fields['practice']))
        self.app.active_settings=settings
        self.app.ready=True
        self.app.profile=Path(model.PACKAGE/'runs/server-timing-test')
        self.app.monitor.latest_live=dict(profile=str(self.app.profile),log={'phase':'pre_race'},
                                          connection_count=2,session={'remaining':46.2,'time_limit':105,'best_lap':47.283,'registered':1,
                                                   'drivers':[dict(id=1,name='Test driver',laps=4,last_lap=68.015,
                                                                   position=1,last_lap_valid=False,best_lap=47.283)]})
        self.app.refresh_session_panel()
        self.assertEqual(self.app.session_time.cget('text'),'00:47')
        self.assertEqual(self.app.session_lap_limit.cget('text'),'5 圈')
        table=self.app.timing_table
        self.assertEqual(table.item('1','values'),('1','Test driver','4','1:08.015','无效','0:47.283'))
        self.assertIn('2 人在线 · 1 名参赛车手',self.app.session_overview.cget('text'))
        self.assertIn('0:47.283 · Test driver',self.app.session_best.cget('text'))
        live=self.app.monitor.latest_live
        live['session']['remaining']=0
        live['log']['phase_utc']=(datetime.now(timezone.utc)-timedelta(seconds=60.5)).isoformat()
        self.app.refresh_session_panel()
        self.assertEqual(self.app.session_time.cget('text'),'00:45')

    def test_threshold_race_shows_ready_drivers_and_allows_early_start(self):
        settings={**model.DEFAULTS,'SessionMode':'race','RaceMinDrivers':3}
        self.app.apply_form(settings)
        self.assertEqual(self.app.form(),settings)
        self.app.active_settings=settings
        self.app.ready=True
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); profile=root/'runs/server-test'; profile.mkdir(parents=True)
            self.app.profile=profile
            self.app.monitor.latest_live=dict(profile=str(profile),log={'phase':'pre_race'},
                                              session={'remaining':30,'time_limit':30})
            status=profile/'race-start.json'
            status.write_text(json.dumps({'count':0,'released':False}),encoding='utf-8')
            self.app.refresh_session_panel()
            self.assertEqual(self.app.session_time.cget('text'),'0/3')
            self.assertTrue(self.app.start_race_button.instate(['disabled']))
            status.write_text(json.dumps({'count':1,'released':False}),encoding='utf-8')
            self.app.refresh_session_panel()
            self.assertEqual(self.app.session_time.cget('text'),'1/3')
            with patch('server_launcher.request_race_start',side_effect=lambda path:model.request_race_start(path,root)):
                self.app.start_race_button.invoke()
            self.assertTrue((profile/'START-RACE.request').is_file())
            self.assertTrue(self.app.start_race_button.instate(['disabled']))

    def test_practice_timing_updates_and_clears_between_profiles(self):
        self.app.active_settings=model.DEFAULTS
        self.app.ready=True
        self.app.profile=Path(model.PACKAGE/'runs/server-practice-timing-test')
        driver=dict(id=7,name='Test driver',laps=0,last_lap=None,best_lap=None)
        sample=dict(profile=str(self.app.profile),log={'phase':'practice'},session={'drivers':[driver]})
        self.app.monitor.latest_live=sample
        self.app.refresh_session_panel()
        table=self.app.timing_table
        self.assertNotIn('position',table.cget('displaycolumns'))
        self.assertEqual(table.item('7','values'),('—','Test driver','0','—','—','—'))
        driver.update(laps=1,last_lap=65.928,last_lap_valid=True,best_lap=65.928)
        self.app.refresh_session_panel()
        self.assertEqual(table.item('7','values'),('—','Test driver','1','1:05.928','有效','1:05.928'))
        self.app.language.set('English'); self.app.change_language()
        self.assertEqual(table.heading('best','text'),'Best valid lap')
        self.assertEqual(table.item('7','values')[4],'Valid')
        self.app.profile=self.app.profile.with_name('server-next')
        self.app.refresh_session_panel()
        self.assertEqual(table.get_children(),())

    def test_stopped_race_displays_official_results_from_its_own_profile(self):
        from tkinter import ttk
        profile=Path(model.PACKAGE/'runs/server-completed')
        self.app.monitor.profile=profile
        result=dict(id=9,name='Winner',position=1,laps=3,status='Finished',finish_time=228.34,best_lap=69.245)
        self.app.monitor.latest_live=dict(profile=str(profile),status='waiting',log={'results':[result]},
            result_settings={'track':'PFI','vehicle_class':'KA100','session_mode':'race','race_laps':3})
        self.app.refresh_session_panel()
        self.assertEqual(self.app.session_phase.cget('text'),'赛后结果')
        self.assertIn('1:09.245 · Winner',self.app.session_best.cget('text'))
        self.assertNotIn('disabled',self.app.results_button.state())
        self.app.show_results()
        table=next(child for child in self.app.result_window.winfo_children()[0].winfo_children()
                   if isinstance(child,ttk.Treeview))
        self.assertEqual(table.item(table.get_children()[0],'values'),('1','Winner','—','完赛','3','3:48.340','—','1:09.245'))
        self.app.monitor.profile=profile.with_name('server-next')
        self.app.refresh_session_panel()
        self.assertEqual(self.app.timing_table.get_children(),())
        self.assertIn('disabled',self.app.results_button.state())

    def test_driver_popup_updates_and_clear_hides_only_selected_session(self):
        profile=Path(model.PACKAGE/'runs/server-popup')
        self.app.monitor.profile=profile
        self.app.profile=profile
        self.app.active_settings=model.DEFAULTS
        self.app.ready=True
        driver=dict(id=7,name='Test driver',laps=0,lap_details=[])
        self.app.monitor.latest_live=dict(profile=str(profile),session={'drivers':[driver]})
        self.app.refresh_session_panel()
        self.app.show_driver_laps('7')
        self.assertEqual(self.app.lap_empty.cget('text'),'暂无完整圈速')
        driver.update(laps=1,lap_details=[dict(number=1,seconds=69.25,valid=True,sectors=[24.,24.,21.25])])
        self.app.refresh_session_panel()
        table=self.app.lap_table
        self.assertEqual(table.item(table.get_children()[0],'values'),('1','1:09.250','有效','24.000','24.000','21.250'))
        self.app.clear_data_button.invoke()
        self.assertIsNone(self.app.lap_window)
        self.assertEqual(self.app.timing_table.get_children(),())
        self.assertEqual(self.app.timing_empty.cget('text'),'已清除当前场次显示')
        self.assertEqual(driver['laps'],1)
        self.app.refresh_session_panel()
        self.assertEqual(self.app.timing_table.get_children(),())
        self.app.profile=profile.with_name('server-next')
        self.app.monitor.latest_live['profile']=str(self.app.profile)
        self.app.refresh_session_panel()
        self.assertEqual(self.app.timing_table.get_children(),('7',))

    def test_log_filter_retains_hidden_entries(self):
        self.app.append('INFO connected'); self.app.append('LogHttp: Warning: request delayed'); self.app.append('ERROR SSL failed')
        self.app.log_filter.set('错误'); self.app.render_logs()
        text=self.app.log.get('1.0','end'); self.assertIn('SSL failed',text); self.assertNotIn('connected',text)
        self.app.append('INFO newer message')
        self.app.log_filter.set('全部'); self.app.render_logs()
        self.assertIn('newer message',self.app.log.get('1.0','end'))

    def test_ready_enables_client_and_stopped_disables_it(self):
        self.app.messages.put(('line','server','SERVER READY - GENK'))
        self.app.poll(); self.assertTrue(self.app.ready)
        self.assertNotIn('disabled',self.app.client.state())
        self.app.messages.put(('exit','server',0)); self.app.poll()
        self.assertFalse(self.app.ready); self.assertIn('disabled',self.app.client.state())

    def test_late_ready_does_not_cancel_stop(self):
        self.app.stopping=True; self.app.messages.put(('line','server','SERVER READY - GENK')); self.app.poll()
        self.assertFalse(self.app.ready)

    def test_failure_keeps_client_disabled(self):
        self.app.messages.put(('exit','server',1)); self.app.poll()
        self.assertIn('失败',self.app.status.cget('text')); self.assertIn('disabled',self.app.client.state())

    def test_ready_file_recovers_lost_stdout_and_existing_server(self):
        profile=Path(model.PACKAGE/'runs/server-recovery-test')
        now=datetime.now(timezone.utc)
        self.app.monitor.profile=profile
        self.app.monitor.latest_live=dict(role='独立服务器',status='connected',profile=str(profile),utc=now.isoformat(),
            process=dict(pid=23,creation_time_filetime=int((now-timedelta(seconds=10)-datetime(1601,1,1,tzinfo=timezone.utc)).total_seconds()*10000000)))
        ready=dict(pid=23,utc=(now-timedelta(seconds=5)).isoformat(),track='GENK',vehicle_class='KA100',
            collisions='on',tick_rate=30,listen_address='0.0.0.0',port=19000)
        with patch('pathlib.Path.read_text',return_value=json.dumps(ready)):
            self.app.sync_server_state()
        self.assertTrue(self.app.ready)
        self.assertEqual(self.app.profile,profile)
        self.assertEqual(self.app.endpoint.cget('text'),'0.0.0.0:19000')
        self.assertNotIn('disabled',self.app.client.state())
        self.assertIn('disabled',self.app.start.state())
        self.app.monitor.latest_live=dict(profile=str(profile),status='waiting',checked_utc=(now+timedelta(seconds=1)).isoformat())
        self.app.sync_server_state()
        self.assertFalse(self.app.ready)
        self.assertIn('已停止',self.app.status.cget('text'))

    def test_old_exit_message_cannot_stop_new_server(self):
        previous=Mock()
        self.app.process=Mock(poll=lambda:None)
        self.app.ready=True
        self.app.messages.put(('exit','server',0,previous))
        self.app.poll()
        self.assertTrue(self.app.ready)

    def test_old_waiting_sample_does_not_cancel_new_readiness(self):
        self.app.process=Mock(poll=lambda:None)
        self.app.profile=Path(model.PACKAGE/'runs/server-sample-test')
        self.app.monitor.profile=self.app.profile
        self.app.monitor.latest_live=dict(profile=str(self.app.profile),status='waiting',
            checked_utc=(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat())
        self.app.messages.put(('line','server','SERVER READY - GENK'))
        self.app.poll()
        self.assertTrue(self.app.ready)

    def test_waiting_sample_preserves_stop_control_while_wrapper_runs(self):
        self.app.process=Mock(poll=lambda:None)
        self.app.profile=Path(model.PACKAGE/'runs/server-sample-test')
        self.app.monitor.profile=self.app.profile
        self.app.messages.put(('line','server','SERVER READY - AMSP',self.app.process))
        self.app.poll()
        self.app.monitor.latest_live=dict(profile=str(self.app.profile),status='waiting',
            checked_utc=datetime.now(timezone.utc).isoformat())
        self.app.sync_server_state()
        self.assertTrue(self.app.ready)
        self.assertNotIn('disabled',self.app.stop.state())

    def test_recovered_server_can_be_stopped_without_original_wrapper(self):
        self.app.profile=Path(model.PACKAGE/'runs/server-recovered-test')
        self.app.monitor.profile=self.app.profile
        self.app.ready=True
        self.app.ready_since=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
        with patch('server_launcher.request_stop') as stop:
            self.app.stop_server()
            stop.assert_called_once_with(self.app.profile)
        self.app.monitor.latest_live=dict(profile=str(self.app.profile),status='waiting',checked_utc=datetime.now(timezone.utc).isoformat())
        self.app.sync_server_state()
        self.assertFalse(self.app.stopping)
        self.assertNotIn('disabled',self.app.start.state())

    def test_recovery_preserves_float_practice_duration(self):
        profile=Path(model.PACKAGE/'runs/server-float-practice')
        now=datetime.now(timezone.utc)
        self.app.monitor.profile=profile
        self.app.monitor.latest_live=dict(
            role='独立服务器',status='connected',profile=str(profile),utc=now.isoformat(),
            session={'time_limit':300.0},
            process=dict(pid=24,creation_time_filetime=int((now-timedelta(seconds=10)-datetime(1601,1,1,tzinfo=timezone.utc)).total_seconds()*10000000)),
        )
        ready=dict(pid=24,utc=(now-timedelta(seconds=5)).isoformat(),track='AMSP',vehicle_class='KA100',
                   collisions='on',tick_rate=30,listen_address='0.0.0.0',port=18886,session_mode='practice')
        with patch('pathlib.Path.read_text',return_value=json.dumps(ready)):
            self.app.sync_server_state()
        self.assertEqual(self.app.active_settings['PracticeSeconds'],300)
        self.assertEqual(self.app.minutes.get(),'5')

    def test_start_server_failure_preserves_previous_profile(self):
        previous=Path(model.PACKAGE/'runs/server-previous')
        self.app.profile=previous
        with patch('server_launcher.save_settings',side_effect=model.validate), \
             patch('server_launcher.launch',side_effect=OSError('spawn failed')), \
             patch('server_launcher.messagebox.showerror'):
            self.app.start_server()
        self.assertEqual(self.app.profile,previous)


if __name__=='__main__': unittest.main(verbosity=2)
