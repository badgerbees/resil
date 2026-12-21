# manchester_codec - Public Port Spec (v1.0)

Target: `mil_std_1553b` (3.3 V digital boundary)
Scope: Protocol-model agreement (MIL-STD-1553B Manchester II timing)
Oracle ref: `targets/mil_std_1553b/oracle/manchester_codec/` (rev `v1.0`)

## Clock, Reset, and Sampling
- Clock (`clk`): 48 MHz (48x oversample for 1 Mbps bit rate -> 24 cycles per half-bit, 48 cycles per full bit).
- Reset (`rst_n`): active-low, synchronous. Clears pending valid outputs, internal counters, and returns FSM to idle.
- Sampling edge: `posedge clk` (all inputs driven before rising edge, outputs sampled after rising edge).

## Ports
| Signal | Width | Dir | Notes |
| --- | --- | --- | --- |
| clk | 1 | in | 48 MHz clock |
| rst_n | 1 | in | Active-low sync reset |
| tx_valid | 1 | in | High when `tx_bit` is valid to encode |
| tx_bit | 1 | in | Input bit (Manchester II) |
| tx_manch | 1 | out | Encoded serial output (1: H->L, 0: L->H) |
| rx_manch | 1 | in | Serial Manchester II input |
| rx_valid | 1 | out | High when `rx_bit` output is valid |
| rx_bit | 1 | out | Decoded output bit |

## Timing Notes
- When `rst_n == 0` at `posedge clk`, outputs go idle/0 and phase counters reset to 0.
- Full bit is 48 cycles (1.0 us): cycles 0-23 first half-bit, cycles 24-47 second half-bit.
- Fixtures (`fixtures/pass_case.json` and `fixtures/fail_case.json`) follow this sampling contract.