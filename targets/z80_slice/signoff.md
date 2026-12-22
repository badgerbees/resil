# ReSil third-target sign-off

**PASS.** All three Z80 blocks cleared all five gates with both the baseline RTL and the blind live proposals. The integrated sequence passed with each RTL set.

| Target | Blocks checked | Gates passed | iCE40 LUT / FF | Live API cost |
| --- | --- | --- | --- | ---: |
| MIL-STD-1553B | Manchester codec, word framer/parity, register file, BC/RT FSM, integrated controller | 5/5 per unit in the controller benchmark | Codec 34 / 19, framer 14 / 0, registers 47 / 41, FSM 94 / 25, integrated top 342 / 178 | $0.01513 for the codec |
| ARINC 429 | TX, RX/parity | 5/5 per block, offline and live | Live TX 74 / 50, RX 186 / 86 | $0.03717 |
| Z80 slice | ALU, register bank, decoder | 5/5 per block, offline and live | Live ALU 62 / 13, registers 90 / 64, decoder 27 / 14 | $0.03499 |

The MIL results come from the controller benchmark and its earlier live codec run. The ARINC results come from the [second-target sign-off](../arinc_429/signoff.md). LUT/FF counts are per netlist. The MIL controller row includes its integrated top separately.

| Z80 block | Matching simulation cycles, offline and live | Branch coverage offline / live | Offline LUT / FF | Live proposals |
| --- | ---: | ---: | ---: | ---: |
| `z80_alu` | 3,082 / 3,082 | 96.49% / 97.65% | 86 / 13 | 1 |
| `z80_regs` | 542 / 542 | 100% / 100% | 90 / 64 | 2 |
| `z80_decoder` | 258 / 258 | 100% / 100% | 26 / 14 | 1 |

The shared five-gate flow used Verilator lint, cocotb/pyUVM scoring, line and branch coverage, SymbiYosys with Z3, and Yosys iCE40 mapping. Z80 formal used bounded port equivalence at depth six after a synchronous reset. Each block reached all three formal cover goals. A test ALU mutation slipped past replay and produced a one-cycle formal counterexample and a deterministic SHA-256 hash.

Live run `20261222T150239144847Z` used `gpt-6.2-sol` for all four proposals. The first register-bank proposal matched every simulation cycle, then failed formal elaboration because Yosys rejected a multidimensional packed declaration. The second proposal passed. The cost above includes both proposals.

The wrapper retired 11 instructions and checked PC, A, and F at each retirement. It also checked that compare preserved A, jump skipped the intervening load, an unsupported opcode trapped, and synchronous reset cleared the trap. The sign-off covers architectural behavior at the documented slice interface.
