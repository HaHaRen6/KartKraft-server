// Isolated process only. One-shot bootstrap experiment, not a production server.
const game = Process.getModuleByName('project_k-Win64-Shipping.exe');
const base = game.base;
let fixedCommandLine = null;
if (CONFIG.command_line) {
    fixedCommandLine = Memory.allocUtf16String(CONFIG.command_line);
    const kernelBase = Process.findModuleByName('kernelbase.dll');
    const kernel32 = Process.findModuleByName('kernel32.dll');
    const getCmdLineW = (kernelBase && kernelBase.findExportByName('GetCommandLineW')) ||
        (kernel32 && kernel32.findExportByName('GetCommandLineW'));
    if (!getCmdLineW) throw new Error('GetCommandLineW export unavailable');
    Interceptor.attach(getCmdLineW, {
        onLeave(retval) {
            retval.replace(fixedCommandLine);
        }
    });
}
for (const [rva, expected] of CONFIG.signatures) {
    const actual = Array.from(new Uint8Array(base.add(rva).readByteArray(expected.length)));
    if (actual.some((b, i) => b !== expected[i])) throw new Error('Build signature mismatch');
}
let done = false;
const hook = Interceptor.attach(base.add(0x3872e41), {
    onEnter() {
        if (done) return;
        done = true;
        try {
            if (this.threadId !== base.add(0x6a9f278).readU32()) throw new Error('Not game thread');
            const gi = this.context.rsi;
            const context = gi.add(0x30).readPointer();
            if (context.isNull() || !context.add(0x218).readPointer().equals(gi))
                throw new Error('World-context owner mismatch');
            const classVtable = gi.readPointer();
            if (classVtable.compare(base) < 0 || classVtable.compare(base.add(game.size)) >= 0)
                throw new Error('Game instance vtable outside game');
            const client = base.add(0x6a9f224);
            const dedicated = context.add(0x24c);
            const localPlayersCount = gi.add(0x40).readS32();
            if (client.readU8() !== 1 || dedicated.readU8() !== 0 || localPlayersCount !== 0)
                throw new Error('Unexpected bootstrap state');
            send({event:'validated', apply:CONFIG.apply, local_players:localPlayersCount,
                  game_thread:this.threadId, game_instance:gi.toString(), context:context.toString()});
            if (CONFIG.apply) {
                dedicated.writeU8(1);
                client.writeU8(0);
                send({event:'bootstrap_applied', run_as_dedicated:dedicated.readU8(), is_client:client.readU8()});
            }
        } catch (error) {
            send({event:'refused', error:String(error)});
        } finally {
            hook.detach();
            send({event:'hook_detached'});
        }
    }
});
send({event:'armed', apply:CONFIG.apply});
if (CONFIG.warm_audio_cache) {
    let warmed = false;
    const warmHook = Interceptor.attach(base.add(0x1997e40), {
        onEnter(args) {
            if (warmed) return;
            warmed = true;
            try {
                if (this.threadId !== base.add(0x6a9f278).readU32()) throw new Error('Not game thread');
                const gi = args[0].add(0x28).readPointer();
                if (gi.isNull() || gi.add(0x30).readPointer().add(0x24c).readU8() !== (CONFIG.apply ? 1 : 0) || base.add(0x6a9f224).readU8() !== (CONFIG.apply ? 0 : 1))
                    throw new Error('Unexpected process mode before map travel');
                const text = Memory.allocUtf16String('Windows');
                const string = Memory.alloc(16);
                string.writePointer(text);
                string.add(8).writeS32(8);
                string.add(12).writeS32(8);
                const checkPlatform = new NativeFunction(base.add(0x15b4730), 'bool', ['pointer']);
                const before = base.add(0x6a25bf0).readPointer();
                const supported = checkPlatform(string);
                const after = base.add(0x6a25bf0).readPointer();
                send({event:'audio_platform_cache_warmed', before:before.toString(), after:after.toString(), supported});
            } catch (error) {
                send({event:'audio_cache_refused', error:String(error)});
            } finally {
                warmHook.detach();
            }
        }
    });
}

if (CONFIG.repair_register_task) {
    const names = new Map();
    function fname(at) {
        const key = at.readU32(), number = at.add(4).readU32();
        if (!names.has(key)) {
            const block = key >>> 16, offset = key & 65535;
            if (block >= 8192) throw new Error('FName block outside bounds');
            const entry = base.add(0x6aefa10 + block * 8).readPointer().add(offset * 2);
            const header = entry.readU16(), length = header >>> 6;
            if (length < 1 || length > 512) throw new Error('FName length outside bounds');
            names.set(key, (header & 1) ? entry.add(2).readUtf16String(length) : entry.add(2).readUtf8String(length));
        }
        return names.get(key) + (number ? '_' + (number - 1) : '');
    }
    const objectName = obj => fname(obj.add(0x18));
    const kind = field => fname(field.add(8).readPointer());
    if (CONFIG.track_package) {
        const mapHook = Interceptor.attach(base.add(0x1968bb0), {
            onEnter() {
                try {
                    if (this.threadId !== base.add(0x6a9f278).readU32() || base.add(0x6a9f224).readU8() !== 0)
                        throw new Error('Map override requires dedicated game thread');
                    const oldName = Memory.alloc(8);
                    oldName.writePointer(this.context.rdx);
                    const before = fname(oldName);
                    if (!['AMSP_Parent', '/Game/KartKraft/Maps/AMSP/AMSP_Parent'].includes(before))
                        throw new Error('Unexpected default map: ' + before);
                    const target = CONFIG.track_package;
                    if (!/^\/Game\/KartKraft\/Maps\/[A-Za-z0-9_]+\/[A-Za-z0-9_]+$/.test(target))
                        throw new Error('Invalid catalog map path');
                    const name = Memory.alloc(8), text = Memory.allocUtf8String(target);
                    const makeName = new NativeFunction(base.add(0x1dfbee0), 'pointer', ['pointer','pointer','uint32']);
                    makeName(name, text, 1);
                    if (fname(name) !== target) throw new Error('Target map name postcheck failed');
                    this.context.rdx = name.readPointer();
                    send({event:'native_map_selected', before, after:target});
                } catch (error) { send({event:'map_selection_refused', error:String(error)}); }
                mapHook.detach();
            }
        });
    }
    // Borrow a verified DataTableRowHandle only for the native copy operation.
    // Restore the original TArray header on return; never transfer Frida allocation ownership.
    function findObjects(name, clsName) {
        const t=base.add(0x6b2c470), chunks=t.readPointer(), count=t.add(20).readS32(), found=[];
        if (count<1 || count>1000000) throw new Error('Invalid object table');
        for(let ci=0;ci<Math.ceil(count/65536);ci++) {
            const chunk=chunks.add(ci*8).readPointer();
            for(let i=0,n=Math.min(65536,count-ci*65536);i<n;i++) {
                const obj=chunk.add(i*24).readPointer();
                if(obj.isNull() || (obj.add(8).readU32() & (0x10|0x400|0x1000|0x2000))) continue;
                if((name===null || objectName(obj)===name) && objectName(obj.add(0x10).readPointer())===clsName) found.push(obj);
            }
        }
        return found;
    }
    function uniqueObject(name, clsName) {
        const found = findObjects(name, clsName);
        if(found.length!==1) throw new Error('Object not unique: '+name+'/'+clsName);
        return found[0];
    }
    function taskContext(task, expected) {
        if(Process.getCurrentThreadId()!==base.add(0x6a9f278).readU32() || base.add(0x6a9f224).readU8()!==0 ||
           objectName(task.add(0x10).readPointer())!==expected) throw new Error('Unexpected native task context');
    }
    const vehicleRow=CONFIG.vehicle_row;
    Interceptor.attach(base.add(0x1a3e600), {
        onEnter(args) {
            try {
                taskContext(args[0], 'ServerTask_SetAllowedVehicleClasses');
                const slot=args[1].add(0xd0), oldNum=slot.add(8).readS32(), oldCap=slot.add(12).readS32();
                if(oldNum<0 || oldNum>oldCap || oldCap>32) throw new Error('Invalid task array');
                let handle=ptr(0), count=0;
                if(CONFIG.vehicle_class!=='Any') {
                    const table=uniqueObject('Categories','DataTable');
                    if(objectName(table.add(0x20).readPointer())!=='/Game/Categories/Categories') throw new Error('Wrong categories package');
                    const map=table.add(0x30), data=map.readPointer(), n=map.add(8).readS32(), cap=map.add(12).readS32();
                    if(n<1 || n>cap || cap>4096 || map.add(0x28).readS32()!==n) throw new Error('Invalid category row map');
                    let bits=map.add(0x20).readPointer(); if(bits.isNull()) bits=map.add(0x10);
                    const matches=[];
                    for(let i=0;i<n;i++) {
                        if(!(bits.add(i>>>3).readU8() & (1<<(i&7)))) continue;
                        const e=data.add(i*24);
                        if(fname(e)===vehicleRow) matches.push(e);
                    }
                    if(matches.length!==1) throw new Error('Vehicle category row unavailable');
                    const entry=matches[0], row=entry.add(8).readPointer();
                    const expected='/Game/Categories/CategoriesByGroup/VehicleClass/'+CONFIG.vehicle_class+'.'+CONFIG.vehicle_class;
                    if(fname(row.add(24))!==expected) throw new Error('Vehicle category asset mismatch');
                    handle=Memory.alloc(16); handle.writePointer(table); handle.add(8).writeByteArray(entry.readByteArray(8)); count=1;
                }
                this.slot=slot; this.original=slot.readByteArray(16); this.keep=handle;
                slot.writePointer(handle); slot.add(8).writeS32(count); slot.add(12).writeS32(count);
            } catch(error) {send({event:'vehicle_selection_refused', error:String(error)});}
        },
        onLeave() {
            if(!this.slot) return;
            this.slot.writeByteArray(this.original);
            try {
                const state=uniqueObject(null,'RaceGameState'), session=field(state.add(0x10).readPointer(),'SessionConfig');
                if(kind(session)!=='StructProperty') throw new Error('Unexpected session config layout');
                const p=field(session.add(0x78).readPointer(),'AllowedVehicleClasses');
                const a=atField(atField(state,session),p), n=a.add(8).readS32();
                if(kind(p)!=='ArrayProperty' || !a.equals(state.add(0x7f0))) throw new Error('Unexpected allowed-vehicle layout');
                const actual=n===1 ? fname(a.readPointer().add(8)) : null;
                if((CONFIG.vehicle_class==='Any' && n!==0) || (CONFIG.vehicle_class!=='Any' && (n!==1 || actual!==vehicleRow)))
                    throw new Error('Vehicle class postcheck failed');
                send({event:'vehicle_class_applied', vehicle_class:CONFIG.vehicle_class, count:n, row:actual});
            } catch(error) {send({event:'vehicle_selection_refused', error:String(error)});}
        }
    });
    function collisionProfile(vehicle) {
        const str = vehicle.add(0xe28), count = str.add(8).readS32(), capacity = str.add(12).readS32();
        if (count < 0 || count > capacity || capacity > 128 || (count && str.readPointer().isNull()))
            throw new Error('Unexpected vehicle collision profile string');
        return count > 1 ? str.readPointer().readUtf16String(count - 1) : '';
    }
    function syncRacingVehicleCollisions(state) {
        const roster = field(state.add(0x10).readPointer(), 'PlayerArray');
        const players = atField(state, roster), n = players.add(8).readS32(), cap = players.add(12).readS32();
        if (kind(roster) !== 'ArrayProperty' || !players.equals(state.add(0x238)) || n < 0 || n > cap || cap > 256)
            throw new Error('Unexpected player array in collision task');
        const data = players.readPointer(), setter = base.add(0x19b5a20);
        for (let i = 0; i < n; i++) {
            const player = data.add(i * Process.pointerSize).readPointer();
            if (player.isNull()) continue;
            const cls = player.add(0x10).readPointer();
            if (objectName(cls) !== 'RacePlayerState') continue;
            const raceState = field(cls, 'RaceMemberState');
            // State 6 is Racing. Pit and OutLap vehicles retain the original game rules.
            if (kind(raceState) !== 'EnumProperty' || !atField(player, raceState).equals(player.add(0x1824)))
                throw new Error('Unexpected race member state field');
            if (player.add(0x1824).readU8() !== 6) continue;
            const vehicle = player.add(0x838).readPointer();
            if (vehicle.isNull() || objectName(vehicle.add(0x10).readPointer()) !== 'BDSuperEntityVehicle') continue;
            const vehicleClass = vehicle.add(0x10).readPointer();
            const profile = field(vehicleClass, 'CollisionProfileName');
            const enabled = field(vehicleClass, 'bRemoteCollisionEnabled');
            if (kind(profile) !== 'StrProperty' || !atField(vehicle, profile).equals(vehicle.add(0xe28)) ||
                !(profile.add(0x40).readU32() & 0x20) || kind(enabled) !== 'BoolProperty' ||
                !atField(vehicle, enabled).equals(vehicle.add(0xd60)) || enabled.add(0x7b).readU8() !== 255 ||
                !vehicle.readPointer().add(0x7c0).readPointer().equals(setter))
                throw new Error('Unexpected vehicle collision fields or native setter');
            const before = collisionProfile(vehicle), wasEnabled = vehicle.add(0xd60).readU8();
            if (wasEnabled === 0) {
                new NativeFunction(setter, 'void', ['pointer', 'uint8'])(vehicle, 1);
                if (vehicle.add(0xd60).readU8() !== 1) throw new Error('Vehicle collision postcheck failed');
            }
            send({event:'racing_vehicle_collision', player_id:player.add(0x1038).readS32(),
                  enabled_before:!!wasEnabled, before, profile:collisionProfile(vehicle)});
        }
    }
    Interceptor.attach(base.add(0x1a3b480), {
        onEnter(args) {
            try {
                taskContext(args[0], 'ServerTask_EnableSuperEntityRemoteCollision');
                const before=args[1].readU8(); if(before>1) throw new Error('Invalid collision task boolean');
                this.slot=args[1]; this.before=before;
                // When enabled, retain the game's pit/grid ghosting rules.
                this.after=CONFIG.collisions==='off' ? 0 : before;
                this.slot.writeU8(this.after);
            } catch(error) {send({event:'collision_policy_refused',error:String(error)});}
        },
        onLeave() {
            if(!this.slot) return;
            this.slot.writeU8(this.before);
            try {
                const state=uniqueObject(null,'RaceGameState'), p=field(state.add(0x10).readPointer(),'bRemoteCollisionEnabled');
                if(kind(p)!=='BoolProperty') throw new Error('Unexpected collision field');
                const mask=p.add(0x7b).readU8(), offset=p.add(0x79).readU8();
                const actual=!!(atField(state,p).add(offset).readU8() & mask);
                if(actual!==!!this.after) throw new Error('Collision state postcheck failed');
                send({event:'collision_policy_applied', policy:CONFIG.collisions, native_value:!!this.before, effective:actual});
                if (actual) {
                    try { syncRacingVehicleCollisions(state); }
                    catch(error) { send({event:'racing_vehicle_collision_error', error:String(error)}); }
                }
            } catch(error) {send({event:'collision_policy_refused',error:String(error)});}
        }
    });
    send({event:'collision_policy_armed', policy:CONFIG.collisions});
    if (CONFIG.race_laps) {
        let preRaceReady = false;
        let sessionStarts = 0;
        const minimumDrivers = CONFIG.race_min_drivers, raceLaps = CONFIG.race_laps;
        const preRaceSeconds = minimumDrivers ? 0 : CONFIG.pre_race_seconds;
        // The runner stops after at most 20 minutes. Keep the native transition armed past that limit.
        const transitionSeconds = minimumDrivers ? 3600 : preRaceSeconds;
        let captureKey = null, transition = null, manualStart = false;
        const timerAddress = base.add(0x19b60b0);
        const timerCapture = minimumDrivers ? Interceptor.attach(timerAddress, {
            onEnter(args) {
                if (!captureKey) return;
                try {
                    if (this.threadId !== base.add(0x6a9f278).readU32() ||
                        !args[1].readPointer().equals(captureKey.readPointer()) ||
                        (args[3].toUInt32() & 0xff) !== 0 || args[0].isNull())
                        throw new Error('Unexpected native pre-race timer');
                    if (fname(captureKey) !== 'PreRace') throw new Error('Unexpected timer name');
                    transition = {manager:args[0], key:captureKey};
                } catch (error) {
                    send({event:'race_start_gate_refused', error:String(error)});
                }
            }
        }) : null;
        if (minimumDrivers) {
            const receiveStart = () => recv('start-race', () => {
                manualStart = true;
                receiveStart();
            });
            receiveStart();
        }

        function armRaceStart(state, cls) {
            if (!transition) throw new Error('Native pre-race timer was not captured');
            const roster = field(cls, 'RaceMembersRegistered'), playerArray = field(cls, 'PlayerArray');
            if (kind(roster) !== 'ArrayProperty' || !atField(state, roster).equals(state.add(0x948)) ||
                kind(playerArray) !== 'ArrayProperty' || !atField(state, playerArray).equals(state.add(0x238)))
                throw new Error('Unexpected pre-race roster layout');
            const level = state.add(0x20).readPointer();
            if (level.isNull() || objectName(level.add(0x10).readPointer()) !== 'Level')
                throw new Error('Unexpected pre-race game state outer');
            const owningWorld = field(level.add(0x10).readPointer(), 'OwningWorld');
            if (kind(owningWorld) !== 'ObjectProperty') throw new Error('Unexpected level world field');
            const world = atField(level, owningWorld).readPointer();
            if (world.isNull() || objectName(world.add(0x10).readPointer()) !== 'World')
                throw new Error('Unexpected pre-race world');
            const worldClass = world.add(0x10).readPointer();
            const authority = field(worldClass, 'AuthorityGameMode');
            const mode = atField(world, authority).readPointer();
            if (kind(authority) !== 'ObjectProperty' || mode.isNull() ||
                objectName(mode.add(0x10).readPointer()) !== 'RaceGameMode')
                throw new Error('Unexpected authoritative pre-race game mode');
            const owner = new NativeFunction(base.add(0x1a485c0), 'pointer', ['pointer'])(mode);
            if (owner.isNull() || !owner.add(0x580).readPointer().equals(transition.manager))
                throw new Error('Unexpected native timer manager for the pre-race game mode');
            const worldState = field(worldClass, 'GameState');
            if (kind(worldState) !== 'ObjectProperty' || !atField(world, worldState).readPointer().equals(state))
                throw new Error('Unexpected pre-race world game state');
            const registered = atField(state, roster), players = atField(state, playerArray);
            const setTimer = new NativeFunction(timerAddress, 'void', ['pointer','pointer','float','uint8']);
            let lastCount = 0, tick = 0, playerFields = null;

            function countOf(array) {
                const count = array.add(8).readS32(), capacity = array.add(12).readS32();
                if (count < 0 || count > capacity || capacity > 256 || (count && array.readPointer().isNull()))
                    throw new Error('Unexpected race roster size');
                return count;
            }
            function flag(player, prop) {
                return (atField(player, prop).add(prop.add(0x79).readU8()).readU8() & prop.add(0x7b).readU8()) !== 0;
            }
            function stagedDrivers() {
                const count = countOf(registered), ids = new Set(), staged = new Set();
                const keys = registered.readPointer(), states = players.readPointer(), playerCount = countOf(players);
                for (let i = 0; i < count; i++) ids.add(keys.add(i * 4).readS32());
                for (let i = 0; i < playerCount; i++) {
                    const player = states.add(i * 8).readPointer();
                    if (player.isNull() || (player.add(8).readU32() & (0x10|0x400|0x1000|0x2000))) continue;
                    const playerClass = player.add(0x10).readPointer();
                    if (objectName(playerClass) !== 'RacePlayerState') continue;
                    if (!playerFields) {
                        const id = field(playerClass, 'PlayerUniqueID'), phase = field(playerClass, 'RaceMemberState');
                        const bot = field(playerClass, 'bIsABot'), inactive = field(playerClass, 'bIsInactive');
                        if (kind(id) !== 'StructProperty' || id.add(0x3c).readS32() !== 4 ||
                            objectName(id.add(0x78).readPointer()) !== 'PlayerUniqueID' ||
                            !atField(player, id).equals(player.add(0x1038)) ||
                            kind(phase) !== 'EnumProperty' || !atField(player, phase).equals(player.add(0x1824)) ||
                            [bot, inactive].some(prop => kind(prop) !== 'BoolProperty' ||
                                prop.add(0x79).readU8() >= prop.add(0x78).readU8() || !prop.add(0x7b).readU8()))
                            throw new Error('Unexpected race player fields');
                        playerFields = {id, phase, bot, inactive};
                    }
                    const {id, phase, bot, inactive} = playerFields;
                    const key = atField(player, id).readS32();
                    // ERaceMemberState::PitGrid is 2 on the verified build.
                    if (key >= 0 && ids.has(key) && atField(player, phase).readU8() === 2 && !flag(player, bot) && !flag(player, inactive))
                        staged.add(key);
                }
                return staged.size;
            }
            const watch = Interceptor.attach(base.add(0x384f610), {
                onEnter() {
                    if (sessionStarts !== 1) { watch.detach(); return; }
                    if (++tick % 6 !== 0) return;
                    try {
                        if (this.threadId !== base.add(0x6a9f278).readU32() || base.add(0x6a9f224).readU8() !== 0 ||
                            !atField(level, owningWorld).readPointer().equals(world) ||
                            !atField(world, worldState).readPointer().equals(state) ||
                            !atField(world, authority).readPointer().equals(mode) ||
                            !owner.add(0x580).readPointer().equals(transition.manager) ||
                            (state.add(8).readU32() & (0x10|0x400|0x1000|0x2000)) || !state.add(0x10).readPointer().equals(cls))
                            throw new Error('Pre-race world or game-thread check failed');
                        const count = stagedDrivers(), requested = manualStart;
                        manualStart = false;
                        if (count !== lastCount) {
                            lastCount = count;
                            send({event:'race_start_waiting', count});
                        }
                        if (count >= minimumDrivers || (requested && count > 0)) {
                            setTimer(transition.manager, transition.key, 0.1, 0);
                            watch.detach();
                            send({event:'race_start_released', count, reason:requested ? 'manual' : 'threshold'});
                        } else if (requested) {
                            send({event:'race_start_ignored', count});
                        }
                    } catch (error) {
                        watch.detach();
                        send({event:'race_start_gate_refused', error:String(error)});
                    }
                }
            });
            send({event:'race_start_gate_armed', minimum:minimumDrivers, count:0, timer:'PreRace'});
        }

        Interceptor.attach(base.add(0x1a3e870), {
            onEnter(args) {
                if (preRaceReady || sessionStarts !== 0) return;
                try {
                    taskContext(args[0], 'ServerTask_SetGenericGameStateTimerWithOptionalWait');
                    const seconds = args[1].add(4), before = seconds.readFloat();
                    if (before !== 30) throw new Error('Unexpected stock OnlineRace countdown: ' + before);
                    if (minimumDrivers) {
                        captureKey = Memory.alloc(8);
                        captureKey.writePointer(args[1].add(0x1c).readPointer());
                    }
                    this.seconds = seconds;
                    seconds.writeFloat(transitionSeconds);
                } catch (error) {
                    send({event:'pre_race_timer_refused', error:String(error)});
                }
            },
            onLeave() {
                if (!this.seconds) return;
                this.seconds.writeFloat(30);
                captureKey = null;
                if (timerCapture) timerCapture.detach();
                preRaceReady = true;
            }
        });
        Interceptor.attach(base.add(0x1a42b30), {
            onEnter(args) {
                if (sessionStarts !== 0) return;
                try {
                    taskContext(args[0], 'ServerTask_SetSessionTimeLimit');
                    const seconds = args[1].add(4);
                    if (seconds.readFloat() !== 30) return;
                    this.seconds = seconds;
                    seconds.writeFloat(preRaceSeconds);
                } catch (error) {
                    send({event:'pre_race_display_refused', error:String(error)});
                }
            },
            onLeave() {
                if (this.seconds) this.seconds.writeFloat(30);
            }
        });
        Interceptor.attach(base.add(0x1a42fe0), {
            onEnter(args) {
                try {
                    taskContext(args[0], 'ServerTask_StartSessionTimer');
                    if (++sessionStarts > 2) return;
                    if (!preRaceReady) throw new Error('The OnlineRace countdown was not configured');
                    const state = uniqueObject(null, 'RaceGameState');
                    const cls = state.add(0x10).readPointer();
                    const indexProperty = field(cls, 'SessionIndex');
                    const index = atField(state, indexProperty);
                    if (kind(indexProperty) !== 'IntProperty' || !index.equals(state.add(0xa68)))
                        throw new Error('Unexpected race session index field');
                    const property = field(cls, 'SessionConfig');
                    if (kind(property) !== 'StructProperty') throw new Error('Unexpected session config');
                    const session = atField(state, property), struct = property.add(0x78).readPointer();
                    const finish = field(struct, 'FinishCondition'), laps = field(struct, 'LapLimit');
                    const time = field(struct, 'TimeLimit');
                    const finishValue = atField(session, finish), lapValue = atField(session, laps);
                    const timeValue = atField(session, time);
                    if (kind(finish) !== 'EnumProperty' || !finishValue.equals(state.add(0x7d8)) ||
                        kind(laps) !== 'UInt32Property' || !lapValue.equals(state.add(0x7dc)) ||
                        kind(time) !== 'FloatProperty' || !timeValue.equals(state.add(0x7e0)))
                        throw new Error('Unexpected session timing fields');
                    if (sessionStarts === 1) {
                        if (timeValue.readFloat() !== preRaceSeconds) throw new Error('Countdown readback failed');
                        const before = index.readS32();
                        if (before === -1) {
                            const resultsProperty = field(cls, 'SessionResults');
                            const results = atField(state, resultsProperty);
                            if (kind(resultsProperty) !== 'ArrayProperty' || !results.equals(state.add(0xaf8)) ||
                                results.add(8).readS32() !== 0)
                                throw new Error('Cannot initialize the race index with existing session results');
                            // The first race in the single-session OnlineRace uses result slot zero.
                            new NativeFunction(base.add(0x1ab5470), 'void', ['pointer','int'])(state, 0);
                        }
                        if (index.readS32() !== 0) throw new Error('Expected session index zero for the single race');
                        send({event:'race_session_index_configured', before, index:0});
                        if (minimumDrivers) armRaceStart(state, cls);
                        else send({event:'pre_race_countdown_confirmed', seconds:preRaceSeconds});
                        return;
                    }
                    if (index.readS32() !== 0) throw new Error('Race session index changed before the start');
                    if (finishValue.readU8() !== 0 || lapValue.readU32() !== 0 || timeValue.readFloat() !== 0)
                        throw new Error('Expected the stock zero-duration OnlineRace session');
                    // ERaceFinishCondition::Laps is 1 on the verified build.
                    new NativeFunction(base.add(0x1ab5490), 'void', ['pointer','uint32'])(state, raceLaps);
                    new NativeFunction(base.add(0x1ab5250), 'void', ['pointer','uint8'])(state, 1);
                    if (lapValue.readU32() !== raceLaps || finishValue.readU8() !== 1)
                        throw new Error('Race lap limit readback failed');
                    send({event:'race_lap_limit_configured', laps:raceLaps, finish:'laps'});
                } catch (error) {
                    send({event:'race_timing_refused', error:String(error)});
                }
            }
        });
    }
    if (CONFIG.practice_seconds) {
        let used = false;
        const timeHook = Interceptor.attach(base.add(0x1a42b30), {
            onEnter(args) {
                if (used) return;
                used = true;
                try {
                    if (this.threadId !== base.add(0x6a9f278).readU32() || base.add(0x6a9f224).readU8() !== 0 ||
                        objectName(args[0].add(0x10).readPointer()) !== 'ServerTask_SetSessionTimeLimit')
                        throw new Error('Unexpected session-time task context');
                    const slot = args[1].add(4), before = slot.readFloat();
                    if (before !== 120) throw new Error('Default practice time is not 120 seconds');
                    this.timeSlot = slot;
                    this.originalTime = before;
                    slot.writeFloat(CONFIG.practice_seconds);
                } catch (error) {
                    send({event:'practice_time_refused', error:String(error)});
                }
            },
            onLeave() {
                if (this.timeSlot) {
                    this.timeSlot.writeFloat(this.originalTime);
                    send({event:'practice_time_task_overridden', before:this.originalTime, seconds:CONFIG.practice_seconds});
                }
                timeHook.detach();
            }
        });
    }
    if (CONFIG.trace_grid) {
        let samples = 0;
        function gridMap(manager) {
            const map = manager.add(0xc0), data = map.readPointer();
            const num = map.add(8).readS32(), cap = map.add(12).readS32();
            const free = map.add(0x34).readS32(), nbits = map.add(0x28).readS32();
            if (num < 0 || num > cap || cap > 64 || free < 0 || free > num || nbits !== num)
                throw new Error('Unexpected grid-map layout');
            let bits = map.add(0x20).readPointer();
            if (bits.isNull()) bits = map.add(0x10);
            const entries = [];
            for (let i = 0; i < num; i++) {
                if (!(bits.add(i >>> 3).readU8() & (1 << (i & 7)))) continue;
                const e = data.add(i * 32), members = e.add(16).readS32();
                if (members < 0 || members > 256) throw new Error('Unexpected grid members');
                entries.push({type:e.readU8(), members});
            }
            return entries;
        }
        let additions = 0;
        const getIndex = new NativeFunction(base.add(0x1aa2ee0), 'int', ['pointer']);
        const getState = new NativeFunction(base.add(0x1b2b230), 'pointer', ['pointer']);
        const getPosition = new NativeFunction(base.add(0x1a6cf70), 'int', ['pointer', 'int']);
        const setGridPosition = new NativeFunction(base.add(0x1ab5070), 'void', ['pointer', 'int', 'int']);
        const setRacePosition = new NativeFunction(base.add(0x1ab5100), 'void', ['pointer', 'int', 'int']);

        function assignLateGrid(manager, player, iface) {
            const state = getState(manager);
            if (state.isNull() || objectName(state.add(0x10).readPointer()) !== 'RaceGameState')
                throw new Error('RaceGameState unavailable for a grid assignment');
            const cls = state.add(0x10).readPointer();
            const fields = [['RaceMembersRegistered', 0x948, 'ArrayProperty'],
                            ['PlayersGridPositions', 0x958, 'StructProperty'],
                            ['PlayersRacePositions', 0xa88, 'StructProperty']];
            for (const [name, offset, type] of fields) {
                const p = field(cls, name);
                if (kind(p) !== type || !atField(state, p).equals(state.add(offset)))
                    throw new Error('Unexpected layout for ' + name);
            }
            const data = state.add(0x948).readPointer(), count = state.add(0x950).readS32();
            const capacity = state.add(0x954).readS32(), id = player.add(0x1038).readS32();
            const points = manager.add(0x168).readS32();
            if (data.isNull() || count < 1 || count > capacity || capacity > 256 || points < 1 || points > 128)
                throw new Error('Invalid race roster or OutGrid spawn point count');
            const ids = Array.from({length:count}, (_, i) => data.add(i * 4).readS32());
            if (new Set(ids).size !== count || !ids.includes(id))
                throw new Error('Grid assignment requires a uniquely registered player');
            const grid = state.add(0x958), race = state.add(0xa88);
            const usedGrid = new Set(ids.filter(other => other !== id).map(other => getPosition(grid, other)));
            const usedRace = new Set(ids.filter(other => other !== id).map(other => getPosition(race, other)));
            const before = getIndex(iface);
            if (before !== -1 || getPosition(grid, id) !== before)
                throw new Error('Grid getter and authoritative state disagree');
            let slot = 0;
            while (usedGrid.has(slot)) slot++;
            if (slot >= points) throw new Error('No free OutGrid spawn point');
            let rank = getPosition(race, id);
            if (rank === -1) {
                rank = 0;
                while (usedRace.has(rank)) rank++;
                setRacePosition(state, id, rank);
            }
            // The two setters are also used by the game's native bulk grid assignment.
            // Updating only this player preserves positions already used on track.
            setGridPosition(state, id, slot);
            const after = getIndex(iface);
            if (after !== slot || getPosition(race, id) !== rank)
                throw new Error('Native grid assignment postcheck failed');
            send({event:'late_grid_native_assignment', player_id:id, before, after,
                  race_position:rank, spawn_points:points, valid:true, registered_players:count});
        }

        Interceptor.attach(base.add(0x1b2c580), {
            onEnter(args) {
                try {
                    const type = args[2].toInt32() & 255;
                    const trace = additions < 20;
                    if (!trace && !(CONFIG.repair_late_grid && type === 0)) return;
                    this.manager = args[0];
                    const obj = args[1].readPointer(), iface = args[1].add(8).readPointer();
                    const managerClass = objectName(args[0].add(0x10).readPointer());
                    if (trace) {
                        additions++;
                        this.gridEvent = {event:'grid_member_add', type, manager_class:managerClass,
                        member:obj.isNull() ? null : objectName(obj), interface:iface.toString(),
                        getter_rva:iface.isNull() ? null : iface.readPointer().add(0x1a8).readPointer().sub(base).toString(),
                        before:gridMap(args[0])};
                    }
                    if (CONFIG.repair_late_grid && type === 0) {
                        if (this.threadId !== base.add(0x6a9f278).readU32() || base.add(0x6a9f224).readU8() !== 0 ||
                            managerClass !== 'RaceManager' || obj.isNull() ||
                            objectName(obj.add(0x10).readPointer()) !== 'RacePlayerState' || !iface.equals(obj.add(0x1550)) ||
                            !iface.readPointer().add(0x1a8).readPointer().equals(base.add(0x1aa2ee0)))
                            throw new Error('Unexpected late-grid repair context');
                        if (getIndex(iface) === -1) assignLateGrid(this.manager, obj, iface);
                    }
                } catch (error) { send({event:'grid_add_trace_error', error:String(error)}); }
            },
            onLeave() {
                if (!this.gridEvent) return;
                try { this.gridEvent.after = gridMap(this.manager); }
                catch (error) { this.gridEvent.error = String(error); }
                send(this.gridEvent);
            }
        });
        Interceptor.attach(base.add(0x18ecf80), {
            onEnter(args) {
                if (samples >= 30) return;
                try {
                    const grid = args[0], input = args[2].toInt32();
                    const count = grid.add(0xa3d8).readS32(), capacity = grid.add(0xa3dc).readS32();
                    if (count < 0 || count > capacity || capacity > 4096) throw new Error('Grid point array bounds invalid');
                    const reverse = grid.add(0x241).readU8();
                    let index = count > 0 ? input % count : null;
                    if (index !== null && reverse === 1) index = count - index - 1;
                    const valid = index !== null && index >= 0 && index < count;
                    let point = null;
                    if (valid) point = grid.add(0xa3d0).readPointer().add(index * 8).readPointer().toString();
                    send({event:'grid_line_lookup', sample:++samples, grid:grid.toString(), input_index:input, count, capacity, reverse, effective_index:index, in_bounds:valid, point});
                } catch (error) {
                    send({event:'grid_trace_error', error:String(error)});
                }
            }
        });
    }
    function field(cls, name) {
        for (let level = 0; level < 20 && !cls.isNull(); level++, cls = cls.add(0x40).readPointer()) {
            let p = cls.add(0x50).readPointer();
            for (let i = 0; i < 512 && !p.isNull(); i++, p = p.add(0x20).readPointer()) {
                if (fname(p.add(0x28)) === name) return p;
            }
        }
        throw new Error('Missing reflected field ' + name);
    }
    function atField(obj, prop) {
        const offset = prop.add(0x4c).readS32();
        if (offset < 0 || offset > 65536) throw new Error('Field offset outside bounds');
        return obj.add(offset);
    }
    function oneStructElement(obj, cls, name) {
        const p = field(cls, name);
        if (kind(p) !== 'ArrayProperty') throw new Error('Expected task array');
        const a = atField(obj, p), data = a.readPointer();
        if (data.isNull() || a.add(8).readS32() !== 1 || a.add(12).readS32() < 1 || a.add(12).readS32() > 8)
            throw new Error('Expected exactly one task option');
        const inner = p.add(0x78).readPointer();
        if (kind(inner) !== 'StructProperty') throw new Error('Expected task struct');
        return {obj:data, cls:inner.add(0x78).readPointer()};
    }
    function configureRemotePrediction(state) {
        const cls = state.add(0x10).readPointer();
        const fields = [
            ['Method', 0xb2c, 0x1ab53d0, 0],
            ['SubMode', 0xb34, 0x1ab53e0, 1],
            ['CrossOverMode', 0xb30, 0x1ab53c0, 2],
        ];
        const settings = fields.map(([name, offset, setter, value]) => {
            const prop = field(cls, 'GameStateMultiplayerSettings_RemotePrediction' + name);
            const address = atField(state, prop);
            // FProperty::PropertyFlags includes CPF_Net for settings replicated to stock clients.
            if (kind(prop) !== 'IntProperty' || !address.equals(state.add(offset)) || !(prop.add(0x40).readU32() & 0x20))
                throw new Error('Unexpected replicated prediction setting: ' + name);
            return {name, address, before:address.readS32(), setter, value};
        });
        for (const {address, setter, value} of settings) {
            new NativeFunction(base.add(setter), 'void', ['pointer', 'int'])(state, value);
            if (address.readS32() !== value) throw new Error('Prediction setting postcheck failed');
        }
        send({event:'remote_prediction_configured', settings:settings.map(({name,before,value}) => ({name,before,value}))});
    }
    let ticks = 0;
    let taskRepaired = false;
    const taskHook = Interceptor.attach(base.add(0x384f610), {
        onEnter() {
            if (++ticks % 30 !== 0) return;
            try {
                if (this.threadId !== base.add(0x6a9f278).readU32() || base.add(0x6a9f224).readU8() !== 0)
                    throw new Error('Task repair requires the dedicated game thread');
                if (!taskRepaired) {
                    const cls = base.add(0x6a43728).readPointer();
                    if (cls.isNull()) {
                        if (ticks >= 2700) throw new Error('Native registration task class unavailable');
                        return;
                    }
                    if (objectName(cls) !== 'ServerTask_RegisterRaceMember' || objectName(cls.add(0x10).readPointer()) !== 'Class')
                        throw new Error('Unexpected native registration class');
                    const found = findObjects('Task_RegisterRaceMembers', 'TaskListSegmentDataAsset');
                    if (!found.length && ticks < 2700) return;
                    if (found.length !== 1) throw new Error('Registration task asset not unique or unavailable');
                    let t = oneStructElement(found[0], found[0].add(0x10).readPointer(), 'Tasks');
                    t = oneStructElement(t.obj, t.cls, 'TaskOptions');
                    const taskProp = field(t.cls, 'Task');
                    if (kind(taskProp) !== 'StructProperty') throw new Error('Expected task definition');
                    const task = atField(t.obj, taskProp), taskClass = taskProp.add(0x78).readPointer();
                    const p = field(taskClass, 'TaskClass');
                    if (kind(p) !== 'ClassProperty') throw new Error('Expected task class reference');
                    const slot = atField(task, p);
                    if (!slot.readPointer().isNull()) throw new Error('Refusing to overwrite an existing task class');
                    slot.writePointer(cls);
                    if (!slot.readPointer().equals(cls)) throw new Error('Task reference postcheck failed');
                    send({event:'registration_task_reference_restored', asset:'Task_RegisterRaceMembers', class_name:objectName(cls), slot:slot.toString()});
                    taskRepaired = true;
                }
                if (CONFIG.enable_remote_prediction) {
                    const states = findObjects(null, 'RaceGameState');
                    if (states.length !== 1) {
                        if (ticks >= 2700) throw new Error('RaceGameState not unique or unavailable (' + states.length + ')');
                        return;
                    }
                    configureRemotePrediction(states[0]);
                }
                taskHook.detach();
            } catch (error) {
                send({event: taskRepaired ? 'remote_prediction_refused' : 'registration_task_repair_refused', error:String(error)});
                taskHook.detach();
            }
        }
    });
}
