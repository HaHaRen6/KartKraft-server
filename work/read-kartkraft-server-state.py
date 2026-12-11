"""Read-only dedicated-mode/initialization probe; no hooks or native calls."""
import argparse
import json
import runpy
import struct
from datetime import datetime, timezone
from pathlib import Path

support = runpy.run_path(str(Path(__file__).with_name('read-kartkraft-visibility.py')))
Objects, kernel, module_base, Inspect = (support[n] for n in ('Objects', 'kernel', 'module_base', 'Inspect'))

def capture(pid):
    handle = kernel.OpenProcess(0x1010, False, pid)
    if not handle:
        raise OSError('Cannot open target for read-only inspection')
    try:
        o = Objects(handle, module_base(pid))
        signature = bytes.fromhex('488b41304885c074080fb6804c020000c3')
        if o.read(o.base + 0x3873880, len(signature)) != signature:
            raise ValueError('Dedicated-instance getter signature does not match supported build')
        if o.name(0) != 'None':
            raise ValueError('Unexpected FName pool')
        ins = Inspect(o)
        chunks, _, maximum, count, max_chunks, chunk_count = struct.unpack('<QQiiii', o.read(o.base + 0x6b2c470, 32))
        if not (0 < count <= min(maximum, 1000000) and 0 < chunk_count <= max_chunks <= 128):
            raise ValueError('Invalid object table')
        records = []
        for chunk_index, chunk in enumerate(struct.unpack(f'<{chunk_count}Q', o.read(chunks, chunk_count * 8))):
            size = min(65536, count - chunk_index * 65536)
            if size <= 0:
                break
            for obj, flags, cluster, serial, pad in struct.iter_unpack('<QiiiI', o.read(chunk, size * 24)):
                if not obj:
                    continue
                cls, key, number, outer = o.header(obj)
                name = o.name(key, number)
                if name.startswith('Default__') or struct.unpack('<I', o.read(obj + 8, 4))[0] & 0x10:
                    continue
                cname = o.cls_name(cls)
                if cname not in ('BDGameInstance', 'GameEngine', 'World', 'IpNetDriver') and not cname.startswith('BDGameInstanceState') and not any(term in cname for term in ('GameEngine', 'GameState', 'GameMode')):
                    continue
                row = dict(class_name=cname, name=name, object_index=struct.unpack('<i', o.read(obj+12, 4))[0], serial=serial)
                row['vtable_rva'] = hex(ins.q(obj) - o.base)
                props = ins.properties(cls)
                if cname == 'BDGameInstance':
                    context = ins.q(obj+0x30)
                    row['world_context_present'] = bool(context)
                    row['run_as_dedicated'] = bool(o.read(context+0x24c, 1)[0]) if context else None
                    row['property_names'] = list(props)
                for field, desc in props.items():
                    if field == 'SessionConfig' and desc['kind'] == 'StructProperty':
                        row[field] = {n:ins.value(obj+desc['offset'], n, p) for n,p in ins.properties(desc['struct_address']).items()}
                    elif field in ('LocalPlayers', 'PlayerArray', 'ClientConnections'):
                        data, n, capacity = struct.unpack('<Qii', o.read(obj+desc['offset'], 16))
                        if not 0 <= n <= capacity <= 1024:
                            raise ValueError('Unexpected player/connection array bounds')
                        row[field+'_count'] = n
                    elif field in ('GameViewport', 'NetDriver', 'GameState', 'AuthorityGameMode', 'ServerConnection', 'CurrentState', 'CurrentGameInstanceState', 'pCurrentState', 'NetServerMaxTickRate', 'bClampListenServerTickRate', 'ReplicatedWorldTimeSeconds', 'ElapsedTime', 'NumPlayers', 'NumSpectators'):
                        row[field] = ins.value(obj, field, desc)
                records.append(row)
        return dict(utc=datetime.now(timezone.utc).isoformat(), pid=pid, is_client=bool(o.read(o.base+0x6a9f224,1)[0]), objects=records)
    finally:
        kernel.CloseHandle(handle)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('pid', type=int)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = capture(args.pid)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    for item in result['objects']:
        print(json.dumps({k:v for k,v in item.items() if k != 'property_names'}, ensure_ascii=False))
