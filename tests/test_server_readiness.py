import json
from pathlib import Path
import runpy
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from kartkraft_net_monitor import discover_game,process_by_id
from server_launcher_model import format_ue_command_line, ready_settings


class ReadinessTests(unittest.TestCase):
    def test_stale_or_unrelated_ready_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            profile=Path(temp)
            now=datetime.now(timezone.utc)
            sample=dict(status='connected',role='独立服务器',profile=str(profile),utc=now.isoformat(),
                process=dict(pid=42,creation_time_filetime=int((now-timedelta(seconds=10)-datetime(1601,1,1,tzinfo=timezone.utc)).total_seconds()*10000000)))
            ready=dict(pid=42,utc=(now-timedelta(seconds=5)).isoformat(),track='AMSP',vehicle_class='KA100',
                collisions='on',tick_rate=30,listen_address='0.0.0.0',port=18886)
            file=profile/'ready.json'
            file.write_text(json.dumps(ready),encoding='utf-8')
            self.assertIsNotNone(ready_settings(profile,sample))
            for change in (dict(process=dict(pid=43,creation_time_filetime=sample['process']['creation_time_filetime'])),
                           dict(utc=(now-timedelta(seconds=20)).isoformat()),
                           dict(profile=str(profile/'other')),dict(role='客机'),dict(status='error')):
                with self.subTest(change=change):
                    self.assertIsNone(ready_settings(profile,{**sample,**change}))
            file.write_text(json.dumps({**ready,'utc':(now-timedelta(seconds=20)).isoformat()}),encoding='utf-8')
            self.assertIsNone(ready_settings(profile,sample))

    def test_recorded_process_works_without_powershell_discovery(self):
        with tempfile.TemporaryDirectory() as temp:
            profile=Path(temp)
            (profile/'process.json').write_text(json.dumps(dict(pid=42)),encoding='utf-8')
            process=dict(ProcessId=42,CreationDate=123,CommandLine=f'project_k-Win64-Shipping.exe -server -UserDir="{profile}"')
            with patch('kartkraft_net_monitor.process_by_id',return_value=[process]),patch('kartkraft_net_monitor.subprocess.run') as shell:
                self.assertEqual(discover_game(profile)['ProcessId'],42)
                shell.assert_not_called()
            with patch('kartkraft_net_monitor.process_by_id',return_value=[{**process,'CommandLine':'other.exe'}]):
                self.assertIsNone(discover_game(profile))

    def test_recorded_process_matches_frida_arguments_in_paths_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix='kartkraft test ') as temp:
            profile = Path(temp)
            log = profile/'server.log'
            (profile/'process.json').write_text(json.dumps(dict(pid=42)), encoding='utf-8')
            command = f'project_k-Win64-Shipping.exe -server "-UserDir={profile}" "-ABSLOG={log}"'
            process = dict(ProcessId=42, CreationDate=123, CommandLine=command)
            with patch('kartkraft_net_monitor.process_by_id', return_value=[process]):
                game = discover_game(profile)
            self.assertIsNotNone(game)
            self.assertEqual(game['log_path'], str(log))

    def test_recorded_pid_must_be_an_actual_integer(self):
        for invalid in (0,-1,True,'42'):
            with self.subTest(pid=invalid),self.assertRaises(ValueError):
                process_by_id(invalid)

    def test_ue_command_line_quotes_spaced_paths_after_equals(self):
        cmd = format_ue_command_line([
            r'C:\Program Files\Steam\project_k-Win64-Shipping.exe',
            'project_k',
            '-server',
            r'-UserDir=D:\My Games\KartKraft Server\runs\server-1',
            r'-ABSLOG=D:\My Games\KartKraft Server\runs\server-1\server.log',
            '-Port=18886',
        ])
        self.assertEqual(
            cmd,
            r'"C:\Program Files\Steam\project_k-Win64-Shipping.exe" project_k -server '
            r'-UserDir="D:\My Games\KartKraft Server\runs\server-1" '
            r'-ABSLOG="D:\My Games\KartKraft Server\runs\server-1\server.log" -Port=18886',
        )
        with self.assertRaises(ValueError):
            format_ue_command_line(['exe', '-UserDir=C:\\bad"path'])

    def test_diagnostic_reader_supports_all_catalog_maps(self):
        work = Path(__file__).resolve().parents[1] / 'work'
        catalog = json.loads((work / 'content_catalog.json').read_text(encoding='utf-8'))
        reader = runpy.run_path(str(work / 'read-kartkraft-player-entities.py'))
        is_supported = reader['is_supported_map']
        self.assertEqual(len(catalog['tracks']), 17)
        for track in catalog['tracks']:
            with self.subTest(track=track['id']):
                self.assertTrue(is_supported(track['package'] + '.PersistentLevel.RacePlayerState_0'))
        self.assertFalse(is_supported('/Game/KartKraft/Maps/Void.PersistentLevel.RacePlayerState_0'))


if __name__=='__main__':
    unittest.main()
