"""List only KartKraft race-related UE objects for Steam build 10203351. Read only."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import re
import struct

k = c.WinDLL("kernel32", use_last_error=True)

class Module(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("module_id", w.DWORD), ("pid", w.DWORD),
        ("global_use", w.DWORD), ("process_use", w.DWORD),
        ("base", c.c_void_p), ("base_size", w.DWORD), ("handle", w.HMODULE),
        ("name", w.WCHAR * 256), ("path", w.WCHAR * 260),
    ]

k.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
k.OpenProcess.restype = w.HANDLE
k.CloseHandle.argtypes = (w.HANDLE,)
k.CreateToolhelp32Snapshot.argtypes = (w.DWORD, w.DWORD)
k.CreateToolhelp32Snapshot.restype = w.HANDLE
k.Module32FirstW.argtypes = (w.HANDLE, c.POINTER(Module))
k.Module32NextW.argtypes = k.Module32FirstW.argtypes
k.ReadProcessMemory.argtypes = (w.HANDLE, c.c_void_p, c.c_void_p, c.c_size_t, c.POINTER(c.c_size_t))

def module_base(pid):
    snap = k.CreateToolhelp32Snapshot(0x08, pid)
    if snap in (None, c.c_void_p(-1).value):
        raise c.WinError(c.get_last_error())
    try:
        entry = Module()
        entry.size = c.sizeof(entry)
        result = k.Module32FirstW(snap, c.byref(entry))
        while result:
            if entry.name.lower() == "project_k-win64-shipping.exe":
                if entry.base_size < 0x6b2c490:
                    raise ValueError("Game image does not match expected size")
                return entry.base
            result = k.Module32NextW(snap, c.byref(entry))
        raise ValueError("Shipping module not found")
    finally:
        k.CloseHandle(snap)

def ptr(data, offset=0):
    return struct.unpack_from("<Q", data, offset)[0]

class Objects:
    def __init__(self, handle, base):
        self.handle = handle
        self.base = base
        self.name_cache = {}
        self.class_cache = {}
        self.blocks = {}

    def read(self, address, size):
        if not 0x10000 <= address < 0x800000000000 or not 0 < size <= 0x180000:
            raise ValueError("Address or size outside expected range")
        buffer = c.create_string_buffer(size)
        count = c.c_size_t()
        if not k.ReadProcessMemory(self.handle, address, buffer, size, c.byref(count)) or count.value != size:
            raise c.WinError(c.get_last_error())
        return buffer.raw

    def name(self, key, number=0):
        if key not in self.name_cache:
            block, offset = key >> 16, key & 0xffff
            if block >= 8192:
                raise ValueError("Invalid FName block")
            if block not in self.blocks:
                self.blocks[block] = ptr(self.read(self.base + 0x6aefa10 + block * 8, 8))
            entry = self.blocks[block] + offset * 2
            head = struct.unpack("<H", self.read(entry, 2))[0]
            length, wide = head >> 6, head & 1
            if length > 512:
                raise ValueError("Invalid FName length")
            if not length:
                raise ValueError("Empty reflected name")
            raw = self.read(entry + 2, length * (2 if wide else 1))
            self.name_cache[key] = raw.decode("utf-16-le" if wide else "latin-1")
        name = self.name_cache[key]
        return name if not number else f"{name}_{number - 1}"

    def header(self, addr):
        data = self.read(addr + 0x10, 0x18)
        cls, name_id, number, outer = struct.unpack("<QIIQ", data)
        return cls, name_id, number, outer

    def cls_name(self, address):
        if address not in self.class_cache:
            _, key, number, _ = self.header(address)
            self.class_cache[address] = self.name(key, number)
        return self.class_cache[address]

    def path(self, address):
        parts = []
        for _ in range(8):
            if not address:
                break
            _, key, number, address = self.header(address)
            parts.append(self.name(key, number))
        return ".".join(reversed(parts))

    def soft_asset(self, address):
        for offset in (0x10, 0x8, 0):
            key, number = struct.unpack("<II", self.read(address + offset, 8))
            try:
                name = self.name(key, number)
            except (OSError, ValueError):
                continue
            if re.fullmatch(r"/Game/[A-Za-z0-9_./-]{1,220}", name):
                return name, offset
        return None

    def string_value(self, address):
        data, count, capacity = struct.unpack("<Qii", self.read(address, 16))
        if not 0 <= count <= capacity <= 65536 or count > 513:
            raise ValueError("Unexpected FString length")
        if not count:
            return ""
        raw = self.read(data, count * 2)
        if raw[-2:] != bytes(2):
            raise ValueError("Unterminated FString")
        return raw[:-2].decode("utf-16-le")

    def maps_game_mode_aliases(self, obj):
        data, count, capacity = struct.unpack("<Qii", self.read(obj + 0xe0, 16))
        if not 0 <= count <= capacity <= 64:
            raise ValueError("Unexpected game mode alias bounds")
        print(f"GameMapsSettings game mode alias count {count}")
        for index in range(count):
            entry = data + index * 0x28
            name = self.string_value(entry)
            if name.lower() not in ("lua", "lobby", "race"):
                continue
            key, number = struct.unpack("<II", self.read(entry + 0x10, 8))
            mode = self.name(key, number)
            if re.fullmatch(r"(?:None|/(?:Game|Script)/[A-Za-z0-9_./-]{1,220})", mode):
                print(f"GameMapsSettings alias {name}: {mode}")

    def maps_settings(self, obj):
        self.maps_game_mode_aliases(obj)
        key, number = struct.unpack("<II", self.read(obj + 0x70, 8))
        map_path = self.name(key, number)
        if re.fullmatch(r"(?:None|/Game/[A-Za-z_0-9./-]{1,220})", map_path):
            print(f"GameMapsSettings GameDefaultMap={map_path}")
        else:
            print("GameMapsSettings GameDefaultMap=<unexpected path>")
        options = self.string_value(obj + 0x28)
        if options in ("", "?Listen?GAME=Lobby"):
            print(f"GameMapsSettings LocalMapOptions={options!r}")
        else:
            print(f"GameMapsSettings LocalMapOptions chars={len(options)} listen={bool(re.search(r'(?i)(?:^|[?])listen(?:[?]|$)', options))}")

    def lobby_defaults(self, obj):
        key, number = struct.unpack("<II", self.read(obj + 0x608, 8))
        row = self.name(key, number)
        if re.fullmatch(r"[A-Za-z0-9_. -]{1,160}", row):
            print(f"  Lobby default RowName {row}")
        asset = self.soft_asset(obj + 0x610)
        if asset:
            print(f"  Lobby default DataTable {asset[0]} (soft path offset {asset[1]:#x})")

    def race_asset_variants(self, obj):
        data, count, capacity = struct.unpack("<Qii", self.read(obj + 0x30, 16))
        if not 0 <= count <= capacity <= 64:
            raise ValueError("Unexpected event variant array")
        print(f"OnlineRace variant count {count}")
        if not count:
            return
        variants = self.read(data, count * 0x88)
        for index in range(count):
            template = ptr(variants, index * 0x88)
            if not template:
                print(f"OnlineRace variant {index} template unset")
                continue
            template_class = self.cls_name(self.header(template)[0])
            if not template_class.endswith("GameEventTemplateDataAsset"):
                print(f"OnlineRace variant {index} unexpected template class")
                continue
            template_path = self.path(template)
            if not re.fullmatch(r"/Game/[A-Za-z0-9_./-]{1,220}", template_path):
                raise ValueError("Unexpected event template path")
            map_data = self.read(template + 0x30, 0x50)
            values, num, alloc = struct.unpack_from("<Qii", map_data)
            free_count = struct.unpack_from("<i", map_data, 0x34)[0]
            bit_count = struct.unpack_from("<i", map_data, 0x28)[0]
            if not 0 <= free_count <= num <= alloc <= 1024 or bit_count != num:
                raise ValueError("Unexpected variant template map")
            selected = {}
            if num:
                words = (num + 31) // 32
                allocated = ptr(map_data, 0x20)
                bits = self.read(allocated, words * 4) if allocated else map_data[0x10:0x20]
                if len(bits) < words * 4:
                    raise ValueError("Incomplete variant bitmap")
                cells = self.read(values, num * 32)
                for i in range(num):
                    if not (bits[i // 8] >> (i % 8) & 1):
                        continue
                    key, number, _, option_count, option_capacity = struct.unpack_from("<IIQii", cells, i * 32)
                    name = self.name(key, number)
                    if name in ("AIDifficulty", "AllowedLivePlacingsDataKeys", "AllowedVehicleClasses", "MaxDriverCount"):
                        selected[name] = option_count if 0 <= option_count <= option_capacity <= 1024 else "unknown"
            print(f"OnlineRace variant {index} template {template_path}; AIDifficulty present={('AIDifficulty' in selected)}")
            for name, count in sorted(selected.items()):
                print(f"  {name}: {count} parameter variants")

    def lobby_race_spec(self, obj):
        spec = self.read(obj + 0x638, 20)
        table, key, number, variant = struct.unpack("<QIIi", spec)
        row = self.name(key, number)
        if not re.fullmatch(r"[A-Za-z0-9_. -]{1,160}", row):
            raise ValueError("Unexpected lobby race row name")
        if not table:
            print(f"  Active lobby race RowName {row}, table unset")
            return
        if self.cls_name(self.header(table)[0]) != "DataTable":
            raise ValueError("Lobby race table is not a data-table object")
        table_path = self.path(table)
        if table_path != "/Game/Events/DataTables/GameEventsDataTable.GameEventsDataTable":
            print(f"  Active lobby race RowName {row}, different DataTable")
            return
        print(f"  Active lobby race RowName {row}, variant {variant}, DataTable validated")

    def event_aliases(self, obj):
        map_data = self.read(obj + 0x30, 0x50)
        values, count, capacity = struct.unpack_from("<Qii", map_data)
        free_count = struct.unpack_from("<i", map_data, 0x34)[0]
        allocated = ptr(map_data, 0x20)
        bit_count = struct.unpack_from("<i", map_data, 0x28)[0]
        if not 0 < count <= capacity <= 4096 or not 0 <= free_count <= count or bit_count != count:
            raise ValueError("Unexpected event alias table bounds")
        words = (count + 31) // 32
        mask = self.read(allocated, words * 4) if allocated else map_data[0x10:0x20]
        if len(mask) < words * 4:
            raise ValueError("Incomplete event alias bitmap")
        cells = self.read(values, count * 40)
        print(f"GameEventAliases mapped entries {count - free_count}")
        for i in range(count):
            if not (mask[i // 8] >> (i % 8) & 1):
                continue
            alias_key, alias_num, _, row_key, row_num, variant = struct.unpack_from("<IIQIIi", cells, i * 40)
            row = self.name(row_key, row_num)
            if row != "OnlineRace":
                continue
            alias = self.name(alias_key, alias_num)
            if re.fullmatch(r"[A-Za-z0-9_. -]{1,160}", alias) and -1 <= variant <= 1024:
                print(f"OnlineRace EventAlias {alias} (variant {variant})")

    def table_rows(self, obj):
        vtable = ptr(self.read(obj, 8))
        accessor = ptr(self.read(vtable + 0x288, 8))
        if not self.base < accessor < self.base + 0x4500000:
            raise ValueError("Unexpected data table accessor address")
        getter = self.read(accessor, 12)
        if getter.startswith(b"\x48\x8d\x41") and getter[4] == 0xc3:
            offset = getter[3]
        elif getter.startswith(b"\x48\x8d\x81") and getter[7] == 0xc3:
            offset = struct.unpack_from("<i", getter, 3)[0]
        else:
            print(f"  Row getter RVA {accessor - self.base:#x}, unresolved accessor")
            return
        if not 0x28 <= offset <= 0x90:
            raise ValueError("Unexpected data table map offset")
        row_map = self.read(obj + offset, 0x50)
        values, count, capacity = struct.unpack_from("<Qii", row_map)
        free_count = struct.unpack_from("<i", row_map, 0x34)[0]
        if not 0 <= free_count <= count <= capacity <= 4096:
            raise ValueError("Unexpected data table row counts")
        print(f"  Row map offset {offset:#x}; occupied {count-free_count}")
        if not count:
            return
        words = (count + 31) // 32
        # UE TBitArray uses four inline words by default, then a secondary allocation.
        allocated = ptr(row_map, 0x20)
        alloc_bits = struct.unpack_from("<i", row_map, 0x28)[0]
        if alloc_bits != count:
            raise ValueError(f"Unexpected sparse allocation bitmap length {alloc_bits}")
        bits = self.read(allocated, words * 4) if allocated else row_map[0x10:0x20]
        if len(bits) < words * 4:
            raise ValueError("Incomplete sparse allocation bitmap")
        rows = self.read(values, count * 24)
        active = []
        for i in range(count):
            if not (bits[i // 8] >> (i % 8) & 1):
                continue
            key, number, value = struct.unpack_from("<IIQ", rows, i * 24)
            if not value:
                raise ValueError("Unexpected null row")
            name = self.name(key, number)
            if re.fullmatch(r"[A-Za-z0-9_. -]{1,160}", name):
                active.append(name)
                if name in ("OnlineRace", "MainMenu", "7FB0BC814A8DAA7894AA8380253624F5"):
                    asset = self.soft_asset(value + 8)
                    if asset:
                        print(f"  Event asset {name} {asset[0]} (soft path offset {asset[1]:#x})")
                    else:
                        print(f"  Event asset {name} not resolved from reflected soft reference")
        if len(active) != count - free_count:
            raise ValueError("Inconsistent row count or row name")
        for name in active:
            print(f"  RowName {name}")

    def race_objects(self):
        chunk_ref, _, maximum, count, max_chunks, chunk_count = struct.unpack(
            "<QQiiii", self.read(self.base + 0x6b2c470, 32)
        )
        if not (0 < count <= min(maximum, 1000000) and 0 < chunk_count <= max_chunks <= 128):
            raise ValueError(f"Unexpected object layout ({maximum=}, {count=}, {max_chunks=}, {chunk_count=})")
        if self.name(0) != "None":
            raise ValueError("Unexpected FName pool")
        print(f"Validated UE object and name layouts; object count {count}")
        chunks = self.read(chunk_ref, chunk_count * 8)
        target = re.compile(r"(?i)race|lobby|event|session|onlinemainmenu|/amsp(?:/|$)")
        found = 0
        for i in range(chunk_count):
            n = min(65536, count - i * 65536)
            if n <= 0:
                break
            chunk = self.read(ptr(chunks, i * 8), n * 24)
            for off in range(0, len(chunk), 24):
                obj = ptr(chunk, off)
                if not obj:
                    continue
                try:
                    cls, key, number, _ = self.header(obj)
                    class_name = self.cls_name(cls)
                    if class_name == "GameMapsSettings":
                        object_name = self.name(key, number)
                        if object_name == "Default__GameMapsSettings":
                            print("GameMapsSettings Default__GameMapsSettings found")
                            try:
                                self.maps_settings(obj)
                            except (OSError, ValueError) as error:
                                print(f"GameMapsSettings values unavailable: {error}")
                    if class_name == "GameEventAliasesDataAsset" and self.name(key, number) == "GameEventAliases":
                        try:
                            self.event_aliases(obj)
                        except (OSError, ValueError) as error:
                            print(f"GameEventAliases unavailable: {error}")
                    if class_name == "BDGameInstance":
                        path = self.path(obj)
                        if path.startswith(("/Script/project_k.Default__BDGameInstance", "/Engine/Transient.")):
                            key_at_level, number_at_level = struct.unpack("<II", self.read(obj + 0x478, 8))
                            name_at_level = self.name(key_at_level, number_at_level)
                            if re.fullmatch(r"[A-Za-z0-9_./-]{1,220}", name_at_level):
                                print(f"  GameInstance LobbyLevelName {name_at_level}")
                    if not re.fullmatch(r"(?:DataTable|World|Package|Class|BlueprintGeneratedClass|[A-Za-z_]*(?:GameEventDataAsset|LobbyGameMode|RaceGameMode|MapManager|EventManager|ServerTask_CreateLobbyForPendingGameEvent|PlayerStateSequenceGroup|PlayerStateData)[A-Za-z_0-9]*)", class_name):
                        continue
                    name = self.name(key, number)
                    if not target.search(name) and not target.search(class_name):
                        continue
                    path = self.path(obj)
                    if not re.fullmatch(r"[A-Za-z0-9_./-]{1,250}", path):
                        continue
                    print(f"{class_name} {path}")
                    found += 1
                    if class_name == "GameEventDataAsset" and path == "/Game/Events/GameEvents/GameEvent_OnlineRace.GameEvent_OnlineRace":
                        try:
                            self.race_asset_variants(obj)
                        except (OSError, ValueError) as error:
                            print(f"OnlineRace variant check unavailable: {error}")
                    if class_name == "ServerTask_CreateLobbyForPendingGameEvent":
                        try:
                            vtable = ptr(self.read(obj, 8)) - self.base
                            slot = 0x5527728 - vtable
                            if 0 <= slot < 0x1000 and slot % 8 == 0:
                                slot_target = ptr(self.read(self.base + vtable + slot, 8)) - self.base
                                print(f"  Lobby task vtable RVA {vtable:#x}; candidate slot {slot:#x}, target RVA {slot_target:#x}")
                            else:
                                print(f"  Lobby task vtable RVA {vtable:#x}; candidate slot outside bound")
                        except (OSError, ValueError):
                            print("  Lobby task vtable unavailable")
                    if class_name == "LobbyGameMode" and path == "/Script/project_k.Default__LobbyGameMode":
                        try:
                            self.lobby_defaults(obj)
                        except (OSError, ValueError) as error:
                            print(f"  Lobby defaults not validated: {error}")
                    if class_name == "LobbyGameMode" and path.startswith("/Game/KartKraft/Maps/Void."):
                        try:
                            self.lobby_race_spec(obj)
                        except (OSError, ValueError) as error:
                            print(f"  Live lobby race spec unavailable: {error}")
                    if class_name == "DataTable" and path == "/Game/Events/DataTables/GameEventsDataTable.GameEventsDataTable":
                        try:
                            self.table_rows(obj)
                        except (OSError, ValueError) as error:
                            print(f"  Row map not validated: {error}")
                except (OSError, ValueError):
                    continue
        print(f"Matching objects: {found}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pid", type=int)
    args = parser.parse_args()
    handle = k.OpenProcess(0x1010, False, args.pid)
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        Objects(handle, module_base(args.pid)).race_objects()
    finally:
        k.CloseHandle(handle)

if __name__ == "__main__":
    main()
