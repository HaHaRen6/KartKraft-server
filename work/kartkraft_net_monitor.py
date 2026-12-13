"""Read-only KartKraft network telemetry. No injection, RPCs or memory writes."""
from collections import deque
from datetime import datetime, timezone, timedelta
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
from math import isfinite
from pathlib import Path
import re
import runpy
import struct
import subprocess
import time

PACKAGE = Path(__file__).resolve().parent.parent
WORKSPACE = PACKAGE
LIMIT = 255  # Ordinary reliable bunch threshold verified at Shipping RVA 0x37b1c18.
LAP_RECORD = struct.Struct('<8xQiiff4xfB7xQii32x')
VALID_SECTOR = 1
EXPECTED_HASH = 'd31b63c429d5e9d879e552860a601dfab953a2ce6fb941effd6562ac2b618839'
USER_DIR = re.compile(r'(?:^|\s)(?:"-UserDir=([^"]+)"|-UserDir=(?:"([^"]+)"|([^"\s]+)))(?=\s|$)', re.I)
ABS_LOG = re.compile(r'(?:^|\s)(?:"-ABSLOG=([^"]+)"|-ABSLOG=(?:"([^"]+)"|([^"\s]+)))(?=\s|$)', re.I)
STAMP = re.compile(r'^\[(\d{4}\.\d\d\.\d\d-\d\d\.\d\d\.\d\d:\d{3})\]')
SESSION_STATE = re.compile(r"GameModeStateLog: UGameModeState::EnterState for state 'GameStateData_([A-Za-z0-9_]+)'")
SESSION_PHASES = {
    'OnlinePracticePreRace': 'preparing', 'OnlinePracticeRaceRacing': 'practice',
    'OnlineRacePreRace': 'pre_race', 'AutoRollingStart': 'rolling', 'OnlineRaceRacing': 'racing',
    'OnlinePracticePostRace': 'results', 'OnlinePracticeResults': 'results',
    'OnlineRacePostRace': 'results',
}
RESULT_MARKER = 'ARaceGameState::OnRep_SessionResults : '
FINAL_RESULT_TYPES = ('Finished','DidNotFinish','DidNotStart','Disqualified')


def result_index(value):
    return value + 1 if type(value) is int and 0 <= value < 256 else None


def result_seconds(value):
    return value if type(value) in (int,float) and 0 < value < 86400 else None


def split_times(start, stamps, finish):
    if not 0 < len(stamps) <= 64 or type(start) not in (int,float) or type(finish) not in (int,float) or not (
            isfinite(start) and isfinite(finish) and 0 <= start < finish):
        return []
    splits = []
    previous = start
    for stamp in (*stamps,finish):
        if type(stamp) not in (int,float) or not previous < stamp <= finish:
            return []
        splits.append(stamp-previous)
        previous = stamp
    return splits


def session_result_rows(payload):
    rows = {}
    for player in payload['playerResults']:
        identity = (player.get('playerUniqueId') or {}).get('iD')
        if type(identity) is not int or identity < 0:
            identity = player.get('playerId')
            if not isinstance(identity,str) or not identity:
                continue
        name = player.get('playerDisplayName')
        laps = player.get('lapsComplete')
        status = player.get('resultType')
        details = []
        for number,lap in enumerate(player.get('laps') or (),1):
            if lap.get('bLapFinished') is not True:
                continue
            validity = lap.get('sectorValidities') or []
            details.append(dict(number=number,seconds=result_seconds(lap.get('lapTime')),
                                valid=all(sector=='Valid' for sector in validity) if validity else None,
                                sectors=split_times(lap.get('timeStampStart'),lap.get('sectorTimeStamps') or [],
                                                    lap.get('timeStampFinish'))))
        latest = details[-1] if details else {}
        rows[identity] = dict(
            id=identity, name=' '.join(name.split()) if isinstance(name,str) else '',
            position=result_index(player.get('position')), grid=result_index(player.get('gridPosition')),
            laps=laps if type(laps) is int and 0 <= laps <= 1024 else None,
            status=status if isinstance(status,str) else None,
            finish_time=result_seconds(player.get('sessionFinishTime')), gap=result_seconds(player.get('timeDeltaToFirst')),
            last_lap=latest.get('seconds'), last_lap_valid=latest.get('valid'), lap_details=details,
            best_lap=result_seconds(player.get('fastestLapTime')) if player.get('bHasFastestLap') is True else None,
        )
    return rows


def result_completeness(rows):
    return (sum(row['laps'] or 0 for row in rows.values()),
            sum(row['status'] in FINAL_RESULT_TYPES for row in rows.values()))


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def queue_level(value):
    if value is None:
        return 'none'
    return 'danger' if value >= 240 else 'warning' if value >= 192 else 'ok'


class LogTail:
    def __init__(self, path):
        self.path = Path(path)
        self.offset = 0
        self.carry = b''
        self.prefix = b''
        self.reset()

    def reset(self):
        self.counts = dict(overflows=0, closes=0, joins=0, out_of_order=0)
        self.events = deque(maxlen=80)
        self.event_seq = 0
        self.map = None
        self.tick = None
        self.collision = None
        self.skip_results = None
        self.phase = None
        self.phase_utc = None
        self.result_best_lap = None
        self.results = {}

    def line(self, line):
        stamp = STAMP.search(line)
        timestamp = ''
        utc = None
        if stamp:
            utc = datetime.strptime(stamp.group(1), '%Y.%m.%d-%H.%M.%S:%f').replace(tzinfo=timezone.utc)
            timestamp = utc.astimezone().strftime('%H:%M:%S')
        phase = SESSION_STATE.search(line)
        if phase and (name := SESSION_PHASES.get(phase.group(1))):
            if self.phase=='results' and name in ('preparing','practice','pre_race','rolling','racing'):
                self.results = {}
                self.result_best_lap = None
            self.phase = name
            self.phase_utc = utc.isoformat() if utc else None
        _, marker, results = line.partition(RESULT_MARKER)
        if marker:
            try:
                payload = json.loads(results)
                rows = session_result_rows(payload)
                # A post-race reconnect can return the same ID with fewer laps and a new place.
                # A later result can still finalize an earlier provisional classification.
                accepted = not rows and not self.results
                if rows and (not self.results or (
                        self.results.keys() <= rows.keys() and
                        all((rows[key]['laps'] or 0) >= (row['laps'] or 0) for key,row in self.results.items()) and
                        result_completeness(rows) > result_completeness(self.results))):
                    self.results = rows
                    accepted = True
                if accepted:
                    for player in payload['playerResults']:
                        lap = player.get('fastestLapTime')
                        if player.get('bHasFastestLap') is True and result_seconds(lap) is not None:
                            self.result_best_lap = min(lap, self.result_best_lap or lap)
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        event = None
        if ('Closing connection.' in line and 'Reliable buffer overflow' in line) or (
                'BroadcastNetworkFailure' in line and 'FailureType = FailureReceived' in line and
                'ErrorString = Outgoing reliable buffer overflow' in line):
            self.counts['overflows'] += 1
            rpc = re.search(r"Can't send function '([^']+)'", line)
            event = '可靠队列溢出' + (' · ' + rpc.group(1) if rpc else '')
        elif 'LogNet: UNetConnection::Close:' in line:
            self.counts['closes'] += 1
            event = '连接关闭（不等同于游戏崩溃）'
        elif 'LogNet: Join succeeded:' in line:
            self.counts['joins'] += 1
            event = '玩家加入成功'
        elif 'libcurl error: 35' in line and 'SSL connect error' in line:
            event = '游戏 HTTPS 连接失败（TLS），不属于可靠队列溢出'
        if 'Received out of order snapshot.' in line:
            self.counts['out_of_order'] += 1
        match = re.search(r'Bringing World (\S+).*max tick rate ([\d.]+)', line)
        if match:
            self.map = match.group(1).split('.')[-1]
            self.tick = float(match.group(2))
            event = f'场景 {self.map} · Tick上限 {self.tick:g}'
        match = re.search(r'Server.EnableRemoteCollision doEnable:(true|false)', line)
        if match:
            self.collision = match.group(1) == 'true'
        match = re.search(r'Found server option EnableSkippingResults (true|false)', line)
        if match:
            self.skip_results = match.group(1) == 'true'
        if 'BlackScreen.OnExit()' in line:
            event = '已退出初始化黑屏'
        if event:
            self.event_seq += 1
            self.events.append(dict(seq=self.event_seq, time=timestamp, text=event))

    def poll(self):
        if not self.path.is_file():
            return self.state()
        with self.path.open('rb') as f:
            prefix = f.read(128)
            size = f.seek(0, 2)
            if size < self.offset or (self.prefix and not prefix.startswith(self.prefix)):
                self.offset, self.carry = 0, b''
                self.reset()
            self.prefix = prefix
            f.seek(self.offset)
            # Bounded chunks; a large existing log catches up without freezing the UI.
            chunk = f.read(1024 * 1024)
            self.offset = f.tell()
        parts = (self.carry + chunk).split(b'\n')
        self.carry = parts.pop()[-4*1024*1024:]
        for part in parts:
            self.line(part.decode('utf-8', errors='replace'))
        return self.state(caught_up=self.offset >= size)

    def state(self, caught_up=True):
        return dict(**self.counts, events=list(self.events), map=self.map, tick=self.tick,
                    collision=self.collision, skip_results=self.skip_results,
                    phase=self.phase, phase_utc=self.phase_utc, result_best_lap=self.result_best_lap,
                    results=list(self.results.values()), caught_up=caught_up, path=str(self.path))


def select_game(games, profile=None):
    candidates = []
    for entry in games:
        game = dict(entry)
        match = USER_DIR.search(game.get('CommandLine') or '')
        game['profile'] = str(Path(next(filter(None, match.groups())))) if match else None
        log_match = ABS_LOG.search(game.get('CommandLine') or '')
        game['log_path'] = (str(Path(next(filter(None, log_match.groups())))) if log_match else
                            str(Path(game['profile'])/'Saved/Logs/project_k.log') if game['profile'] else None)
        if profile is not None and (game['profile'] is None or
                str(Path(game['profile']).resolve()).casefold() != str(Path(profile).resolve()).casefold()):
            continue
        candidates.append(game)
    if len(candidates) > 1:
        raise ValueError('发现多个匹配游戏进程，暂停采集；可用 -GameProfile 指定配置目录')
    return candidates[0] if candidates else None


def discover_game(profile=None):
    if profile is not None:
        process_file = Path(profile)/'process.json'
        if process_file.is_file():
            try:
                pid = json.loads(process_file.read_text(encoding='utf-8-sig'))['pid']
                return select_game(process_by_id(pid), profile)
            except (OSError, ValueError, KeyError, TypeError):
                pass  # Fall back for older profiles or a temporarily unavailable process record.
    command = "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); Get-CimInstance Win32_Process -Filter \"Name='project_k-Win64-Shipping.exe'\" | Select-Object ProcessId,CreationDate,CommandLine | ConvertTo-Json -Compress"
    result = subprocess.run(['powershell.exe','-NoProfile','-Command',command], capture_output=True,
                            stdin=subprocess.DEVNULL,
                            encoding='utf-8', errors='replace', timeout=10,
                            creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    if not result.stdout.strip():
        return None
    games = json.loads(result.stdout)
    games = games if isinstance(games, list) else [games]
    return select_game(games, profile)


def process_by_id(pid):
    """Read the recorded process directly, retaining command-line and creation-time checks."""
    import ctypes as c
    from ctypes import wintypes as w
    if type(pid) is not int or not 0 < pid <= 0xffffffff:
        raise ValueError('Invalid recorded game PID')
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = (w.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        error = c.get_last_error()
        if error == 87:  # The recorded process has exited.
            return []
        raise c.WinError(error)
    try:
        class UnicodeString(c.Structure):
            _fields_ = [('length', w.USHORT), ('maximum', w.USHORT), ('buffer', c.c_void_p)]
        query = c.WinDLL('ntdll').NtQueryInformationProcess
        query.argtypes = (w.HANDLE, w.ULONG, c.c_void_p, w.ULONG, c.POINTER(w.ULONG))
        query.restype = c.c_long
        size = w.ULONG()
        query(handle, 60, None, 0, c.byref(size))
        if not c.sizeof(UnicodeString) <= size.value <= 0x100000:
            raise ValueError('Invalid process command-line buffer size')
        buffer = c.create_string_buffer(size.value)
        status = query(handle, 60, buffer, len(buffer), c.byref(size))
        if status < 0:
            raise OSError('Cannot read the game process command line')
        text = UnicodeString.from_buffer(buffer)
        start, end = c.addressof(buffer), c.addressof(buffer)+len(buffer)
        if text.length % 2 or not text.buffer or not start <= text.buffer <= end-text.length:
            raise ValueError('Invalid process command-line string')
        command = c.wstring_at(text.buffer, text.length//2)
        kernel.GetProcessTimes.argtypes = (w.HANDLE,)+(c.POINTER(w.FILETIME),)*4
        times = [w.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(c.byref(t) for t in times)):
            raise c.WinError(c.get_last_error())
        created = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        return [dict(ProcessId=pid, CreationDate=created, CommandLine=command)]
    finally:
        kernel.CloseHandle(handle)


class Probe:
    """Read verified UObject identities; rescan objects every 5s, sample queues at 4Hz."""
    def __init__(self, pid):
        support = runpy.run_path(str(PACKAGE / 'work/read-kartkraft-visibility.py'))
        self.raw = support['support']['reader']
        self.k = self.raw['k']
        self.handle = self.k.OpenProcess(0x1010, False, pid)
        if not self.handle:
            raise self.raw['c'].WinError(self.raw['c'].get_last_error())
        try:
            self.base = self.raw['module_base'](pid)
            self.identity = support['support']['process_identity'](self.handle, pid)
            self.Objects = support['Objects']
            self.Inspect = support['Inspect']
            self.verify_image()
            self.channels, self.worlds, self.last_scan = [], [], 0
        except Exception:
            self.close()
            raise

    def close(self):
        if self.handle:
            self.k.CloseHandle(self.handle)
            self.handle = None

    def verify_image(self):
        c = self.raw['c']
        snap = self.k.CreateToolhelp32Snapshot(8, self.identity['pid'])
        if snap in (None, c.c_void_p(-1).value):
            raise c.WinError(c.get_last_error())
        try:
            entry = self.raw['Module']()
            entry.size = c.sizeof(entry)
            found = self.k.Module32FirstW(snap, c.byref(entry))
            while found and entry.base != self.base:
                found = self.k.Module32NextW(snap, c.byref(entry))
            if not found:
                raise ValueError('无法验证游戏文件')
            with Path(entry.path).open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest() != EXPECTED_HASH:
                    raise ValueError('游戏版本未验证，已停止内存读取（仅支持 build 10203351）')
        finally:
            self.k.CloseHandle(snap)

    def refresh(self):
        self.o = self.Objects(self.handle,self.base)
        self.inspect = self.Inspect(self.o)
        if self.o.read(self.base+0x37b1c13,8) != bytes.fromhex('05 ff 00 00 00 39 42 4c'):
            raise ValueError('可靠队列字段校验失败')
        chunks, _, maximum, count, max_chunks, chunk_count = struct.unpack('<QQiiii',self.o.read(self.base+0x6b2c470,32))
        if not 0 < count <= min(maximum,1_000_000) or not 0 < chunk_count <= max_chunks <= 128:
            raise ValueError('对象表结构校验失败')
        self.chunks = struct.unpack(f'<{chunk_count}Q',self.o.read(chunks,chunk_count*8))
        self.channels, self.worlds = [], []
        for chunk_index, chunk in enumerate(self.chunks):
            size = min(65536,count-chunk_index*65536)
            if size <= 0:
                break
            for n,(address,_,_,serial,_) in enumerate(struct.iter_unpack('<QiiiI',self.o.read(chunk,size*24))):
                if not address:
                    continue
                try:
                    cls,key,number,_ = self.o.header(address)
                    kind = self.o.cls_name(cls)
                    if kind not in ('ActorChannel','ControlChannel','VoiceChannel','World'):
                        continue
                    if self.o.name(key,number).startswith('Default__'):
                        continue
                    ref = dict(address=address,index=chunk_index*65536+n,serial=serial,kind=kind)
                    (self.worlds if kind == 'World' else self.channels).append(ref)
                except (OSError,ValueError):
                    continue
        self.last_scan = time.monotonic()

    def alive(self, ref):
        i = ref['index']
        if i//65536 >= len(self.chunks):
            return False
        row = self.o.read(self.chunks[i//65536]+i%65536*24,24)
        addr,_,_,serial,_ = struct.unpack('<QiiiI',row)
        return addr == ref['address'] and serial == ref['serial']

    def property_address(self, obj, name, kind):
        props = self.inspect.properties(self.o.header(obj)[0])
        p = props.get(name)
        if not p or p['kind'] != kind:
            raise ValueError(f'当前构建未找到 {name} 的可验证字段')
        return obj+p['offset']

    def object_array(self, address, limit=4096):
        data,num,cap = struct.unpack('<Qii',self.o.read(address,16))
        if not 0 <= num <= cap <= limit:
            raise ValueError('连接数组边界异常')
        return struct.unpack(f'<{num}Q',self.o.read(data,num*8)) if num else ()

    def current_connections(self):
        self.runtime_settings = {}
        self.session = {}
        active = []
        for ref in self.worlds:
            if not self.alive(ref):
                continue
            world = ref['address']
            path = self.o.path(world)
            if not path.startswith('/Game/'):
                continue
            driver = self.inspect.q(self.property_address(world,'NetDriver','ObjectProperty'))
            if driver:
                active.append((world,driver,path))
        if not active:
            return {},None,'当前场景尚无网络驱动'
        if len(active) != 1:
            raise ValueError('正在切换网络世界，等待对象稳定')
        world,driver,path = active[0]
        server = self.inspect.q(self.property_address(driver,'ServerConnection','ObjectProperty'))
        clients = self.object_array(self.property_address(driver,'ClientConnections','ArrayProperty'))
        connections = {}
        for conn in [server,*clients]:
            if not conn:
                continue
            cls,key,num,_ = self.o.header(conn)
            if 'Connection' not in self.o.cls_name(cls):
                raise ValueError('网络驱动连接字段校验失败')
            props = self.inspect.properties(cls)
            members = None
            if props.get('Channels',{}).get('kind') == 'ArrayProperty':
                members = self.object_array(conn+props['Channels']['offset'],65536)
            connections[conn] = dict(name=self.o.name(key,num),members=members)
        tick_field = self.inspect.properties(self.o.header(driver)[0]).get('NetServerMaxTickRate')
        if tick_field and tick_field['kind'] in ('IntProperty','FloatProperty'):
            self.runtime_settings['tick'] = self.inspect.value(driver,'NetServerMaxTickRate',tick_field)
        state = self.inspect.q(self.property_address(world,'GameState','ObjectProperty'))
        if state:
            collision = self.inspect.properties(self.o.header(state)[0]).get('bRemoteCollisionEnabled')
            if collision and collision['kind'] == 'BoolProperty':
                self.runtime_settings['collision'] = self.inspect.value(state,'bRemoteCollisionEnabled',collision)
            if not server and self.o.cls_name(self.o.header(state)[0]) == 'RaceGameState':
                try:
                    self.session = self.race_session(state)
                except (OSError, ValueError, KeyError):
                    pass  # A transitioning player must not interrupt network sampling.
        role = '客机' if server else ('独立服务器' if self.o.read(self.base+0x6a9f224,1)[0] == 0 else '主机')
        return connections,path.rsplit('.',1)[-1],role

    def race_session(self, state):
        props = self.inspect.properties(self.o.header(state)[0])
        config = props.get('SessionConfig', {})
        if config.get('struct_name') != 'SessionConfig' or config['offset'] != 0x7c8:
            raise ValueError('Unexpected session configuration layout')
        config_fields = self.inspect.properties(config['struct_address'])
        remaining = self.property_address(state, 'GameModeSessionTimeRemaining', 'FloatProperty')
        seconds, = struct.unpack('<f', self.o.read(remaining, 4))
        session = {'remaining': max(0, seconds) if isfinite(seconds) and seconds >= 0 else None}
        for field, key in (('TimeLimit', 'time_limit'), ('LapLimit', 'lap_limit')):
            session[key] = self.inspect.value(state + config['offset'], field, config_fields[field])
        registered = None
        positions = {}
        try:
            registered = self.inspect.value(state,'RaceMembersRegistered',props['RaceMembersRegistered'])
            session['registered'] = len(set(registered))
            positions = self.race_positions(state,props['PlayersRacePositions'])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            session['drivers'] = self.session_drivers(state,props)
        except (OSError, ValueError, KeyError):
            session['drivers'] = []
        if positions and registered is not None:
            for driver in session['drivers']:
                if driver['id'] in registered:
                    driver['position'] = positions.get(driver['id'])
        session['best_lap'] = min((row['best_lap'] for row in session['drivers']
                                   if row['best_lap'] is not None),default=None)
        return session

    def race_positions(self, state, prop):
        if (prop['kind'],prop['struct_name'],prop['offset'],prop['size']) != (
                'StructProperty','PlayersPositionData',0xa88,112):
            raise ValueError('Unexpected race positions layout')
        fields = self.inspect.properties(prop['struct_address'])
        self.verify_lap_array(fields['PlayerUniqueIDs'],0,'PlayerUniqueID',4)
        positions = fields['PlayerPositions']
        if (positions['kind'],positions['offset'],positions['element_kind'],positions['element_size']) != (
                'ArrayProperty',16,'IntProperty',4):
            raise ValueError('Unexpected position entries')
        roster = self.paired_player_arrays(state+prop['offset'],4)
        return {player_id:result_index(position) for player_id,position in roster.items()}

    def session_drivers(self, state, props):
        timings = self.lap_roster(state, props['PlayersRaceLapsData'])
        players = self.object_array(self.property_address(state, 'PlayerArray', 'ArrayProperty'), 256)
        drivers = []
        seen = set()
        for player in players:
            try:
                if not player:
                    continue
                cls = self.o.header(player)[0]
                if self.o.cls_name(cls) != 'RacePlayerState':
                    continue
                identity = self.inspect.properties(cls)['PlayerUniqueID']
                if (identity['kind'],identity['struct_name'],identity['offset'],identity['size']) != (
                        'StructProperty','PlayerUniqueID',0x1038,4):
                    continue
                player_id, = struct.unpack('<i',self.o.read(player+identity['offset'],4))
                if player_id < 0 or player_id in seen:
                    continue
                name = self.o.string_value(self.property_address(player,'PlayerNamePrivate','StrProperty'))
            except (OSError, ValueError, KeyError):
                continue
            seen.add(player_id)
            row = dict(id=player_id,name=' '.join(name.split()),laps=None,last_lap=None,last_lap_valid=None,best_lap=None)
            if player_id in timings:
                try:
                    row.update(self.driver_timing(timings[player_id]))
                except (OSError, ValueError):
                    pass
            drivers.append(row)
        return drivers

    def lap_roster(self, state, prop):
        if (prop['kind'],prop['struct_name'],prop['offset'],prop['size']) != (
                'StructProperty','PlayersRaceLapsData',0x9c8,112):
            raise ValueError('Unexpected session lap table layout')
        fields = self.inspect.properties(prop['struct_address'])
        ids, entries = (fields[name] for name in ('PlayerUniqueIDs','PlayerLapsData'))
        self.verify_lap_array(ids,0,'PlayerUniqueID',4)
        self.verify_lap_array(entries,16,'RaceLapsData',24)
        entry_fields = self.inspect.properties(entries['element_struct'])
        laps, fastest = (entry_fields[name] for name in ('Laps','FastestLapIndex'))
        self.verify_lap_array(laps,0,'RaceLapData',LAP_RECORD.size)
        if (fastest['kind'],fastest['offset'],fastest['size']) != ('IntProperty',16,4):
            raise ValueError('Unexpected fastest lap index layout')
        lap_fields = self.inspect.properties(laps['element_struct'])
        for name,kind,offset in (('SectorTimeStamps','ArrayProperty',8),('TimeStampStart','FloatProperty',24),
                                 ('TimeStampFinish','FloatProperty',28),('LapTime','FloatProperty',36),
                                 ('bLapFinished','BoolProperty',40),('SectorValidities','ArrayProperty',48)):
            field = lap_fields[name]
            if (field['kind'],field['offset']) != (kind,offset):
                raise ValueError(f'Unexpected {name} lap layout')
        sectors = lap_fields['SectorValidities']
        stamps = lap_fields['SectorTimeStamps']
        if lap_fields['bLapFinished']['bool_layout'] != [1,0,1,255] or (
                sectors['element_kind'],sectors['element_size']) != ('EnumProperty',1) or (
                stamps['element_kind'],stamps['element_size']) != ('FloatProperty',4):
            raise ValueError('Unexpected lap sector layout')

        return self.paired_player_arrays(state+prop['offset'],24)

    def paired_player_arrays(self, address, entry_size):
        # Unreal pairs these arrays by slot, with the player's in-game ID as the key.
        header = self.o.read(address,32)
        ids_ptr, count, id_cap, entries_ptr, entry_count, entry_cap = struct.unpack('<QiiQii',header)
        if count != entry_count or not (0 <= count <= id_cap <= 256 and count <= entry_cap <= 256):
            raise ValueError('Invalid session lap table bounds')
        if not count:
            return {}
        if not ids_ptr or not entries_ptr:
            raise ValueError('Missing session lap table data')
        player_ids = struct.unpack(f'<{count}i',self.o.read(ids_ptr,count*4))
        entries = (struct.unpack(f'<{count}i',self.o.read(entries_ptr,count*4)) if entry_size==4 else
                   range(entries_ptr,entries_ptr+count*entry_size,entry_size))
        if header != self.o.read(address,32) or len(set(player_ids)) != count:
            raise ValueError('Session lap table changed during sampling')
        return dict(zip(player_ids,entries))

    @staticmethod
    def verify_lap_array(field, offset, element, size):
        if (field['kind'],field['offset'],field['element_kind'],field.get('element_name'),field['element_size']) != (
                'ArrayProperty',offset,'StructProperty',element,size):
            raise ValueError(f'Unexpected {element} array layout')

    def driver_timing(self, address):
        header = self.o.read(address,20)
        pointer, count, capacity, fastest = struct.unpack('<Qiii',header)
        if not 0 <= count <= capacity <= 1024 or (count and not pointer):
            raise ValueError('Invalid driver lap array bounds')
        details = []
        row = dict(laps=0,last_lap=None,last_lap_valid=None,best_lap=None,lap_details=details)
        if not count:
            return row
        records = self.o.read(pointer,count*LAP_RECORD.size)
        for index, lap in enumerate(LAP_RECORD.iter_unpack(records)):
            stamps_ptr, stamps_count, stamps_cap, start, finish, seconds, finished, valid_ptr, valid_count, valid_cap = lap
            if finished != 1 or not (isfinite(finish) and finish > 0 and isfinite(seconds) and seconds > 0):
                continue
            valid = None
            splits = []
            try:
                if valid_ptr and 0 < valid_count <= valid_cap <= 64:
                    valid = all(sector==VALID_SECTOR for sector in self.o.read(valid_ptr,valid_count))
                if stamps_ptr and 0 < stamps_count <= stamps_cap <= 64:
                    stamps = struct.unpack(f'<{stamps_count}f',self.o.read(stamps_ptr,stamps_count*4))
                    splits = split_times(start,stamps,finish)
            except OSError:
                pass  # An unavailable sector array can still have a usable completed lap time.
            details.append(dict(number=index+1,seconds=seconds,valid=valid,sectors=splits))
            if index==fastest and valid is True:
                row['best_lap'] = seconds
        if details:
            row.update(laps=len(details),last_lap=details[-1]['seconds'],last_lap_valid=details[-1]['valid'])
        if header != self.o.read(address,20):
            raise ValueError('Driver lap data changed during sampling')
        return row

    def sample(self):
        begin = time.monotonic()
        if begin-self.last_scan >= 5:
            self.refresh()
        connections,world,role = self.current_connections()
        rows = []
        skipped = 0
        for ref in self.channels:
            try:
                if not self.alive(ref):
                    continue
                obj = ref['address']
                fields = self.o.read(obj+0x28,0x48 if ref['kind']=='ActorChannel' else 0x28)
                conn = struct.unpack_from('<Q',fields)[0]
                if conn not in connections:
                    continue
                index = struct.unpack_from('<i',fields,0xc)[0]
                waiting = struct.unpack_from('<i',fields,0x24)[0]
                if not 0 <= index < 65536 or not 0 <= waiting <= 65536:
                    raise ValueError('通道计数异常')
                members = connections[conn]['members']
                if members is not None and (index >= len(members) or members[index] != obj):
                    continue
                actor_name = ref['kind']
                if ref['kind'] == 'ActorChannel':
                    actor = struct.unpack_from('<Q',fields,0x40)[0]
                    if actor:
                        _,key,num,_ = self.o.header(actor)
                        actor_name = self.o.name(key,num)
                rows.append(dict(key=f"{ref['index']}:{ref['serial']}",connection=connections[conn]['name'],
                                 channel=index,actor=actor_name,waiting=waiting))
            except (OSError,ValueError):
                skipped += 1
        rows.sort(key=lambda r:(-r['waiting'],r['connection'],r['channel']))
        return dict(process=self.identity, world=world, role=role, connection_count=len(connections),
                    channels=rows, max_queue=max((r['waiting'] for r in rows),default=None),
                    skipped=skipped, runtime=self.runtime_settings, session=self.session,
                    sample_ms=round((time.monotonic()-begin)*1000,1),
                    status='connected' if connections else 'no_peer', utc=now_iso())


def load_history(path):
    path = Path(path)
    if path.stat().st_size > 40*1024*1024:
        raise ValueError('请选不超过40MB的JSONL采样文件')
    rows = deque(maxlen=2000)
    with path.open(encoding='utf-8-sig') as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            if 'player_channels' in r:
                channels = [dict(key=f"{c['object_index']}:{c['object_serial']}",connection='历史连接（未记录编号）',
                                 channel=c['channel_index'],actor='PlayerState '+str((c.get('player') or {}).get('object_index','?')),
                                 waiting=c['outgoing_reliable_count']) for c in r['player_channels']]
                r = dict(utc=r['started_utc'],process=r.get('process'),channels=channels,
                         max_queue=max((c['waiting'] for c in channels),default=None),status='history',
                         connection_count=None,scope='历史样本仅含玩家状态通道')
            if 'channels' not in r or 'utc' not in r:
                continue
            for c in r['channels']:
                if not isinstance(c.get('waiting'),int) or not 0 <= c['waiting'] <= 65536:
                    raise ValueError('历史样本计数无效')
            # Derive rather than trusting a stale aggregate.
            r['max_queue'] = max((c['waiting'] for c in r['channels']),default=None)
            r['history'] = True
            rows.append(r)
    if not rows:
        raise ValueError('文件中没有可识别的队列采样')
    return list(rows)


def worker(out, stop, record_root, profile_filter=None):
    record_root.mkdir(parents=True,exist_ok=True)
    logger = logging.getLogger('kartkraft-net-monitor.'+str(record_root.resolve()))
    logger.propagate = False
    handler = RotatingFileHandler(record_root/'telemetry.jsonl',maxBytes=8*1024*1024,backupCount=3,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    probe = game = None
    profile = Path(profile_filter) if profile_filter is not None else None
    server_log = profile/'server.log' if profile and profile.name.startswith('server-') else None
    tail = LogTail(server_log) if server_log is not None else None
    result_settings = None
    last_discover = last_record = 0
    checked_at = None
    last = dict(status='waiting',channels=[],max_queue=None,utc=now_iso())
    try:
        while not stop.is_set():
            start = time.monotonic()
            try:
                log = tail.poll() if tail else {}
                if start-last_discover >= 3:
                    found = discover_game(profile_filter)
                    last_discover = time.monotonic()
                    checked_at = now_iso()
                    key = lambda v: (v['ProcessId'],v['CreationDate']) if v else None
                    if key(found) != key(game):
                        if probe:
                            probe.close()
                        probe,game = None,found
                        path = game['log_path'] if game and game['log_path'] else server_log
                        if path is None:
                            tail = None
                            log = {}
                        elif tail is None or tail.path != Path(path):
                            tail = LogTail(path)
                            log = tail.poll()
                if game:
                    if probe is None:
                        probe = Probe(game['ProcessId'])
                    last = probe.sample()
                    last['profile'] = game['profile']
                    last['log'] = log
                else:
                    result_log = {key:log[key] for key in ('results','phase','result_best_lap') if key in log}
                    last = dict(status='waiting',channels=[],max_queue=None,utc=now_iso(),log=result_log,
                                profile=str(profile_filter) if profile_filter else None,checked_utc=checked_at)
            except Exception as exc:
                last = dict(status='error',message=str(exc),channels=[],max_queue=None,utc=now_iso(),
                            log=tail.state() if tail else {},profile=game.get('profile') if game else str(profile) if profile else None)
                # Re-open on the next discovery; do not keep reading stale UObject addresses.
                if probe:
                    probe.close()
                probe = None
                stop.wait(1)
            if server_log is not None and last.get('log',{}).get('results'):
                if result_settings is None:
                    try:
                        ready = json.loads((profile/'ready.json').read_text(encoding='utf-8-sig'))
                        result_settings = {key:ready.get(key) for key in ('track','vehicle_class','session_mode','race_laps')}
                    except (OSError, ValueError, AttributeError):
                        pass
                last['result_settings'] = result_settings or {}
            while out.full():
                try:
                    out.get_nowait()
                except Exception:
                    break
            out.put(last)
            if start-last_record >= 1:
                summary = last.copy()
                for section,key in (('session','drivers'),('log','results')):
                    if section in last and key in last[section]:
                        summary[section] = {**last[section], key:[{k:v for k,v in row.items() if k!='lap_details'}
                                                                for row in last[section][key]]}
                logger.info(json.dumps(summary,ensure_ascii=False))
                last_record = start
            stop.wait(max(0,0.25-(time.monotonic()-start)))
    finally:
        if probe:
            probe.close()
        logger.removeHandler(handler)
        handler.close()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once',action='store_true',required=True)
    parser.add_argument('--profile',type=Path)
    args = parser.parse_args()
    game = discover_game(args.profile)
    if not game:
        print(json.dumps({'status':'waiting'}))
    else:
        probe = Probe(game['ProcessId'])
        try:
            result = probe.sample()
            result['profile'] = game['profile']
            result['log'] = LogTail(game['log_path']).poll() if game['log_path'] else {}
            print(json.dumps(result,ensure_ascii=True))
        finally:
            probe.close()
