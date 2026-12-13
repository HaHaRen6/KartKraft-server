"""Observe remote movement selection in a client started from this package."""
import json
from pathlib import Path
import argparse
import sys
import threading

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / 'work'))
sys.path.insert(0, str(root / 'runtime/vendor'))

import frida
from kartkraft_net_monitor import Probe, discover_game

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('profile', type=Path)
profile = parser.parse_args().profile.resolve()
if profile.parent != (root / 'runs').resolve() or not profile.name.startswith('Guest-'):
    raise SystemExit('Select a guest directly under the package runs directory')
game = discover_game(profile)
if not game or '-server' in game['CommandLine'].lower().split():
    raise SystemExit('Selected local client is not running')

source = r'''
const base = Process.getModuleByName('project_k-Win64-Shipping.exe').base;
if (base.add(0x19e2e40).readU32() !== 0x0270b980)
    throw new Error('Unexpected remote movement selector');
const interval = new Map();
const trace = Interceptor.attach(base.add(0x19e2e40), {
    onEnter(args) {
        const m = args[0];
        if (!m.readPointer().equals(base.add(0x53e1e98))) return;
        const index = m.add(0x28).readS32(), now = Date.now();
        if (now - (interval.get(index) || 0) < 1000) return;
        interval.set(index, now);
        const time = m.add(0x15c).readFloat(), offset = m.add(0x38).readFloat();
        const count = m.add(0x158).readS32(), mask = m.add(0x138).readS32();
        this.row = {index, time, offset, wanted:time-offset, count, mode:m.add(0x168).readU8(), switch_flag:m.add(0x270).readU8()};
        if (count > 0 && count <= 32 && mask === 31) {
            const arr = m.add(0x140).readPointer();
            if (!arr.isNull()) {
                const first = arr.add((m.add(0x150).readS32() & mask) * 0xf8);
                const last = arr.add((m.add(0x154).readS32() & mask) * 0xf8);
                this.row.first = first.add(4).readFloat();
                this.row.last = last.add(4).readFloat();
                this.row.iter = last.add(0xd).readU8();
            }
        }
    },
    onLeave(result) {
        if (this.row) send({...this.row, selected: !!(result.toInt32() & 255)});
    }
});
setTimeout(() => {trace.detach(); send({done:true});}, 8000);
'''

finished = threading.Event()
errors = []
def on_message(message, _data):
    payload = message.get('payload', message)
    if message.get('type') == 'error':
        errors.append(payload)
    if payload.get('done') or message.get('type') == 'error':
        finished.set()
    print(json.dumps(payload), flush=True)

verified = Probe(game['ProcessId'])
try:
    session = frida.attach(game['ProcessId'])
    try:
        script = session.create_script(source)
        script.on('message', on_message)
        script.load()
        if not finished.wait(10) or errors:
            raise SystemExit('Remote movement trace did not finish successfully')
    finally:
        session.detach()
finally:
    verified.close()
