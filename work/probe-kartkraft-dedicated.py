"""Spawn one isolated, bounded dedicated-bootstrap experiment; never attach to an existing game.

With --apply, changes two runtime mode flags before GameInstance::Init.
Other explicit switches enable native audio-cache warmup and task-reference repair.
Always terminates its own spawned process when the observation interval ends.
"""
import argparse
import hashlib
from ipaddress import IPv4Address
import json
import re
import runpy
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'runtime/vendor'))
import frida
import pefile
from server_content import TRACKS, VEHICLE_CLASSES
from server_launcher_model import format_ue_command_line

EXE = Path('project_k-Win64-Shipping.exe')
SHA256 = 'd31b63c429d5e9d879e552860a601dfab953a2ce6fb941effd6562ac2b618839'
ROOT = Path(__file__).resolve().parent.parent/'runs'
DEFAULT_PORT = 18886


def owns_udp_endpoint(pid, address, port):
    """Confirm that the requested address is bound by this server PID."""
    output = subprocess.check_output(['netstat.exe', '-a', '-n', '-o', '-p', 'UDP'],
                                     creationflags=subprocess.CREATE_NO_WINDOW,
                                     timeout=5)
    endpoint = f'{address}:{port}'.encode('ascii')
    owner = str(pid).encode('ascii')
    return any(row[:2] == [b'UDP', endpoint] and row[-1] == owner
               for row in (line.split() for line in output.splitlines()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name', required=True)
    parser.add_argument('--game-exe', type=Path, default=EXE)
    parser.add_argument('--output-root', type=Path, default=ROOT)
    parser.add_argument('--track', choices=tuple(TRACKS), default='AMSP')
    parser.add_argument('--vehicle-class', choices=tuple(VEHICLE_CLASSES), default='KA100')
    parser.add_argument('--collisions', choices=('on', 'off'), default='on')
    parser.add_argument('--tick-rate', type=int, choices=(30,45,60), default=30)
    parser.add_argument('--listen-address', type=IPv4Address, default='127.0.0.1')
    parser.add_argument('--port', type=int, default=DEFAULT_PORT)
    parser.add_argument('--check-bind', action='store_true', help='Check the local UDP address without launching the game')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--publish-current-server', action='store_true', help='Set the package current-server pointer when the dedicated server is ready')
    parser.add_argument('--seconds', type=int, default=30)
    parser.add_argument('--steam-app-id', action='store_true', help='Select the installed app for normal Steam initialization; does not alter authentication')
    parser.add_argument('--warm-audio-cache', action='store_true', help='Initialize the native Wwise platform cache before server travel, outside garbage collection')
    parser.add_argument('--client-config', type=Path, help='Run an unmodified client mode against loopback using an already generated identity config')
    parser.add_argument('--render-client', action='store_true', help='Keep client GPU rendering enabled, using the native offscreen window mode')
    parser.add_argument('--repair-register-task', action='store_true', help='Experimental: restore the missing native class reference in Task_RegisterRaceMembers, in this new server process only')
    parser.add_argument('--practice-seconds', type=int, help='Override the first native session-time task for an isolated practice test')
    parser.add_argument('--session-mode', choices=('practice', 'race'), default='practice')
    parser.add_argument('--pre-race-seconds', type=int, default=90)
    parser.add_argument('--race-laps', type=int, default=3)
    parser.add_argument('--race-min-drivers', type=int, default=0, help='1–24 staged drivers for automatic start; 0 uses the countdown')
    parser.add_argument('--trace-grid', action='store_true', help='Read-only tracing of grid-index arguments before the previous crash location')
    parser.add_argument('--repair-late-grid', action='store_true', help='Assign an unused grid position through native setters when a late player enters OutGrid')
    parser.add_argument('--enable-remote-prediction', action='store_true', help='Replicate native remote vehicle prediction settings to clients')
    args = parser.parse_args()
    if args.publish_current_server and not (args.apply and args.name.startswith('server-')):
        parser.error('--publish-current-server requires dedicated mode and a server run name')
    race = args.session_mode == 'race'
    if race and (not args.apply or not args.repair_register_task or args.practice_seconds is not None):
        parser.error('Race requires dedicated mode and registration repair, with no practice time override')
    if race and not (30 <= args.pre_race_seconds <= 300 and 1 <= args.race_laps <= 99):
        parser.error('Race requires a 30–300 second wait and 1–99 laps')
    minimum_drivers = args.race_min_drivers
    if not 0 <= minimum_drivers <= 24 or (minimum_drivers and not race):
        parser.error('The starting grid threshold is 0–24 and requires race mode')
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    if not args.listen_address.is_unspecified and not 0 < args.listen_address.packed[0] < 224:
        parser.error('--listen-address must be a unicast IPv4 address or 0.0.0.0')
    if not args.apply and str(args.listen_address) != '127.0.0.1':
        parser.error('LAN listening requires dedicated mode (--apply)')
    if args.apply:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind((str(args.listen_address), args.port))
            except OSError as error:
                parser.exit(1, f'Cannot bind UDP {args.listen_address}:{args.port}. '
                              f'Use an IPv4 assigned to this computer and check for another server. {error}\n')
    if args.check_bind:
        if not args.apply:
            parser.error('--check-bind requires dedicated mode (--apply)')
        print(f'UDP bind check passed: {args.listen_address}:{args.port}', flush=True)
        return
    exe = args.game_exe.resolve()
    output_root = args.output_root.resolve()
    if args.track != 'AMSP' and not args.apply:
        raise ValueError('Track override is restricted to the dedicated server')
    if not args.name.replace('-', '').isalnum() or not 8 <= args.seconds <= 1200:
        raise ValueError('Use a simple experiment name and an 8-1200 second duration')
    game_ini = '[/Script/project_k.BDGameInstance]\n'
    if args.render_client and not args.client_config:
        raise ValueError('Rendering comparison requires a client config')
    if args.repair_register_task and not args.apply:
        raise ValueError('Task reference experiment requires dedicated mode')
    if args.practice_seconds is not None and not 180 <= args.practice_seconds <= 1800:
        raise ValueError('Practice override must be 180-1800 seconds')
    if (args.practice_seconds or args.trace_grid) and not (args.apply and args.repair_register_task):
        raise ValueError('Extended diagnostics require the isolated dedicated registration experiment')
    if args.repair_late_grid and not args.trace_grid:
        raise ValueError('Late-grid experiment requires grid tracing and dedicated registration repair')
    if args.enable_remote_prediction and not args.repair_register_task:
        raise ValueError('Remote prediction requires dedicated game-state initialization')
    if args.client_config:
        if args.apply:
            raise ValueError('Client probe cannot apply dedicated mode')
        game_ini = args.client_config.read_text(encoding='utf-8-sig')
        if len(game_ini) > 16000 or '?listen' in game_ini.lower() or not re.search(
                rf'^MainMenuLevelName=127\.0\.0\.1:{args.port}\?PlayerID=', game_ini, re.M):
            raise ValueError('Client config must use its own identity and the loopback experiment endpoint')
    root = (output_root / args.name).resolve()
    if root.parent != output_root or root.exists():
        raise ValueError('Each experiment must use a fresh direct child of the experiment root')
    if hashlib.sha256(exe.read_bytes()).hexdigest() != SHA256:
        raise ValueError('Unsupported game executable')
    pe = pefile.PE(str(exe), fast_load=True)
    signatures = [(0x3872e41, list(bytes.fromhex('488b06488bce488b5c2440'))),
                  (0x39cd863, list(bytes.fromhex('3805bb190d030f95c0')))]
    if args.warm_audio_cache:
        if not args.apply and not args.client_config:
            raise ValueError('Audio cache warmup requires a dedicated or client experiment')
        signatures += [(0x1997e40, list(bytes.fromhex('40534883ec30'))),
                       (0x15b4730, list(bytes.fromhex('48895c24084889742410')))]
    if minimum_drivers:
        signatures += [(0x19b60b0, list(bytes.fromhex('48895c2408488974241044884c242057'))),
                       (0x1a485c0, list(bytes.fromhex('48895c2408574883ec20488db9c00500')))]
    for rva, sig in signatures:
        if pe.get_data(rva, len(sig)) != bytes(sig):
            raise ValueError('Static signature mismatch')
    if args.repair_register_task:
        signatures += [(0x384f610, list(pe.get_data(0x384f610, 16)))]
    if args.practice_seconds or race:
        signatures += [(0x1a42b30, list(pe.get_data(0x1a42b30, 16)))]
    if race:
        signatures += [(rva, list(pe.get_data(rva, 16))) for rva in (0x1a3e870, 0x1a42fe0, 0x1ab5470, 0x1ab5490, 0x1ab5250)]
    if args.trace_grid:
        signatures += [(rva, list(pe.get_data(rva, 16))) for rva in (0x18ecf80, 0x1b2c580)]
    if args.repair_late_grid:
        signatures += [(rva, list(pe.get_data(rva, 16))) for rva in (0x1aa2ee0, 0x1b2b230, 0x1a6cf70, 0x1ab5070, 0x1ab5100)]
    if args.enable_remote_prediction:
        signatures += [(rva, list(pe.get_data(rva, 7))) for rva in (0x1ab53c0, 0x1ab53d0, 0x1ab53e0)]
    if args.apply:
        signatures += [(rva, list(pe.get_data(rva, 16))) for rva in (0x1968bb0, 0x1dfbee0, 0x1a3e600, 0x1a3b480, 0x19b5a20)]
    pe.close()
    config = root / 'Saved/Config/WindowsNoEditor'
    config.mkdir(parents=True)
    if race:
        (root/'Saved/GameEventOverride.json').write_text(
            json.dumps(dict(EventAlias='OnlineRace', Grid=[], EventParameters={})), encoding='utf-8')
    (config/'Game.ini').write_text(game_ini, encoding='utf-8')
    (config/'Engine.ini').write_text('[Core.Log]\nLogBDGameInstance=Verbose\nLogBDGameInstanceStates=Verbose\nLogTaskSystem=Verbose\nLogNet=Verbose\n[/Script/OnlineSubsystemUtils.IpNetDriver]\nNetServerMaxTickRate='+str(args.tick_rate)+'\n', encoding='utf-8')
    argv = [str(exe), 'project_k', '-server', '-nullrhi', '-nosound', '-unattended', '-nosplash',
            'hmd=None', '-EnableGRPC=false', f'-UserDir={root}', f'-ABSLOG={root / "server.log"}',
            f'-MULTIHOME={args.listen_address}', f'-Port={args.port}']
    if args.client_config:
        argv.remove('-server')
    if args.render_client:
        argv.remove('-nullrhi')
        argv += ['-RenderOffScreen', '-windowed', '-ResX=640', '-ResY=360']
    needs_ue_cmdline = any(
        arg.startswith('-') and '=' in arg and any(char.isspace() for char in arg.split('=', 1)[1])
        for arg in argv[1:]
    )
    ue_command_line = format_ue_command_line(argv) if needs_ue_cmdline else None
    (root/'arguments.json').write_text(json.dumps(argv, indent=2), encoding='utf-8')
    stream = (root/'events.jsonl').open('w', encoding='utf-8')
    lock = threading.Lock()
    armed = threading.Event()
    exited = threading.Event()
    initialized = threading.Event()
    milestones = set()
    needed = set()
    if args.apply:
        needed.add('bootstrap_applied')
    if args.warm_audio_cache:
        needed.add('audio_platform_cache_warmed')
    if args.repair_register_task:
        needed.update({'registration_task_reference_restored',
                       'native_map_selected', 'vehicle_class_applied', 'collision_policy_armed'})
    if args.practice_seconds:
        needed.add('practice_time_task_overridden')
    if race:
        needed.update({'race_session_index_configured',
                       'race_start_gate_armed' if minimum_drivers else 'pre_race_countdown_confirmed'})
    if args.enable_remote_prediction:
        needed.add('remote_prediction_configured')
    failed = threading.Event()
    start_status = None
    def event(payload):
        nonlocal start_status
        row = dict(utc=datetime.now(timezone.utc).isoformat(), **payload)
        name = payload.get('event', '')
        line = json.dumps(row, ensure_ascii=False)
        with lock:
            if not stream.closed:
                stream.write(line + '\n'); stream.flush()
            if name in ('race_start_gate_armed', 'race_start_waiting', 'race_start_released'):
                start_status = dict(count=payload['count'], released=name == 'race_start_released')
            print(line, flush=True)
            milestones.add(name)
            if name.endswith('_refused') or name in ('refused', 'script_error'):
                failed.set()
            if needed and needed <= milestones:
                initialized.set()
    def message(msg, data):
        if msg.get('type') == 'send':
            event(msg['payload'])
            if msg['payload'].get('event') == 'armed': armed.set()
        else:
            event(dict(event='script_error', message=msg))
    device = frida.get_local_device()
    pid = None
    session = None
    guard_handle = None
    try:
        spawn_options = dict(cwd=str(exe.parent), stdio='pipe')
        if args.steam_app_id:
            spawn_options['env'] = {'SteamAppId':'406350', 'SteamGameId':'406350'}
        pid = device.spawn(argv, **spawn_options)
        reader = runpy.run_path(str(Path(__file__).with_name('read-kartkraft-server-state.py')))
        # Keeping a process handle open prevents its PID being recycled before cleanup.
        guard_handle = reader['kernel'].OpenProcess(0x1010, False, pid)
        if not guard_handle:
            raise OSError('Cannot retain ownership handle for spawned process')
        event(dict(event='spawned', pid=pid, apply=args.apply))
        (root/'process.json').write_text(json.dumps(dict(pid=pid, exe=str(exe), root=str(root))), encoding='utf-8')
        session = device.attach(pid)
        def detached(reason, crash):
            event(dict(event='process_detached', reason=reason, crash=str(crash) if crash else None))
            exited.set()
        session.on('detached', detached)
        script_config = dict(apply=args.apply, signatures=signatures, command_line=ue_command_line,
                             warm_audio_cache=args.warm_audio_cache,
                             repair_register_task=args.repair_register_task, practice_seconds=args.practice_seconds,
                             race_laps=args.race_laps if race else None, pre_race_seconds=args.pre_race_seconds,
                             race_min_drivers=minimum_drivers,
                             trace_grid=args.trace_grid, repair_late_grid=args.repair_late_grid,
                             enable_remote_prediction=args.enable_remote_prediction, track=args.track,
                             track_package=TRACKS[args.track]['package'], vehicle_class=args.vehicle_class,
                             vehicle_row=VEHICLE_CLASSES[args.vehicle_class]['row'], collisions=args.collisions)
        script = session.create_script('const CONFIG = '+json.dumps(script_config)+';\n'+Path(__file__).with_suffix('.js').read_text(encoding='utf-8'))
        script.on('message', message)
        script.load()
        if not armed.wait(5): raise RuntimeError('Instrumentation not armed; refusing resume')
        device.resume(pid)
        deadline = time.monotonic() + args.seconds
        ready_deadline = time.monotonic() + 90
        ready = False
        published_start_status = None
        stop_request = root/'STOP.request'
        start_request = root/'START-RACE.request'
        while not exited.wait(0.5):
            if failed.is_set() or stop_request.exists() or time.monotonic() >= deadline:
                break
            if minimum_drivers:
                with lock:
                    status = start_status
                if status != published_start_status:
                    temporary = root/'race-start.tmp'
                    temporary.write_text(json.dumps(status), encoding='utf-8')
                    try:
                        temporary.replace(root/'race-start.json')
                    except PermissionError:
                        pass  # The launcher may briefly hold the previous status open on Windows.
                    else:
                        published_start_status = status
                if ready and start_request.is_file():
                    try:
                        start_request.unlink()
                    except (FileNotFoundError, PermissionError):
                        pass
                    else:
                        if status and not status['released'] and not exited.is_set():
                            script.post(dict(type='start-race'))
            if args.apply and not ready:
                if initialized.is_set() and owns_udp_endpoint(pid, args.listen_address, args.port):
                    data = dict(pid=pid, track=args.track, vehicle_class=args.vehicle_class,
                                collisions=args.collisions, tick_rate=args.tick_rate,
                                listen_address=str(args.listen_address), port=args.port, session_mode=args.session_mode,
                                race_laps=args.race_laps if race else None, pre_race_seconds=args.pre_race_seconds if race else None,
                                race_min_drivers=minimum_drivers,
                                utc=datetime.now(timezone.utc).isoformat())
                    ready_tmp = root/'ready.tmp'
                    ready_tmp.write_text(json.dumps(data), encoding='utf-8')
                    try:
                        ready_tmp.replace(root/'ready.json')
                    except PermissionError:
                        if time.monotonic() >= ready_deadline:
                            raise
                        continue  # A launcher may briefly hold the previous ready file open on Windows.
                    if args.publish_current_server:
                        current_tmp = root/'current-server.tmp'
                        current_tmp.write_text(json.dumps(dict(profile=str(root))), encoding='utf-8')
                        try:
                            current_tmp.replace(output_root/'current-server.json')
                        except PermissionError:
                            if time.monotonic() >= ready_deadline:
                                raise
                            continue  # A launcher may briefly hold the previous pointer open on Windows.
                    ready = True
                    event(dict(event='udp_listener_confirmed', pid=pid, address=str(args.listen_address), port=args.port))
                    print(f'SERVER READY - {args.track} - {args.listen_address}:{args.port}', flush=True)
                elif time.monotonic() >= ready_deadline:
                    detail = (f'Process {pid} did not listen on UDP {args.listen_address}:{args.port}'
                              if initialized.is_set() else 'Server did not finish initializing within 90 seconds')
                    event(dict(event='initialization_refused', error=detail))
        if failed.is_set():
            raise RuntimeError('Runtime validation or initialization refused; server stopped')
        if args.apply and not stop_request.exists():
            if exited.is_set():
                raise RuntimeError('The dedicated game process detached unexpectedly. See process_detached in events.jsonl.')
            if not ready:
                raise RuntimeError('The dedicated server run ended before reaching readiness.')
        try:
            state = reader['capture'](pid)
            (root/'state.json').write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding='utf-8')
            event(dict(event='state_saved', objects=len(state['objects'])))
        except Exception as error:
            event(dict(event='state_unavailable', error=str(error)))
    finally:
        if pid is not None:
            try: device.kill(pid); event(dict(event='owned_process_stopped', pid=pid))
            except frida.ProcessNotFoundError: event(dict(event='owned_process_already_exited', pid=pid))
        if session is not None:
            try: session.detach()
            except frida.InvalidOperationError: pass
        if guard_handle:
            reader['kernel'].CloseHandle(guard_handle)
        with lock:
            stream.close()

if __name__ == '__main__':
    main()
