# ReSil target generalization sign-off

**Deterministic benchmark verdict** PASS

| MIL-STD-1553B · prior controller demo | ARINC 429 · new target |
| --- | --- |
| manchester_codec · **5/5** · 34 LUT / 19 FF | arinc429_tx · **5/5** · 79 LUT / 48 FF |
| word_framer_parity · **5/5** · 14 LUT / 0 FF | arinc429_rx_parity · **5/5** · 179 LUT / 84 FF |
| csr_regfile · **5/5** · 47 LUT / 41 FF | — |
| bc_rt_fsm · **5/5** · 94 LUT / 25 FF | — |
| mil_std_1553b_top · **5/5** · 342 LUT / 178 FF | — |
| $0.01513 for the original codec trial | $0.00 for the offline baseline suite |

The five gates are Verilator lint, cocotb/pyUVM scoreboard, coverage, SymbiYosys prove/cover, and Yosys iCE40 synthesis. ARINC TX and RX resource counts are for separate netlists. The MIL counts come from the preserved controller demo at `b70910d`, including its integrated single-word top.

- `arinc429_tx` · 2,901/2,901 cycles match · 99.49% branch coverage · 3 formal cover goals reached
- `arinc429_rx_parity` · 2,150/2,150 cycles match · 77.36% branch coverage · 3 formal cover goals reached

**ARINC live trial ledger** $0.03717

- `arinc429_tx` · pass · 2 proposal(s) · 5/5 gates on the final proposal · 74 LUT / 50 FF
- `arinc429_rx_parity` · pass · 1 proposal(s) · 5/5 gates on the final proposal · 186 LUT / 86 FF

**Scope** Protocol-model verification at the digital interface. FPGA timing, analog line validation, and physical board qualification are separate milestones.
