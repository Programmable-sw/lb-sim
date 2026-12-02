"""Synthetic independent axis collectives, encoded with ASTRA's Chakra schema."""
import argparse
import csv
import itertools
import json
import os
from pathlib import Path
import sys

AXES = ('dp', 'pp', 'tp')


def build_groups(dp, pp, tp):
    dimensions = (dp, pp, tp)
    if any(type(n) is not int or n <= 0 for n in dimensions):
        raise ValueError('dp, pp and tp must be positive integers')
    size = dp * pp * tp
    if size > 64:
        raise ValueError('dp * pp * tp must be at most 64')
    groups, rank_groups = {}, [{} for _ in range(size)]
    for axis_index, axis in enumerate(AXES):
        fixed = [i for i in range(3) if i != axis_index]
        for coordinates in itertools.product(*(range(dimensions[i]) for i in fixed)):
            members = []
            for varying in range(dimensions[axis_index]):
                position = [0, 0, 0]
                for i, value in zip(fixed, coordinates):
                    position[i] = value
                position[axis_index] = varying
                d, p, t = position
                members.append((d * pp + p) * tp + t)
            group_id = len(groups) + 1
            groups[str(group_id)] = members
            for rank in members:
                rank_groups[rank][axis] = group_id
    return groups, rank_groups


def generate(output, dp=4, pp=4, tp=4, pair_bytes=1048576):
    groups, rank_groups = build_groups(dp, pp, tp)
    if type(pair_bytes) is not int or pair_bytes <= 0:
        raise ValueError('pair_bytes must be a positive integer')
    from extern.graph_frontend.chakra.schema.protobuf.et_def_pb2 import GlobalMetadata, COMM_COLL_NODE, ALL_TO_ALL, AttributeProto, Node
    from extern.graph_frontend.chakra.src.third_party.utils.protolib import encodeMessage
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    for rank, memberships in enumerate(rank_groups):
        with (output / f'a2a.{rank}.et').open('wb') as stream:
            encodeMessage(stream, GlobalMetadata(version='0.0.4'))
            for node_id, axis in enumerate(AXES):
                group_id = memberships[axis]
                node = Node(id=node_id, name=f'synthetic-{axis}-all-to-all', type=COMM_COLL_NODE)
                node.attr.extend([
                    AttributeProto(name='is_cpu_op', bool_val=False),
                    AttributeProto(name='comm_type', int64_val=ALL_TO_ALL),
                    AttributeProto(name='comm_size', int64_val=len(groups[str(group_id)]) * pair_bytes),
                    AttributeProto(name='pg_name', string_val=str(group_id)),
                ])
                encodeMessage(stream, node)
    (output / 'communicator_groups.json').write_text(json.dumps(groups, indent=2) + '\n')
    with (output / 'RANK_GROUPS.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['rank', 'd', 'p', 't', *AXES])
        writer.writeheader()
        for rank, memberships in enumerate(rank_groups):
            writer.writerow(dict(rank=rank, d=rank // (pp * tp), p=(rank // tp) % pp,
                                 t=rank % tp, **memberships))
    messages = sum(len(members) * (len(members) - 1) for members in groups.values())
    manifest = dict(workload='synthetic-independent-axis-all-to-all', dp=dp, pp=pp, tp=tp,
                    ranks=len(rank_groups), rank_formula='(d * pp + p) * tp + t',
                    rounds=1, pair_bytes=pair_bytes, expected_messages=messages,
                    expected_bytes=messages * pair_bytes, groups=len(groups),
                    nodes_per_rank=3, axis_order=list(AXES), workload_prefix='a2a',
                    comm_groups='communicator_groups.json', dependency_edges=0,
                    ready_time_ns=0, training_semantics=False,
                    concurrency='Dependency-free at time zero; issue and transmission depend on ASTRA resources.')
    (output / 'WORKLOAD_MANIFEST.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--astra-root', type=Path, default=Path(os.environ.get('ASTRA_ROOT', os.environ.get('ASTRA_SIM_DIR', '/home/user/workspace/astra-sim'))))
    for axis in AXES:
        parser.add_argument('--' + axis, type=int, default=4)
    parser.add_argument('--pair-bytes', type=int, default=1048576)
    args = parser.parse_args()
    sys.path.insert(0, str(args.astra_root.resolve()))
    try:
        manifest = generate(args.output, args.dp, args.pp, args.tp, args.pair_bytes)
    except (ValueError, FileExistsError) as error:
        parser.error(str(error))
    print(json.dumps(manifest, sort_keys=True))


if __name__ == '__main__':
    main()
