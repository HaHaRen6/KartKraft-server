"""Read-only scene streaming and grid metadata for the supported KartKraft build."""
import argparse
import json
import runpy
import struct
import time
from datetime import datetime, timezone
from pathlib import Path

support = runpy.run_path(str(Path(__file__).with_name('read-kartkraft-server-state.py')))

def capture(pid):
    support['capture'](pid)
    handle = support['kernel'].OpenProcess(0x1010, False, pid)
    if not handle:
        raise OSError('Cannot open target')
    try:
        o = support['Objects'](handle, support['module_base'](pid))
        ins = support['Inspect'](o)
        chunks, _, maximum, count, max_chunks, chunk_count = struct.unpack('<QQiiii', o.read(o.base + 0x6b2c470, 32))
        if not (0 < count <= min(maximum, 1000000) and 0 < chunk_count <= max_chunks <= 128):
            raise ValueError('Invalid object table')
        rows, errors = [], []
        for ci, chunk in enumerate(struct.unpack(f'<{chunk_count}Q', o.read(chunks, chunk_count * 8))):
            n = min(65536, count - ci * 65536)
            if n <= 0: break
            for obj, _, _, serial, _ in struct.iter_unpack('<QiiiI', o.read(chunk, n * 24)):
                if not obj: continue
                try:
                    cls, key, number, _ = o.header(obj)
                    name, cname = o.name(key, number), o.cls_name(cls)
                    if name.startswith('Default__') or struct.unpack('<I', o.read(obj + 8, 4))[0] & 0x10: continue
                    if cname == 'Enum' and 'RaceGrid' in name:
                        data, num, cap = struct.unpack('<Qii', o.read(obj + 0x40, 16))
                        if not 0 < num <= cap <= 64: raise ValueError('Unexpected grid enum bounds')
                        entries = []
                        for ek, en, value in struct.iter_unpack('<IIq', o.read(data, num * 16)):
                            label = o.name(ek,en)
                            if not label.startswith(name + '::'): raise ValueError('Grid enum name mismatch')
                            entries.append(dict(name=label, value=value))
                        rows.append(dict(class_name=cname, name=name, entries=entries))
                        continue
                    if cname == 'RacePlayerState':
                        iface = obj + 0x1550
                        getter = ins.q(ins.q(iface) + 0x1a8)
                        rows.append(dict(class_name=cname, name=name, address=hex(obj), interface=hex(iface), getter_rva=hex(getter-o.base)))
                        continue
                    if not (cname.startswith('LevelStreaming') or 'Grid' in cname and 'Manager' in cname or cname in ('RaceGrid', 'RaceManager')): continue
                    props = ins.properties(cls)
                    row = dict(class_name=cname, name=name, path=o.path(obj), serial=serial, values={}, properties=props)
                    if cname == 'RaceManager':
                        raw = o.read(obj + 0xc0, 80)
                        data, num, cap = struct.unpack_from('<Qii', raw)
                        bits_ptr = struct.unpack_from('<Q', raw, 0x20)[0]
                        bit_count, _, _, free = struct.unpack_from('<iiii', raw, 0x28)
                        if not (0 <= free <= num <= cap <= 64 and bit_count == num): raise ValueError('Grid map bounds invalid')
                        bits = o.read(bits_ptr, (num+7)//8) if bits_ptr and num else raw[0x10:0x20]
                        entries = []
                        for i in range(num):
                            if not (bits[i//8] >> (i%8) & 1): continue
                            entry = o.read(data + i*32, 32)
                            array, nplayers, pcap = struct.unpack_from('<Qii', entry, 8)
                            if not 0 <= nplayers <= pcap <= 256: raise ValueError('Grid member array bounds invalid')
                            entries.append(dict(grid_type=entry[0], members=nplayers, capacity=pcap))
                        row['grid_member_map'] = entries
                    for field, desc in props.items():
                        if desc['kind'] in ('BoolProperty', 'IntProperty', 'ByteProperty', 'FloatProperty', 'ObjectProperty', 'EnumProperty'):
                            row['values'][field] = ins.value(obj, field, desc)
                            if field == 'LoadedLevel' and desc['kind'] == 'ObjectProperty':
                                p = ins.q(obj + desc['offset'])
                                row['values']['LoadedLevelPath'] = o.path(p) if p else None
                        elif desc['kind'] == 'NameProperty':
                            row['values'][field] = o.name(*struct.unpack('<II', o.read(obj + desc['offset'], 8)))
                        elif desc['kind'] == 'ArrayProperty':
                            data, num, cap = struct.unpack('<Qii', o.read(obj + desc['offset'], 16))
                            row['values'][field] = dict(count=num, capacity=cap)
                    rows.append(row)
                except (OSError, ValueError) as exc:
                    if len(errors) < 10: errors.append(str(exc))
        return dict(utc=datetime.now(timezone.utc).isoformat(), pid=pid, objects=rows, errors=errors)
    finally:
        support['kernel'].CloseHandle(handle)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--samples', type=int, default=1)
    parser.add_argument('--interval', type=float, default=1)
    args = parser.parse_args()
    if not 1 <= args.samples <= 180 or not 0.5 <= args.interval <= 5:
        parser.error('Invalid sampling limits')
    failures = 0
    with args.output.open('x', encoding='utf-8') as stream:
        for sample in range(args.samples):
            try:
                result = capture(args.pid)
                failures = 0
            except (OSError, ValueError) as exc:
                failures += 1
                result = dict(utc=datetime.now(timezone.utc).isoformat(), pid=args.pid, error=str(exc))
            if args.samples == 1:
                json.dump(result, stream, indent=2)
            else:
                stream.write(json.dumps(result) + '\n')
            stream.flush()
            if sample % 10 == 0 or 'error' in result:
                print(json.dumps(dict(sample=sample+1, objects=len(result.get('objects', [])), error=result.get('error'))), flush=True)
            if failures >= 5: break
            if sample + 1 < args.samples: time.sleep(args.interval)
