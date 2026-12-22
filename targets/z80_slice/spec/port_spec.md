# Z80 execution slice v1.0

All three blocks use rising-edge sampling and synchronous active-low `rst_n`. Drive inputs before the edge and observe registered results after it. Reset dominates every update. This contract covers the instructions and flags below. [ZiLOG Z80 CPU User Manual](https://www.zilog.com/docs/z80/um0080.pdf)

## z80_alu

Sample `op`, `lhs`, `rhs`, and `carry_in` every edge. Register the eight-bit `result` and `flags`. Reset clears both outputs.

| op | Operation |
| --- | --- |
| 0 | ADD, lhs + rhs |
| 1 | ADC, lhs + rhs + carry_in |
| 2 | SUB, lhs − rhs |
| 3 | SBC, lhs − rhs − carry_in |
| 4 | AND |
| 5 | XOR |
| 6 | OR |
| 7 | CP, lhs − rhs for flags only. The result pin still exposes the subtraction value. |

All results wrap to eight bits. The flags byte is `{S,Z,0,H,0,PV,N,C}`. Bits 5 and 3 are reserved at zero in this slice. S is the result's sign and Z detects a zero result. ADD/ADC use carry out of bit 3 for H and carry out of bit 7 for C. SUB/SBC/CP use borrow out of bit 3 for H and unsigned borrow for C. Arithmetic PV is signed overflow, including carry-in for ADC/SBC. N is one for SUB/SBC/CP. Logic operations use even result parity for PV, set H only for AND, and clear N and C. Ignore carry_in on all operations except ADC and SBC.

## z80_regs

Selectors 0 through 7 address B, C, D, E, H, L, F, A in that order. F is accessible through the bank interface at selector 6. All eight registers clear on a reset edge. Each other edge writes exactly `write_data` to `write_sel` if `write_en` is high. The bank exposes combinational `read_data` at `read_sel` and `pair_data` at `pair_sel`. Pair selectors 0, 1, and 2 yield BC, DE, and HL with the first named register as the high byte. Selector 3 returns zero. `accumulator` and `flags` continuously show A and F. A successful write is visible immediately after its edge.

## z80_decoder

Sample `opcode` and register the control outputs each edge. `kind` determines the action. `length` is the instruction length in bytes. `dst_sel` and `src_sel` use the bank selectors above, and `alu_op` maps to the ALU operations. Every unused output field is zero. Reset and invalid opcodes clear every output.

| Opcode pattern | kind | length | dst_sel | src_sel | alu_op |
| --- | --- | --- | --- | --- | --- |
| 00 hex, NOP | 1 | 1 | 0 | 0 | 0 |
| 01dddsss binary, LD r,r′ | 2 | 1 | ddd | sss | 0 |
| 00ddd110 binary, LD r,n | 3 | 2 | ddd | 0 | 0 |
| 10ooosss binary, ALU A,r | 4 | 1 | 7 | sss | ooo |
| C3 hex, JP nn | 5 | 3 | 0 | 0 | 0 |

LD excludes register code 6 for either operand. ALU excludes source 6 and operation codes 1 and 3. The decoder subset therefore omits ADC/SBC opcodes while the standalone ALU supports both. All other opcodes, including HALT, prefixes and memory forms, are invalid. CP selects A as the nominal ALU destination. The wrapper leaves A unchanged for CP.

The integration harness supplies opcode and following bytes at the exposed PC. JP consumes its immediate in little-endian order. The wrapper retires the supported encodings and exposes A, F and PC. It models architectural results for a small instruction sequence with its own clocking, without external Z80 bus cycles or instruction timings.
