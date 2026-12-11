"""Read reflected player/actor state only; no game calls or memory writes."""
import argparse
import json
import math
import runpy
import struct
import time
from datetime import datetime, timezone
from pathlib import Path

support = runpy.run_path(str(Path(__file__).with_name('read-kartkraft-player-entities.py')))
Objects, kernel, module_base = (support[n] for n in ('Objects', 'kernel', 'module_base'))


class Inspect:
    def __init__(self, objects):
        self.o = objects
        self.cache = {}

    def q(self, address):
        return struct.unpack('<Q', self.o.read(address, 8))[0]

    def properties(self, cls):
        if cls in self.cache:
            return self.cache[cls]
        original_class = cls
        result = {}
        seen_classes = set()
        for _ in range(20):
            if not cls:
                break
            if cls in seen_classes:
                raise ValueError('Cyclic reflected class chain')
            seen_classes.add(cls)
            owner_name = self.o.cls_name(cls)
            prop = self.q(cls + 0x50)
            seen_fields = set()
            for _ in range(512):
                if not prop:
                    break
                if prop in seen_fields:
                    raise ValueError('Cyclic reflected field chain')
                seen_fields.add(prop)
                field = self.o.read(prop, 0x80)
                key, number = struct.unpack_from('<II', field, 0x28)
                name = self.o.name(key, number)
                field_class = struct.unpack_from('<Q', field, 8)[0]
                kind = self.o.name(*struct.unpack('<II', self.o.read(field_class, 8)))
                dim, size = struct.unpack_from('<ii', field, 0x38)
                offset = struct.unpack_from('<i', field, 0x4c)[0]
                if not (1 <= dim <= 4096 and 1 <= size <= 0x10000 and 0 <= offset <= 0x10000):
                    raise ValueError('Invalid reflected property bounds')
                desc = dict(owner=owner_name, kind=kind, offset=offset, size=size, dim=dim)
                if kind == 'BoolProperty':
                    desc['bool_layout'] = list(field[0x78:0x7c])
                if kind == 'StructProperty':
                    struct_ptr = struct.unpack_from('<Q', field, 0x78)[0]
                    desc['struct_address'] = struct_ptr
                    desc['struct_name'] = self.o.cls_name(struct_ptr)
                if kind == 'ArrayProperty' and name in ('RankedLapData', 'PlayerUniqueIDs', 'PlayerLapsData',
                                                        'PlayerPositions', 'Laps', 'SectorValidities', 'SectorTimeStamps'):
                    inner = self.o.read(struct.unpack_from('<Q', field, 0x78)[0], 0x80)
                    inner_class = struct.unpack_from('<Q', inner, 8)[0]
                    inner_kind = self.o.name(*struct.unpack('<II', self.o.read(inner_class, 8)))
                    desc['element_kind'] = inner_kind
                    desc['element_size'] = struct.unpack_from('<i', inner, 0x3c)[0]
                    if inner_kind == 'StructProperty':
                        desc['element_struct'] = struct.unpack_from('<Q', inner, 0x78)[0]
                        desc['element_name'] = self.o.cls_name(desc['element_struct'])
                result.setdefault(name, desc)
                prop = struct.unpack_from('<Q', field, 0x20)[0]
            else:
                raise ValueError('Too many reflected fields')
            cls = self.q(cls + 0x40)
        else:
            raise ValueError('Too many class ancestors')
        self.cache[original_class] = result
        return result

    def ref(self, ptr):
        if not ptr:
            return None
        cls, key, number, _ = self.o.header(ptr)
        return dict(name=self.o.name(key, number), class_name=self.o.cls_name(cls),
                    object_index=struct.unpack('<i', self.o.read(ptr + 0xc, 4))[0])

    def value(self, obj, name, p):
        address = obj + p['offset']
        kind = p['kind']
        if kind == 'BoolProperty':
            field_size, byte_offset, byte_mask, field_mask = p['bool_layout']
            if not (field_size in (1, 2, 4, 8) and byte_offset < field_size and field_mask):
                raise ValueError('Unexpected boolean layout')
            return bool(self.o.read(address + byte_offset, 1)[0] & field_mask)
        if kind in ('ObjectProperty', 'ClassProperty'):
            return self.ref(self.q(address))
        if kind == 'StrProperty' and name == 'CollisionProfileName':
            data, num, cap = struct.unpack('<Qii', self.o.read(address, 16))
            if not 0 <= num <= cap <= 128 or (num and not data):
                raise ValueError('Invalid collision profile name')
            return self.o.read(data, num * 2).decode('utf-16-le').rstrip('\0') if num else ''
        if kind == 'NameProperty' and name == 'CollisionProfileName':
            return self.o.name(*struct.unpack('<II', self.o.read(address, 8)))
        if kind in ('IntProperty', 'UInt32Property', 'FloatProperty', 'ByteProperty', 'Int8Property', 'EnumProperty'):
            fmt = {'IntProperty':'i','UInt32Property':'I','FloatProperty':'f','ByteProperty':'B','Int8Property':'b','EnumProperty':'B'}[kind]
            if kind == 'EnumProperty' and p['size'] != 1:
                return {'unread_enum_size':p['size']}
            val = struct.unpack('<' + fmt, self.o.read(address, struct.calcsize(fmt)))[0]
            return val if not isinstance(val, float) or math.isfinite(val) else 'nonfinite'
        if kind == 'StructProperty':
            if p['size'] == 12 and (p['struct_name'] in ('Vector','Rotator') or p['struct_name'].startswith('Vector_NetQuantize')):
                return list(struct.unpack('<fff', self.o.read(address, 12)))
            if p['struct_name'] in ('BDSuperEntityStateSnapshot','VehicleRaceMemberStewardState','RaceLapData','RaceLap','TrackSpacePos'):
                return {n:self.value(address,n,field) for n,field in self.properties(p['struct_address']).items()}
            if p['struct_name'] in ('BodyInstance', 'CollisionResponseContainer'):
                fields = self.properties(p['struct_address'])
                select = ('bSimulatePhysics','CollisionEnabled','ObjectType','CollisionProfileName','ResponseToChannels')
                return {n:self.value(address,n,f) for n,f in fields.items()
                        if n in select or (p['struct_name']=='CollisionResponseContainer' and n=='Vehicle')}
        if kind == 'ArrayProperty' and name in ('PlayerArray', 'AttachChildren', 'RaceMembersRegistered'):
            data, num, cap = struct.unpack('<Qii', self.o.read(address, 16))
            if not 0 <= num <= cap <= 256:
                raise ValueError('Invalid actor or race roster array bounds')
            if not num:
                return []
            if name == 'RaceMembersRegistered':
                if p['owner'] != 'RaceGameState' or p['offset'] != 0x948:
                    raise ValueError('Unexpected race roster layout')
                return list(struct.unpack(f'<{num}i', self.o.read(data, num * 4)))
            return [self.ref(v) for v in struct.unpack(f'<{num}Q', self.o.read(data, num * 8))]
        return {'unread_kind':kind, 'size':p['size']}

    def selected(self, obj, names):
        props = self.properties(self.o.header(obj)[0])
        return {name: self.value(obj, name, props[name]) for name in names if name in props}

    def functions(self, cls):
        result = {}
        for _ in range(20):
            if not cls:
                return result
            field = self.q(cls + 0x48)
            for _ in range(512):
                if not field:
                    break
                field_cls, key, number, _ = self.o.header(field)
                name = self.o.name(key, number)
                if self.o.cls_name(field_cls) == 'Function' and any(s in name for s in ('Prediction','Remote','Vehicle','PlayerArray','OnRep','Visible','Hidden')):
                    candidate = self.q(field + 0xd8) - self.o.base
                    result[name] = {'candidate_native_rva':hex(candidate) if 0 <= candidate < 0x7000000 else None}
                field = self.q(field + 0x28)
            cls = self.q(cls + 0x40)
        raise ValueError('Too many function ancestors')

    def actor(self, obj):
        props = self.properties(self.o.header(obj)[0])
        if props.get('Owner', {}).get('offset') != 0xe0 or props.get('Role', {}).get('offset') != 0xf0:
            raise ValueError('Actor layout failed independent known-offset validation')
        names = ('Owner','RootComponent','bHidden','bActorEnableCollision','bReplicates',
                 'bOnlyRelevantToOwner','bAlwaysRelevant','Role','RemoteRole','NetDormancy',
                 'NetUpdateFrequency','PlayerState','Pawn','PlayerArray','pLocalPlayerState','RaceMembersRegistered',
                 'GameStateMultiplayerSettings_RemotePredictionMethod',
                 'GameStateMultiplayerSettings_RemotePredictionCrossOverMode',
                 'GameStateMultiplayerSettings_RemotePredictionSubMode','bRemoteCollisionEnabled','bProximityGhostEffectEnabled','CollisionProfileName',
                 'bIsClientPlayer','bIsHumanPlayer','bCollisionEnabled','bPhysicsEnabledLocally','bPhysicsInitialised',
                 'HighRepVehiclePosX','HighRepVehiclePosY',
                 'RemoteMovementManager','RemoteSnapshotServerTimeOffset','OwningBDPlayerState','Controller',
                 'LocomotionType','StateSnapshotReplicated','StateSnapshotSendRate','RaceMemberState',
                 'PreviousLapsComplete','PreviousLapsStarted','bPreviousLapValid','TrackType',
                 'RaceMemberStewardState','CachedSessionFastestLapData','bHasLapDataOverride','LapDataOverrideType')
        result = {**self.ref(obj), 'fields': self.selected(obj, names)}
        root_p = props.get('RootComponent')
        root = self.q(obj + root_p['offset']) if root_p else 0
        if root:
            result['root'] = {**self.ref(root), 'fields': self.selected(root,
                ('RelativeLocation','RelativeRotation','RelativeScale3D','AttachParent','AttachChildren','bVisible','bHiddenInGame'))}
        primitive = props.get('RootPhysicsComponent', {})
        if primitive.get('kind') == 'ObjectProperty' and primitive.get('offset') == 0xe38:
            component = self.q(obj + 0xe38)
            if component:
                result['root_physics'] = {**self.ref(component), 'fields':self.selected(component, ('BodyInstance',))}
        return result


def snapshot(o):
    # Existing build/table signature validation before interpreting reflection.
    support['snapshot'](o)
    inspect = Inspect(o)
    chunks, _, maximum, count, max_chunks, chunk_count = struct.unpack('<QQiiii', o.read(o.base + 0x6b2c470, 32))
    pointers = struct.unpack(f'<{chunk_count}Q', o.read(chunks, chunk_count * 8))
    result = {'actors': [], 'managers':[], 'errors': [], 'metadata': {}, 'functions':{}, 'setting_functions':[]}
    for chunk_index, chunk in enumerate(pointers):
        size = min(65536, count - chunk_index * 65536)
        if size <= 0:
            break
        for address, _, _, serial, _ in struct.iter_unpack('<QiiiI', o.read(chunk, size * 24)):
            if not address:
                continue
            try:
                cls, key, number, _ = o.header(address)
                cls_name = o.cls_name(cls)
                if cls_name == 'Function' and o.name(key, number) in ('SetPredictionMethod','SetPredictionSubMode','SetPredictionCrossOverMode','SetGameModeOptions','SetRMMPredictionMethod','GetRMMPredictionMethod'):
                    candidate = inspect.q(address + 0xd8) - o.base
                    result['setting_functions'].append({'path':o.path(address), 'params':inspect.properties(address), 'native_rva':hex(candidate) if 0 <= candidate < 0x7000000 else None})
                if cls_name not in ('BDPlayerState', 'RacePlayerState', 'BDPlayerController', 'RaceGameState') and 'MovementManager' not in cls_name:
                    continue
                name = o.name(key, number)
                if name.startswith('Default__'):
                    continue
                props = inspect.properties(cls)
                result['metadata'][cls_name] = props
                result['functions'][cls_name] = inspect.functions(cls)
                if 'MovementManager' in cls_name:
                    simple = [n for n,p in props.items() if p['kind'] in ('IntProperty','FloatProperty','BoolProperty','ObjectProperty')]
                    manager = {**inspect.ref(address), 'path':o.path(address), 'fields':inspect.selected(address, simple), 'vtable_rva':hex(inspect.q(address)-o.base)}
                    if cls_name == 'BDSuperEntityServerMovementManager':
                        manager['bound_actor_weak'] = list(struct.unpack('<ii', o.read(address + 0x28,8)))
                        mask = struct.unpack('<i',o.read(address + 0x138,4))[0]
                        first,last,num = struct.unpack('<iii',o.read(address + 0x150,12))
                        manager['snapshot_ring'] = {'mask':mask,'first':first,'last':last,'count':num,
                            'time_offset':struct.unpack('<f',o.read(address+0x38,4))[0],
                            'last_update_time':struct.unpack('<f',o.read(address+0x15c,4))[0]}
                        if mask == 31 and 0 < num <= 32 and last >= 0:
                            newest = inspect.q(address + 0x140) + (last & mask) * 0xf8
                            manager['snapshot_ring']['newest'] = {'timestamp':struct.unpack('<f',o.read(newest+4,4))[0], 'iteration':o.read(newest+0xd,1)[0], 'location':list(struct.unpack('<fff',o.read(newest+0x10,12)))}
                            if first >= 0:
                                oldest = inspect.q(address + 0x140) + (first & mask) * 0xf8
                                manager['snapshot_ring']['oldest_timestamp'] = struct.unpack('<f',o.read(oldest+4,4))[0]
                    result['managers'].append(manager)
                    continue
                if not support['is_supported_map'](o.path(address)):
                    continue
                actor = inspect.actor(address)
                actor['object_serial'] = serial
                if cls_name in ('BDPlayerState', 'RacePlayerState'):
                    actor['race_player_id'] = struct.unpack('<i', o.read(address + 0x1038, 4))[0]
                    actor['entities'] = {}
                    for slot, slot_name in enumerate(('vehicle','avatar','drone','team')):
                        entity = inspect.q(address + 0x838 + slot * 8)
                        if entity:
                            actor['entities'][slot_name] = inspect.actor(entity)
                            if slot_name == 'vehicle':
                                vt = inspect.q(entity)
                                actor['entities'][slot_name]['native_slots'] = {hex(off):hex(inspect.q(vt + off)-o.base) for off in (0x768,0x770,0x7a8)}
                                actor['entities'][slot_name]['movement_path_flags'] = list(o.read(entity + 0xd58,3))
                                actor['entities'][slot_name]['internal_data_iteration'] = o.read(entity + 0x4f8,1)[0]
                                actor['entities'][slot_name]['snapshot_delegate_count'] = struct.unpack('<i',o.read(entity + 0xb00,4))[0]
                            entity_cls = o.header(entity)[0]
                            entity_cls_name = o.cls_name(entity_cls)
                            result['metadata'][entity_cls_name] = inspect.properties(entity_cls)
                            result['functions'][entity_cls_name] = inspect.functions(entity_cls)
                result['actors'].append(actor)
            except (ValueError, OSError) as exc:
                if len(result['errors']) < 20:
                    result['errors'].append(str(exc))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--samples', type=int, default=1)
    parser.add_argument('--interval', type=float, default=3)
    args = parser.parse_args()
    if not 1 <= args.samples <= 20 or not 0 <= args.interval <= 30:
        parser.error('Invalid sampling limits')
    handle = kernel.OpenProcess(0x1010, False, args.pid)
    if not handle:
        raise support['reader']['c'].WinError(support['reader']['c'].get_last_error())
    try:
        base = module_base(args.pid)
        identity = support['process_identity'](handle, args.pid)
        with args.output.open('x', encoding='utf-8') as stream:
            for i in range(args.samples):
                record = {'process':identity, 'utc':datetime.now(timezone.utc).isoformat(), **snapshot(Objects(handle, base))}
                stream.write(json.dumps(record) + '\n')
                stream.flush()
                print(json.dumps({'sample': i + 1, 'actors':len(record['actors']), 'errors':record['errors']}), flush=True)
                if i + 1 < args.samples:
                    time.sleep(args.interval)
    finally:
        kernel.CloseHandle(handle)


if __name__ == '__main__':
    main()
