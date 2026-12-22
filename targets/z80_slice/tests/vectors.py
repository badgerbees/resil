"""Seeded pin stimuli with independent result checkpoints."""

import random


def alu():
    def pins(op, lhs, rhs, carry_in=0, rst_n=1):
        return dict(op=op, lhs=lhs, rhs=rhs, carry_in=carry_in, rst_n=rst_n)

    directed = (
        (0, 0x7f, 1, 1, 0x80, 0x94),
        (1, 0xff, 0, 1, 0, 0x51),
        (2, 0x80, 1, 1, 0x7f, 0x16),
        (3, 0, 0xff, 1, 0, 0x53),
        (4, 0xf0, 0x0f, 1, 0, 0x54),
        (5, 0xf0, 0, 1, 0xf0, 0x84),
        (6, 0x80, 1, 1, 0x81, 0x84),
        (7, 0x10, 0x20, 1, 0xf0, 0x83),
    )
    vectors = [pins(0, 255, 1, rst_n=0)]
    checks = {0: {"result": 0, "flags": 0}}
    for op, lhs, rhs, carry, result, flags in directed:
        checks[len(vectors)] = {"result": result, "flags": flags}
        vectors.append(pins(op, lhs, rhs, carry))
    rng = random.Random(0x5a80)
    corners = (0, 1, 0x0f, 0x10, 0x7f, 0x80, 0xfe, 0xff)
    vectors.extend(pins(op, a, b, c) for op in range(8) for a in corners for b in corners for c in (0, 1))
    vectors.extend(pins(rng.randrange(8), rng.randrange(256), rng.randrange(256), rng.randrange(2))
                   for _ in range(2048))
    checks[len(vectors)] = {"result": 0, "flags": 0}
    vectors.append(pins(7, 0, 1, rst_n=0))
    return vectors, checks, ("add", "adc", "sub", "sbc", "and", "xor", "or", "cp", "reset")


def regs():
    vectors, checks = [], {}
    model = [0] * 8

    def drive(rst_n=1, write_en=0, write_sel=0, write_data=0, read_sel=0, pair_sel=0):
        if not rst_n:
            model[:] = [0] * 8
        elif write_en:
            model[write_sel] = write_data
        pair = model[2 * pair_sel] * 256 + model[2 * pair_sel + 1] if pair_sel < 3 else 0
        checks[len(vectors)] = dict(read_data=model[read_sel], pair_data=pair, accumulator=model[7], flags=model[6])
        vectors.append(dict(rst_n=rst_n, write_en=write_en, write_sel=write_sel,
                            write_data=write_data, read_sel=read_sel, pair_sel=pair_sel))

    drive(rst_n=0, write_en=1, write_data=255)
    for index in range(8):
        drive(write_en=1, write_sel=index, write_data=index * 31 + 5, read_sel=index, pair_sel=index % 4)
    for pair in range(4):
        for index in range(8):
            drive(write_sel=index, write_data=255, read_sel=index, pair_sel=pair)
    rng = random.Random(80)
    for cycle in range(500):
        drive(cycle % 127 != 0, rng.randrange(2), rng.randrange(8), rng.randrange(256),
              rng.randrange(8), rng.randrange(4))
    drive(rst_n=0, write_en=1, write_sel=7, pair_sel=2, write_data=255)
    return vectors, checks, ("all_registers", "all_pairs", "write_disabled", "reset_clears")


def decoder():
    opcodes = list(range(256))
    random.Random(80).shuffle(opcodes)
    vectors = [{"rst_n": 0, "opcode": 0xc3}]
    vectors.extend({"rst_n": 1, "opcode": opcode} for opcode in opcodes)
    vectors.append({"rst_n": 0, "opcode": 0x7f})
    expected = {
        0x00: (1, 1, 0, 0, 0), 0x0e: (3, 2, 1, 0, 0), 0x47: (2, 1, 0, 7, 0),
        0x84: (4, 1, 7, 4, 0), 0x90: (4, 1, 7, 0, 2), 0xbf: (4, 1, 7, 7, 7),
        0xc3: (5, 3, 0, 0, 0), 0x76: (0, 0, 0, 0, 0), 0x88: (0, 0, 0, 0, 0),
        0x7e: (0, 0, 0, 0, 0), 0x36: (0, 0, 0, 0, 0), 0xa6: (0, 0, 0, 0, 0),
    }
    names = ("kind", "length", "dst_sel", "src_sel", "alu_op")
    checks = {opcodes.index(opcode) + 1: dict(zip(names, values)) for opcode, values in expected.items()}
    checks[0] = checks[len(vectors) - 1] = dict.fromkeys(names, 0)
    return vectors, checks, ("all_opcodes", "reset_clears")


REPLAYS = {"z80_alu": alu, "z80_regs": regs, "z80_decoder": decoder}
