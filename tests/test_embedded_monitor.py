import json, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, Mock
import tkinter as tk
from tkinter import ttk
from kartkraft_net_monitor_ui import Monitor
from kartkraft_net_monitor import LogTail
from server_launcher import Launcher
from server_launcher_model import current_profile
from server_monitor_panel import ServerMonitorPanel


def sample(pid=1,waiting=12):
    return dict(utc='2026-11-16T08:00:00+00:00',status='connected',process={'pid':pid},
                role='独立服务器',connection_count=1,max_queue=waiting,world='GENK_Parent',
                runtime={'tick':30,'collision':False},log={'tick':60,'collision':True},
                channels=[dict(key='5:1',connection='client-1',channel=7,actor='RacePlayerState',waiting=waiting)])


class EmbeddedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.folder=Path(self.temp.name)
        self.root=tk.Tk(); self.root.withdraw(); self.root.title('Launcher test')
        self.frame=tk.Frame(self.root); self.frame.pack()
        self.monitor=Monitor(self.frame,embedded=True,record_root=self.folder,enable_worker=False)

    def tearDown(self):
        self.monitor.shutdown(); self.root.destroy(); self.temp.cleanup()

    def test_embedding_does_not_replace_window(self):
        self.assertEqual(self.root.title(),'Launcher test')
        self.assertFalse(self.root.attributes('-topmost'))
        self.assertIsNone(self.monitor.thread)

    def test_https_failure_is_distinct_from_queue_overflow(self):
        tail=LogTail('unused')
        tail.line('LogHttp: Warning: request failed, libcurl error: 35 (SSL connect error)')
        self.assertEqual(tail.counts['overflows'],0)
        self.assertIn('TLS',tail.events[-1]['text'])

    def test_log_session_phase_and_valid_result_lap(self):
        tail=LogTail('unused')
        tail.line("[2026.11.17-05.06.56:817][ 6]GameModeStateLog: UGameModeState::EnterState for state 'GameStateData_AutoRollingStart'")
        tail.line('LogTemp: ARaceGameState::OnRep_SessionResults : {"playerResults":[{"bHasFastestLap":false,"fastestLapTime":41},{"bHasFastestLap":true,"fastestLapTime":47.283}]}')
        self.assertEqual(tail.state()['phase'],'rolling')
        self.assertEqual(tail.state()['result_best_lap'],47.283)

    def test_results_preserve_finishing_order_when_a_driver_disconnects(self):
        tail=LogTail('unused')
        marker='LogTemp: ARaceGameState::OnRep_SessionResults : '
        first=dict(playerUniqueId={'iD':8},playerDisplayName='Winner',position=0,resultType='Finished',lapsComplete=3)
        second=dict(playerUniqueId={'iD':3},playerDisplayName='Second',position=1,resultType='Finished',lapsComplete=3,
                    timeDeltaToFirst=.733,bHasFastestLap=False,fastestLapTime=-1)
        tail.line(marker+json.dumps({'playerResults':[first,second]}))
        tail.line(marker+json.dumps({'playerResults':[{**second,'position':0}]}))
        tail.line(marker+json.dumps({'playerResults':[{**second,'position':0},{**first,'position':1,'lapsComplete':0}]}))
        results=tail.state()['results']
        self.assertEqual([(row['id'],row['position']) for row in results],[(8,1),(3,2)])
        self.assertEqual(results[1]['gap'],.733)
        self.assertIsNone(results[1]['best_lap'])

    def test_provisional_practice_results_can_be_finalized(self):
        tail=LogTail('unused')
        marker='LogTemp: ARaceGameState::OnRep_SessionResults : '
        driver=dict(playerUniqueId={'iD':8},playerDisplayName='Driver',position=0,resultType='None',lapsComplete=5)
        tail.line(marker+json.dumps({'playerResults':[driver]}))
        tail.line(marker+json.dumps({'playerResults':[{**driver,'resultType':'Finished'}]}))
        self.assertEqual(tail.state()['results'][0]['status'],'Finished')

    def test_stale_results_do_not_overwrite_result_best_lap(self):
        tail=LogTail('unused')
        marker='LogTemp: ARaceGameState::OnRep_SessionResults : '
        winner=dict(playerUniqueId={'iD':8},playerDisplayName='Winner',position=0,resultType='Finished',
                    lapsComplete=3,bHasFastestLap=True,fastestLapTime=50.5)
        stale=dict(playerUniqueId={'iD':8},playerDisplayName='Winner',position=0,resultType='Finished',
                   lapsComplete=1,bHasFastestLap=True,fastestLapTime=12.0)
        tail.line(marker+json.dumps({'playerResults':[winner]}))
        tail.line(marker+json.dumps({'playerResults':[stale]}))
        self.assertEqual(tail.state()['result_best_lap'],50.5)

    def test_log_timestamps_use_local_timezone_and_same_second_events_are_preserved(self):
        log_file=self.folder/'server.log'
        log_file.write_text('[2026.11.17-05.06.56:100][1]LogNet: UNetConnection::Close: peer1\n',encoding='utf-8')
        tail=LogTail(log_file)
        first=tail.poll()
        expected_time=datetime(2026,11,17,5,6,56,100000,tzinfo=timezone.utc).astimezone().strftime('%H:%M:%S')
        self.assertEqual(first['events'][0]['time'],expected_time)
        with log_file.open('a',encoding='utf-8') as stream:
            stream.write('[2026.11.17-05.06.56:200][2]LogNet: UNetConnection::Close: peer2\n' + 'x'*160 + '\n')
        second=tail.poll()
        self.assertEqual(second['closes'],2)
        self.assertEqual(len(second['events']),2)
        seen=[]
        panel_frame=tk.Frame(self.root)
        panel=ServerMonitorPanel(panel_frame,on_events=seen.append,record_root=self.folder/'panel',enable_worker=False)
        try:
            panel.consume({**sample(),'log':second})
            panel.render()
            self.assertEqual(len(seen),2)
        finally:
            panel.shutdown()

    def test_runtime_values_override_old_lua_log(self):
        self.monitor.consume(sample()); self.monitor.render()
        text=self.monitor.info.cget('text')
        self.assertIn('30',text); self.assertIn('关闭',text); self.assertNotIn('60',text)
        self.assertIn('独立服务器',self.monitor.status.cget('text'))

    def test_no_peer_shows_unknown_queue(self):
        self.monitor.consume(dict(utc='2026-11-16T08:00:01+00:00',status='no_peer',connection_count=0,channels=[],max_queue=None))
        self.monitor.render()
        self.assertEqual(self.monitor.values['current'].cget('text'),'— / 255')
        self.assertEqual(self.monitor.values['connections'].cget('text'),'0 / 0')

    def test_switch_discards_old_samples_and_peaks(self):
        self.monitor.consume(sample(waiting=245)); self.monitor.out.put(sample(waiting=250))
        self.monitor.set_profile(self.folder/'server-new'); self.monitor.poll()
        self.assertIsNone(self.monitor.current['max_queue']); self.assertIsNone(self.monitor.peak)
        self.assertTrue(self.monitor.out.empty())
        self.assertEqual(self.monitor.record_root.name,'target-server-new')

    def test_switch_waits_for_old_worker(self):
        class Old:
            running=True
            def is_alive(self): return self.running
        old=Old(); self.monitor.thread=old
        self.monitor.set_profile(self.folder/'server-next'); self.monitor.poll()
        self.assertTrue(self.monitor.stop.is_set()); self.assertTrue(self.monitor.switch_pending)
        old.running=False; self.monitor.poll(); self.assertFalse(self.monitor.switch_pending)

    def test_history_is_not_replaced_by_live_updates(self):
        history=self.folder/'history.jsonl'; history.write_text(json.dumps(sample(waiting=200))+'\n')
        self.monitor.open_history(history)
        self.monitor.out.put(sample(waiting=5)); self.monitor.poll()
        self.assertEqual(self.monitor.current['max_queue'],200)
        self.assertIn('历史回放',self.monitor.status.cget('text'))
        self.monitor.live(); self.assertEqual(self.monitor.current['max_queue'],5)
        with patch('kartkraft_net_monitor_ui.messagebox.showinfo'):
            self.monitor.export()
        export=json.loads(next(self.folder.glob('snapshot-*.json')).read_text(encoding='utf-8'))
        self.assertEqual(export['source'],'live'); self.assertEqual(export['sampled_peak'],5)

    def test_selected_profile_must_belong_to_package(self):
        root=self.folder/'package'; (root/'runs').mkdir(parents=True)
        self.assertIsNone(current_profile('client',root))
        config=root/'runs/current-client.json'
        config.write_text(json.dumps({'profile':str(root/'runs/Guest-local')}))
        self.assertEqual(current_profile('client',root),root/'runs/Guest-local')
        config.write_text(json.dumps({'profile':str(root/'another-profile')}))
        with self.assertRaises(ValueError): current_profile('client',root)


class LauncherIntegrationTests(unittest.TestCase):
    def test_inline_status_tracks_only_server_profiles(self):
        with patch('kartkraft_net_monitor_ui.Monitor._start_worker'), \
             patch('server_launcher.current_profile',return_value=None) as current:
            root=tk.Tk(); root.withdraw(); app=Launcher(root)
            try:
                style=ttk.Style(root)
                self.assertEqual(style.layout(app.tabs.cget('style')),style.layout('TNotebook'))
                app.show_monitor()
                self.assertIsNotNone(app.monitor)
                self.assertEqual(app.tabs.select(),str(app.monitor_surface))
                current.assert_called_once_with('server')
                app.profile=Path(__file__).resolve().parents[1]/'runs/server-tab-test'
                app.process=Mock(poll=lambda:None)
                app.follow_monitor()
                self.assertEqual(app.monitor.profile,app.profile)
                self.assertIn('独服 → 客机',app.monitor_direction.cget('text'))
                app.language.set('English')
                app.change_language()
                self.assertEqual(app.tabs.tab(app.session_page,'text'),'Session')
                self.assertEqual(app.monitor_direction.cget('text'),'Server → Client')
                self.assertEqual(app.monitor.profile,app.profile)
                app.monitor.consume(sample(waiting=245)); app.monitor.render()
                self.assertEqual(app.monitor.values['current'].cget('text'),'245')
                self.assertEqual(app.monitor.values['connections'].cget('text'),'1')
                self.assertEqual(app.monitor.values['channels'].cget('text'),'1')
                app.monitor.consume(dict(utc='2026-11-16T08:00:02+00:00',status='no_peer',connection_count=0,channels=[],max_queue=None))
                app.monitor.render()
                self.assertEqual(app.monitor.values['current'].cget('text'),'—')
                self.assertEqual(app.monitor.values['connections'].cget('text'),'0')
            finally:
                app.monitor.shutdown(); root.destroy()


if __name__=='__main__': unittest.main(verbosity=2)
