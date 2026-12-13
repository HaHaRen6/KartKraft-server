"""Read selected KartKraft player entity state for Steam build 10203351."""

import argparse
import json
import platform
import runpy
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

reader = runpy.run_path(str(Path(__file__).with_name("read-kartkraft-race-objects.py")))
Objects, kernel, module_base = (reader[key] for key in ("Objects", "k", "module_base"))
SLOTS = ("vehicle", "avatar", "drone", "team")
SUPPORTED_MAPS = frozenset(
    item["package"].rsplit("/", 1)[-1]
    for item in json.loads(Path(__file__).with_name("content_catalog.json").read_text(encoding="utf-8"))["tracks"]
)


def is_supported_map(path):
    package = path.partition('.')[0]
    return package.rsplit('/', 1)[-1] in SUPPORTED_MAPS


def process_identity(handle, pid):
    c, w = reader["c"], reader["w"]
    kernel.GetProcessTimes.argtypes = (w.HANDLE,) + (c.POINTER(w.FILETIME),) * 4
    times = [w.FILETIME() for _ in range(4)]
    if not kernel.GetProcessTimes(handle, *(c.byref(value) for value in times)):
        raise c.WinError(c.get_last_error())
    return {
        "computer": platform.node(),
        "pid": pid,
        "creation_time_filetime": (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime,
    }


def snapshot(objects, tasks=None, channels=None, grids=None, native_targets=None, create_tasks=None):
    signature = bytes.fromhex("40 55 53 56 57 41 54 41 55 41 56 41 57")
    if objects.read(objects.base + 0x1A7F680, len(signature)) != signature:
        raise ValueError("Unexpected entity update function signature")
    chunks, _, maximum, count, max_chunks, chunk_count = struct.unpack(
        "<QQiiii", objects.read(objects.base + 0x6B2C470, 32)
    )
    if not 0 < count <= min(maximum, 1_000_000) or not 0 < chunk_count <= max_chunks <= 128:
        raise ValueError("Unexpected UE object table layout")
    if objects.name(0) != "None":
        raise ValueError("Unexpected FName pool")

    results = []
    identities = {}
    chunk_pointers = struct.unpack(f"<{chunk_count}Q", objects.read(chunks, chunk_count * 8))
    for chunk_index, chunk in enumerate(chunk_pointers):
        size = min(65_536, count - chunk_index * 65_536)
        if size <= 0:
            break
        entries = objects.read(chunk, size * 24)
        for index, (address, _, _, serial, _) in enumerate(struct.iter_unpack("<QiiiI", entries)):
            if not address:
                continue
            identity = {"object_index": chunk_index * 65_536 + index, "object_serial": serial}
            if tasks is not None or channels is not None:
                identities[address] = identity
            try:
                player = read_player(objects, address)
                if player is None and tasks is not None:
                    task = read_update_task(objects, address)
                    if task is not None:
                        tasks.append({**identity, **task})
                if player is None and create_tasks is not None:
                    task = read_create_task(objects, address)
                    if task is not None:
                        create_tasks.append({**identity, **task})
                if player is None and channels is not None:
                    channel = read_player_channel(objects, address)
                    if channel is not None:
                        channels.append({**identity, **channel})
                if player is None and grids is not None:
                    grid = read_grid_lists(objects, address)
                    if grid is not None:
                        grids.append({**identity, **grid})
            except (OSError, ValueError):
                continue
            if player is not None:
                results.append({
                    **identity,
                    "entities": player,
                })
                if native_targets is not None:
                    table = struct.unpack("<Q", objects.read(address, 8))[0]
                    # execServerRPC_SuperEntitiesChanged at RVA 0x1bd0fe8 dispatches +0x7e0.
                    implementation = struct.unpack("<Q", objects.read(table + 0x7E0, 8))[0]
                    if not all(0 <= value - objects.base < 0x7000000 for value in (table, implementation)):
                        raise ValueError("Player native target outside expected game image")
                    _, key, number, _ = objects.header(address)
                    native_targets.append({
                        **identity, "object_name": objects.name(key, number),
                        "vtable_rva": hex(table - objects.base),
                        "superentities_changed_impl_rva": hex(implementation - objects.base),
                    })
    if tasks is not None:
        for task in tasks:
            task["pending_players"] = [identities.get(address) for address in task.pop("pending_addresses")]
    if channels is not None:
        for channel in channels:
            channel["player"] = identities.get(channel.pop("player_address"))
    return results


def read_grid_lists(objects, address):
    cls, key, number, _ = objects.header(address)
    if objects.cls_name(cls) != "RaceManager":
        return None
    if objects.name(key, number).startswith("Default__") or not is_supported_map(objects.path(address)):
        return None
    result = {}
    # RVA 0x1b44b63 (grid type 0) and 0x1b44b1f (type 1) index these arrays.
    # Keep raw type numbers: the array sizes alone do not prove a valid spawn transform.
    for grid_type, offset in ((0, 0x160), (1, 0x170)):
        data, count, capacity = struct.unpack("<Qii", objects.read(address + offset, 16))
        if not 0 <= count <= capacity <= 2048 or (count and data < 0x10000):
            raise ValueError("Unexpected race grid array bounds")
        points = struct.unpack(f"<{count}Q", objects.read(data, count * 8)) if count else ()
        result[f"grid_type_{grid_type}"] = {"count": count, "non_null_points": sum(bool(p) for p in points)}
    return result


def read_player_channel(objects, address):
    if objects.cls_name(objects.header(address)[0]) != "ActorChannel":
        return None
    fields = objects.read(address + 0x28, 0x48)
    actor = struct.unpack_from("<Q", fields, 0x40)[0]
    if not actor or objects.cls_name(objects.header(actor)[0]) not in {"BDPlayerState", "RacePlayerState"}:
        return None
    channel_index = struct.unpack_from("<i", fields, 0xC)[0]
    reliable_count = struct.unpack_from("<i", fields, 0x24)[0]
    if not -1 <= channel_index < 65536 or not 0 <= reliable_count <= 65536:
        raise ValueError("Unexpected actor channel fields")
    # Shipping RVA 0x37b1c18 checks channel +0x4c against 255 for a non-closing bunch.
    return {"channel_index": channel_index, "outgoing_reliable_count": reliable_count,
            "player_address": actor}


def read_update_task(objects, address):
    cls, key, number, _ = objects.header(address)
    if objects.cls_name(cls) != "ServerTask_UpdatePlayerSuperEntities":
        return None
    if objects.name(key, number).startswith("Default__") or not is_supported_map(objects.path(address)):
        return None
    # RVA 0x1a44749 copies the submitted player list into +0x90.
    # This is an observed outstanding list, not proof that the task is executing now.
    data, count, capacity = struct.unpack("<Qii", objects.read(address + 0x90, 16))
    if not 0 <= count <= capacity <= 256:
        raise ValueError("Unexpected update task player list")
    pending = struct.unpack(f"<{count}Q", objects.read(data, count * 8)) if count else ()
    return {"pending_count": count, "pending_addresses": pending}


def read_create_task(objects, address):
    cls, key, number, _ = objects.header(address)
    if objects.cls_name(cls) != "ServerTask_CreatePlayerSuperEntityActors":
        return None
    if objects.name(key, number).startswith("Default__") or not is_supported_map(objects.path(address)):
        return None
    # RVA 0x1a4dbf0 removes acknowledged entity types from this TMap<int, TArray<byte>>.
    # Sparse allocation bits must be checked: freed entries contain unrelated storage.
    fields = objects.read(address + 0x98, 0x50)
    data, count, capacity = struct.unpack_from("<Qii", fields)
    bits_heap, bit_count, bit_capacity = struct.unpack_from("<Qii", fields, 0x20)
    if not 0 <= count <= capacity <= 256 or not count == bit_count <= bit_capacity <= 4096:
        raise ValueError("Unexpected creation task map bounds")
    bits_size = ((bit_count + 31) // 32) * 4
    if not bits_heap and bits_size > 16:
        raise ValueError("Creation task bitmap exceeds inline storage")
    bits = objects.read(bits_heap, bits_size) if bits_heap and bits_size else fields[0x10:0x10 + bits_size]
    pending = []
    for index in range(count):
        if not bits[index // 8] & (1 << (index % 8)):
            continue
        entry = objects.read(data + index * 0x20, 0x20)
        player_id = struct.unpack_from("<i", entry)[0]
        types_data, types_count, types_capacity = struct.unpack_from("<Qii", entry, 8)
        if not 0 <= types_count <= types_capacity <= 256:
            raise ValueError("Unexpected creation task type list bounds")
        types = list(objects.read(types_data, types_count)) if types_count else []
        if any(value not in (0, 1, 2, 3) for value in types):
            raise ValueError("Unexpected creation task entity type")
        pending.append({"race_player_id": player_id, "waiting_entity_types": types})
    return {"building_actors": bool(objects.read(address + 0x90, 1)[0]),
            "pending_players": pending}


def read_player(objects, address):
    cls, key, number, _ = objects.header(address)
    if objects.cls_name(cls) not in {"BDPlayerState", "RacePlayerState"}:
        return None
    if objects.name(key, number).startswith("Default__") or not is_supported_map(objects.path(address)):
        return None
    fields = objects.read(address + 0x838, 0x7C)
    entities = {}
    for slot, name in enumerate(SLOTS):
        entity = struct.unpack_from("<Q", fields, slot * 8)[0]
        data = {
            "selected": bool(struct.unpack_from("<Q", fields, 0x4C + slot * 8)[0]),
            "configuration_index": struct.unpack_from("<i", fields, 0x6C + slot * 4)[0],
            "entity_exists": bool(entity),
        }
        if entity:
            cls, *_ = objects.header(entity)
            if objects.cls_name(cls).startswith("BDSuperEntity"):
                internal = objects.read(entity + 0x3D0, 0x129)
                data["internal_root_field_set"] = any(internal[:8])
                data["internal_update_byte"] = internal[-1]
        entities[name] = data
    return entities


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("--output", type=Path, help="New JSONL file; never overwrite prior evidence")
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--include-tasks", action="store_true", help="Include outstanding entity update lists in JSONL")
    parser.add_argument("--include-channels", action="store_true", help="Include player actor channel reliable queue counts")
    parser.add_argument("--include-grids", action="store_true", help="Include race manager spawn array counts")
    parser.add_argument("--include-native-targets", action="store_true", help="Resolve player initialization virtual function RVAs; read only")
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between completed samples")
    args = parser.parse_args()
    if args.samples < 1 or args.interval < 0 or (
        (args.samples > 1 or args.include_tasks or args.include_channels or args.include_grids or args.include_native_targets) and not args.output
    ):
        parser.error("Use --output for multiple samples; samples >= 1 and interval >= 0 required")
    handle = kernel.OpenProcess(0x1010, False, args.pid)
    if not handle:
        raise reader["c"].WinError(reader["c"].get_last_error())
    try:
        base = module_base(args.pid)
        if not args.output:
            print(json.dumps(snapshot(Objects(handle, base)), indent=2))
            return
        identity = process_identity(handle, args.pid)
        with args.output.open("x", encoding="utf-8") as stream:
            for index in range(args.samples):
                started = datetime.now(timezone.utc).isoformat()
                # Refresh caches on every sample; destroyed UE classes may reuse addresses.
                tasks = [] if args.include_tasks else None
                channels = [] if args.include_channels else None
                grids = [] if args.include_grids else None
                native_targets = [] if args.include_native_targets else None
                create_tasks = [] if args.include_tasks else None
                players = snapshot(Objects(handle, base), tasks, channels, grids, native_targets, create_tasks)
                record = {
                    "schema_version": 1,
                    "process": identity,
                    "build_offsets": "10203351",
                    "started_utc": started,
                    "finished_utc": datetime.now(timezone.utc).isoformat(),
                    "players": players,
                }
                if tasks is not None:
                    record["update_tasks"] = tasks
                    record["create_tasks"] = create_tasks
                if channels is not None:
                    record["player_channels"] = channels
                if grids is not None:
                    record["race_grids"] = grids
                if native_targets is not None:
                    record["player_native_targets"] = native_targets
                stream.write(json.dumps(record) + "\n")
                stream.flush()
                print(f"Sample {index + 1}/{args.samples}: {len(players)} player(s)", file=sys.stderr, flush=True)
                if index + 1 < args.samples:
                    time.sleep(args.interval)
    finally:
        kernel.CloseHandle(handle)


if __name__ == "__main__":
    main()
