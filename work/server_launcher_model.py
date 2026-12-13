"""Portable launcher settings and process commands; no UI or game side effects on import."""
from ipaddress import IPv4Address
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import uuid
from datetime import datetime, timezone, timedelta
from server_content import MAPS, VEHICLES
from server_ui_language import chinese

PACKAGE = Path(__file__).resolve().parent.parent
PORT_ERROR = 'UDP 端口必须为 1–65535 的整数。'
RACE_WAIT_ERROR = '赛前等待必须为 30–300 秒。'
RACE_LAPS_ERROR = '正赛圈数必须为 1–99 圈。'
RACE_MIN_DRIVERS_ERROR = '发车人数门槛必须为 0–24 人。'
SESSION_MODES = {'practice': '练习赛', 'race': '正赛'}
DEFAULTS = dict(Mode='Dedicated', GameExe='', Track='AMSP', VehicleClass='KA100',
                Collisions=True, TickRate=30, PracticeSeconds=900, Language='zh',
                ListenAddress='0.0.0.0', ListenPort=18886, SessionMode='practice',
                RaceWaitSeconds=90, RaceLaps=3, RaceMinDrivers=0)


def validate(data):
    result = {**DEFAULTS, **data}
    if result['Track'] not in MAPS.values(): raise ValueError('请选择列表中的地图。')
    if result['VehicleClass'] not in VEHICLES.values(): raise ValueError('请选择列表中的车辆级别。')
    if type(result['Collisions']) is not bool: raise ValueError('碰撞设置必须为开或关。')
    if type(result['TickRate']) is not int or result['TickRate'] not in (30,45,60): raise ValueError('Tick 请选择 30、45 或 60。')
    if type(result['PracticeSeconds']) is not int or not 180 <= result['PracticeSeconds'] <= 900:
        raise ValueError('练习时长必须为 3–15 分钟。')
    if result['SessionMode'] not in ('practice', 'race'):
        raise ValueError('请选择练习赛或正赛。')
    if type(result['RaceWaitSeconds']) is not int or not 30 <= result['RaceWaitSeconds'] <= 300:
        raise ValueError(RACE_WAIT_ERROR)
    if type(result['RaceLaps']) is not int or not 1 <= result['RaceLaps'] <= 99:
        raise ValueError(RACE_LAPS_ERROR)
    if type(result['RaceMinDrivers']) is not int or not 0 <= result['RaceMinDrivers'] <= 24:
        raise ValueError(RACE_MIN_DRIVERS_ERROR)
    address = result['ListenAddress']
    try:
        parsed = IPv4Address(address) if isinstance(address, str) else None
        if parsed is None or (not parsed.is_unspecified and not 0 < parsed.packed[0] < 224):
            raise ValueError()
    except ValueError:
        raise ValueError('请填写服务器电脑的 IPv4 地址，或用 0.0.0.0 监听所有 IPv4 网卡。') from None
    if type(result['ListenPort']) is not int or not 1 <= result['ListenPort'] <= 65535:
        raise ValueError(PORT_ERROR)
    exe = result['GameExe']
    if not isinstance(exe, str) or any(c in exe for c in ('\x00','\n','\r','"')):
        raise ValueError('游戏路径格式不正确。')
    if exe and (Path(exe).name.lower() != 'project_k-win64-shipping.exe' or not Path(exe).is_file()):
        raise ValueError('请选择已安装的 project_k-Win64-Shipping.exe，或留空自动检测。')
    result['Mode'] = 'Dedicated'
    if result['Language'] not in ('zh','en'):
        result['Language'] = 'zh'
    return {key: result[key] for key in DEFAULTS}


def load_settings(package=PACKAGE):
    file = package/'settings.json'
    return validate(json.loads(file.read_text(encoding='utf-8-sig')) if file.exists() else {})


def current_profile(role, package=PACKAGE):
    if role not in ('server','client'): raise ValueError('未知的监测目标。')
    file=package/'runs'/('current-'+role+'.json')
    if not file.exists(): return None
    profile=Path(json.loads(file.read_text(encoding='utf-8-sig'))['profile']).resolve()
    if profile.parent != (package/'runs').resolve(): raise ValueError('监测配置不属于当前独服包。')
    return profile


def save_settings(data, package=PACKAGE):
    value = validate(data)
    tmp = package/('settings-'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        tmp.replace(package/'settings.json')
    finally:
        tmp.unlink(missing_ok=True)
    return value


def command(script, *args, package=PACKAGE):
    return ['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(package/'scripts'/script),*map(str,args)]


def format_ue_command_line(argv):
    """Build a Windows command line matching UE4 FParse::Value (-Key="value with spaces")."""
    parts = []
    for index, arg in enumerate(argv):
        if any(char in arg for char in '"\x00\r\n'):
            raise ValueError('Command-line arguments must not contain quotes or control characters')
        if index > 0 and arg.startswith('-') and '=' in arg:
            key, value = arg.split('=', 1)
            parts.append(f'{key}="{value}"' if any(char.isspace() for char in value) else arg)
        elif any(char.isspace() for char in arg):
            parts.append(f'"{arg}"')
        else:
            parts.append(arg)
    return ' '.join(parts)


def remote_steam_options(profile):
    profile = profile.strip()
    match = re.fullmatch(r'-UserDir="([^"\r\n]+)"(?:\s+-EnableGRPC=false)?',profile,re.I)
    if match:
        profile = match[1]
    path = PureWindowsPath(profile)
    if any(char in profile for char in '"\x00\r\n') or not path.is_absolute() or not path.name.lower().startswith('guest-'):
        raise ValueError('请填写远程电脑的 Guest 配置绝对路径，或粘贴原来的 -UserDir 启动项。')
    return f'-UserDir="{path}" -EnableGRPC=false'


def remote_setup_command(address, port, package=PACKAGE):
    validate(dict(ListenAddress=address,ListenPort=port))
    host = IPv4Address(address)
    if host.is_unspecified or host.is_loopback:
        raise ValueError('请填写远程车手可以访问的服务器 IPv4。')
    generator = (package/'scripts/New-KartKraftGuestAuto.ps1').read_text(encoding='utf-8-sig').rstrip()
    return (
        '& {\n$ErrorActionPreference = \'Stop\'\n$launch = & {\n'+generator+
        f"\n}} -Address '{host}' -Port {port} -OutputRoot (Join-Path $env:LOCALAPPDATA 'KartKraft-Client')\n"+
        r'''if ($launch -notmatch '^-UserDir="([^"]+)"(?:\s+-EnableGRPC=false)?$') { throw 'No Guest profile was generated.' }
$config = Join-Path $Matches[1] 'Saved\Config\WindowsNoEditor'
$defaults = Join-Path $env:LOCALAPPDATA 'project_k\Saved\Config\WindowsNoEditor'
foreach ($name in 'Input.ini', 'GameUserSettings.ini', 'Preferences.ini') {
    $source = Join-Path $defaults $name
    if (Test-Path -LiteralPath $source -PathType Leaf) { Copy-Item -LiteralPath $source -Destination $config }
}
if ($launch -notmatch '(?i)\s-EnableGRPC=false$') { $launch = "$launch -EnableGRPC=false" }
Set-Clipboard -Value $launch
$launch
}
''')


def launch(script, *args, package=PACKAGE):
    env = os.environ.copy()
    env['PYTHONIOENCODING']='utf-8'
    return subprocess.Popen(command(script,*args,package=package), cwd=package, env=env,stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)


def request_stop(profile, package=PACKAGE):
    profile = Path(profile).resolve()
    if profile.parent != (package/'runs').resolve() or not profile.name.startswith('server-'):
        raise ValueError('拒绝停止不属于本包的场次。')
    # Cancellation before the runner creates its profile makes startup fail cleanly.
    profile.mkdir(parents=True, exist_ok=True)
    (profile/'STOP.request').write_text('Requested by graphical launcher', encoding='utf-8')


def race_start_status(profile):
    try:
        data = json.loads((profile/'race-start.json').read_text(encoding='utf-8'))
        if (isinstance(data, dict) and type(data.get('count')) is int and 0 <= data['count'] <= 256 and
                type(data.get('released')) is bool):
            return data
    except (OSError, ValueError):
        pass
    return {}


def request_race_start(profile, package=PACKAGE):
    profile = Path(profile).resolve()
    if profile.parent != (package/'runs').resolve() or not profile.name.startswith('server-'):
        raise ValueError('请选择本启动器中的正赛。')
    status = race_start_status(profile)
    if status.get('released') or not status.get('count') or (profile/'STOP.request').exists():
        raise ValueError('正赛仍在等待车手，或已经发车。')
    try:
        with (profile/'START-RACE.request').open('x', encoding='utf-8'):
            pass
    except FileExistsError:
        pass


def ready_settings(profile, sample):
    """Accept readiness only for a live, matching dedicated process and a fresh sample."""
    if (sample.get('role') != '独立服务器' or sample.get('status') not in ('connected','no_peer') or
        sample.get('profile') != str(profile)):
        return None
    try:
        ready = json.loads((Path(profile)/'ready.json').read_text(encoding='utf-8-sig'))
        created = sample['process']['creation_time_filetime']
        born = datetime(1601,1,1,tzinfo=timezone.utc)+timedelta(microseconds=created//10)
        stamp = datetime.fromisoformat(sample['utc'])
        ready_time = datetime.fromisoformat(ready['utc'])
        if (type(ready['pid']) is not int or ready['pid'] != sample['process']['pid'] or
            not born <= ready_time <= stamp or not 0 <= (datetime.now(timezone.utc)-stamp).total_seconds() <= 10):
            return None
        collision=ready['collisions']
        if type(collision) is not bool:
            collision={'on':True,'off':False}.get(collision)
        return validate(dict(Track=ready['track'], VehicleClass=ready['vehicle_class'],
            Collisions=collision, TickRate=ready['tick_rate'],
            ListenAddress=ready['listen_address'], ListenPort=ready['port'],
            SessionMode=ready.get('session_mode','practice'),
            RaceWaitSeconds=ready.get('pre_race_seconds') or DEFAULTS['RaceWaitSeconds'],
            RaceLaps=ready.get('race_laps') or DEFAULTS['RaceLaps'],
            RaceMinDrivers=ready.get('race_min_drivers',0)))
    except (OSError,ValueError,KeyError,TypeError,OverflowError):
        return None


def describe_event(event, tr=chinese):
    name = event.get('event','')
    if name == 'spawned': return tr('服务进程已启动，正在初始化…')
    if name == 'native_map_selected': return tr('赛道已选择：{track}',track=event.get('after','').split('/')[-1])
    if name == 'vehicle_class_applied': return tr('车型筛选已生效：{vehicle}',vehicle=event.get('vehicle_class',''))
    if name == 'collision_policy_applied':
        return tr('当前阶段车辆碰撞：{state}',state=tr('开启' if event.get('effective') else '关闭'))
    if name == 'late_grid_native_assignment': return tr('玩家发车位已分配。')
    if name == 'registration_task_reference_restored': return tr('玩家注册流程已就绪。')
    if name == 'practice_time_task_overridden': return tr('练习时长：{minutes} 分钟。',minutes=event.get('seconds',0)//60)
    if name == 'pre_race_countdown_confirmed':
        return tr('赛前等待：{seconds} 秒。',seconds=event['seconds'])
    if name == 'race_start_gate_armed':
        return tr('发车门槛为 {count} 名就位车手。',count=event['minimum'])
    if name == 'race_start_released':
        return tr('已手动发车。' if event['reason']=='manual' else '人数已达门槛，自动发车。')
    if name == 'race_start_ignored':
        return tr('请等至少一名车手进入发车区。')
    if name == 'race_lap_limit_configured':
        return tr('正赛已开始，共 {laps} 圈。',laps=event['laps'])
    if name.endswith('_refused') or name in ('refused','script_error'):
        return tr('启动检查失败：{error}',error=str(event.get('error',event.get('message',tr('详见原始日志')))))
    if name == 'owned_process_stopped': return tr('服务进程已停止。')
    return None
