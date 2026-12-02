"""Run using the pinned ASTRA Chakra Python environment."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, os.environ.get('ASTRA_ROOT', '/home/user/workspace/astra-sim'))


class GroupTests(unittest.TestCase):
    def generator(self):
        self.assertIsNotNone(importlib.util.find_spec('grouped_workload'),
                             'grouped workload generator is not implemented')
        import grouped_workload
        return grouped_workload

    def test_groups_partition_each_axis_and_rank_zero(self):
        groups, rank_groups = self.generator().build_groups(4, 4, 4)
        for axis, expected in [('tp', [0, 1, 2, 3]), ('pp', [0, 4, 8, 12]),
                               ('dp', [0, 16, 32, 48])]:
            self.assertEqual(groups[str(rank_groups[0][axis])], expected)
            ids = {r[axis] for r in rank_groups}
            self.assertEqual(len(ids), 16)
            self.assertEqual(sorted(v for i in ids for v in groups[str(i)]), list(range(64)))
        self.assertEqual(len(groups), 48)
        self.assertTrue(all(int(i) > 0 for i in groups))
        messages = [(src, dst) for members in groups.values()
                    for src in members for dst in members if src != dst]
        self.assertEqual(len(messages), 576)
        self.assertEqual(len(set(messages)), 576)

    def test_reject_invalid_dimensions(self):
        for dims in [(0, 4, 4), (-1, 4, 4), (4, 4, 5), (1.5, 2, 2), (True, 4, 4)]:
            with self.subTest(dims=dims), self.assertRaises(ValueError):
                self.generator().build_groups(*dims)

    def test_decode_actual_chakra_nodes_and_manifest(self):
        generator = self.generator()
        from extern.graph_frontend.chakra.schema.protobuf.et_def_pb2 import GlobalMetadata, Node, ALL_TO_ALL, COMM_COLL_NODE
        from extern.graph_frontend.chakra.src.third_party.utils.protolib import decodeMessage
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'workload'
            generator.generate(out)
            groups = json.loads((out / 'communicator_groups.json').read_text())
            manifest = json.loads((out / 'WORKLOAD_MANIFEST.json').read_text())
            self.assertEqual(manifest['expected_messages'], 576)
            self.assertEqual(manifest['expected_bytes'], 576 * 1048576)
            self.assertEqual(len(list(out.glob('*.et'))), 64)
            self.assertEqual(len((out / 'RANK_GROUPS.csv').read_text().splitlines()), 65)
            for rank in range(64):
                with (out / f'a2a.{rank}.et').open('rb') as stream:
                    metadata = GlobalMetadata()
                    self.assertTrue(decodeMessage(stream, metadata))
                    self.assertEqual(metadata.version, '0.0.4')
                    seen = []
                    for axis in ('dp', 'pp', 'tp'):
                        node = Node()
                        self.assertTrue(decodeMessage(stream, node))
                        attrs = {a.name: a for a in node.attr}
                        self.assertEqual(node.type, COMM_COLL_NODE)
                        self.assertEqual(attrs['comm_type'].int64_val, ALL_TO_ALL)
                        self.assertEqual(attrs['comm_size'].int64_val, 4 * 1048576)
                        self.assertEqual(attrs['pg_name'].WhichOneof('value'), 'string_val')
                        self.assertIn(rank, groups[attrs['pg_name'].string_val])
                        self.assertFalse(node.data_deps)
                        self.assertFalse(node.ctrl_deps)
                        seen.append(node.id)
                    self.assertEqual(len(set(seen)), 3)
                    self.assertFalse(decodeMessage(stream, Node()))
            with self.assertRaises(FileExistsError):
                generator.generate(out)


if __name__ == '__main__':
    unittest.main()
