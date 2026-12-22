"""Verify instruction retirement through the integrated decoder, register bank and ALU."""

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def program(dut):
    rom = {0: 0x3E, 1: 0x7F, 2: 0x06, 3: 0x01, 4: 0x80, 5: 0x48, 6: 0x91,
           7: 0xA0, 8: 0xA9, 9: 0xB0, 10: 0xB8, 11: 0xC3, 12: 0x10, 13: 0x00,
           14: 0x3E, 15: 0xFF, 16: 0x00, 17: 0x76}
    expected = [
        (2, 0x7F, 0x00),    # LD A, 7F
        (4, 0x7F, 0x00),    # LD B, 01
        (5, 0x80, 0x94),    # ADD A, B
        (6, 0x80, 0x94),    # LD C, B
        (7, 0x7F, 0x16),    # SUB C
        (8, 0x01, 0x10),    # AND B
        (9, 0x00, 0x44),    # XOR C
        (10, 0x01, 0x00),   # OR B
        (11, 0x01, 0x42),   # CP B
        (16, 0x01, 0x42),   # JP 0010 skips the next LD
        (17, 0x01, 0x42),   # NOP
    ]

    async def edge(address, rst_n=1):
        dut.clk.value = 0
        dut.rst_n.value = rst_n
        dut.opcode.value = rom.get(address, 0)
        dut.next_byte.value = rom.get(address + 1, 0)
        dut.following_byte.value = rom.get(address + 2, 0)
        await Timer(5, unit="ns")
        dut.clk.value = 1
        await Timer(5, unit="ns")

    await edge(0, rst_n=0)
    actual = []
    for _ in range(70):
        await edge(int(dut.pc.value))
        if int(dut.retired.value):
            actual.append((int(dut.pc.value), int(dut.accumulator.value), int(dut.flags.value)))
        if int(dut.illegal.value):
            break
    assert actual == expected
    assert int(dut.pc.value) == 17 and int(dut.illegal.value) == 1
    await edge(17, rst_n=0)
    assert all(int(getattr(dut, pin).value) == 0 for pin in ("pc", "accumulator", "flags", "retired", "illegal"))
