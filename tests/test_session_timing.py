import struct
import unittest
from unittest.mock import Mock

from kartkraft_net_monitor import LAP_RECORD, Probe


class SessionTimingTests(unittest.TestCase):
    def setUp(self):
        self.memory = {}
        self.probe = object.__new__(Probe)
        self.probe.o = Mock(read=self.read)

    def read(self, address, size):
        data = self.memory[address]
        self.assertEqual(len(data), size)
        return data

    def test_completed_laps_use_native_best_and_ignore_lap_in_progress(self):
        self.memory[10] = struct.pack('<Qiii', 20, 4, 4, 1)
        self.memory[20] = b''.join((
            LAP_RECORD.pack(0, 0, 0, 0.0, 76.0, 76.0, 1, 40, 3, 3),
            LAP_RECORD.pack(51, 2, 2, 76.0, 145.25, 69.25, 1, 41, 3, 3),
            LAP_RECORD.pack(0, 0, 0, 145.25, 210.25, 65.0, 1, 42, 3, 3),
            LAP_RECORD.pack(0, 0, 0, 210.25, 0.0, 0.0, 0, 43, 1, 3),
        ))
        self.memory.update({40: b'\x01\x01\x01', 41: b'\x01\x01\x01', 42: b'\x01\x02\x01'})
        self.memory[51] = struct.pack('<2f',100,124)
        self.assertEqual(self.probe.driver_timing(10),
                         dict(laps=3,last_lap=65.0,last_lap_valid=False,best_lap=69.25,lap_details=[
                             dict(number=1,seconds=76.,valid=True,sectors=[]),
                             dict(number=2,seconds=69.25,valid=True,sectors=[24.,24.,21.25]),
                             dict(number=3,seconds=65.,valid=False,sectors=[]),
                         ]))

    def test_missing_validity_does_not_create_a_fastest_lap(self):
        self.memory[10] = struct.pack('<Qiii', 20, 1, 1, 0)
        self.memory[20] = LAP_RECORD.pack(0, 0, 0, 0.0, 60.0, 60.0, 1, 0, 0, 0)
        self.assertEqual(self.probe.driver_timing(10),
                         dict(laps=1,last_lap=60.0,last_lap_valid=None,best_lap=None,lap_details=[
                             dict(number=1,seconds=60.,valid=None,sectors=[]),
                         ]))

    def test_driver_rows_match_roster_by_game_id(self):
        self.probe.lap_roster = Mock(return_value={8: 120, 3: 144})
        self.probe.object_array = Mock(return_value=(1, 2, 3))
        self.probe.property_address = Mock(side_effect=lambda address, *_: address)
        self.probe.inspect = Mock()
        self.probe.inspect.properties.return_value = {
            'PlayerUniqueID': dict(kind='StructProperty',struct_name='PlayerUniqueID',offset=0x1038,size=4),
        }
        self.probe.o.header.return_value = (5,)
        self.probe.o.cls_name.return_value = 'RacePlayerState'
        self.probe.o.string_value.side_effect = ('Second','First','Waiting')
        for address, player_id in ((1, 3), (2, 8), (3, 12)):
            self.memory[address+0x1038] = struct.pack('<i',player_id)
        self.probe.driver_timing = Mock(side_effect=lambda address: {'laps': address//24})
        rows = self.probe.session_drivers(100, {'PlayersRaceLapsData': {}})
        self.assertEqual([(row['id'],row['name'],row['laps']) for row in rows],
                         [(3,'Second',6),(8,'First',5),(12,'Waiting',None)])

    def test_native_positions_convert_zero_based_rank_by_player_id(self):
        self.probe.inspect = Mock()
        self.probe.inspect.properties.return_value = {
            'PlayerUniqueIDs': dict(kind='ArrayProperty',offset=0,element_kind='StructProperty',
                                    element_name='PlayerUniqueID',element_size=4),
            'PlayerPositions': dict(kind='ArrayProperty',offset=16,element_kind='IntProperty',element_size=4),
        }
        self.memory[10+0xa88]=struct.pack('<QiiQii',20,3,4,30,3,4)
        self.memory[20]=struct.pack('<3i',6,9,11)
        self.memory[30]=struct.pack('<3i',1,0,-1)
        prop=dict(kind='StructProperty',struct_name='PlayersPositionData',offset=0xa88,size=112,struct_address=40)
        self.assertEqual(self.probe.race_positions(10,prop),{6:2,9:1,11:None})
