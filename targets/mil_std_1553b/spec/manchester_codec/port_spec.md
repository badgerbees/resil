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
- The first sample of a transmitted bit is the edge that accepts `tx_valid`. A new request is accepted only when the transmitter is idle, including the first edge after the previous bit ends. Requests during a bit are ignored. Idle output is low.
- In this block-level digital model, the receiver acquires on a high sample after idle or reset. The first bit of an aligned receive stream must start high. Subsequent bits are contiguous 48-cycle cells. The receiver samples both half-bit centers, pulses `rx_valid` on the last edge for opposite samples, and retains the last `rx_bit` until another valid bit or reset. Equal samples drop alignment. To reacquire after the stream ends, allow one full idle cell or reset.
- The 1.5-bit sync half-pulse is 72 clocks at 48 MHz. Sync generation, sync detection, and frame alignment belong to the framing block. This codec contract covers aligned digital bit cells.
- Fixture rows are sparse edge indices. Omitted `rx_manch` at a listed cycle is idle `0`. Other inputs hold their last value until explicitly changed. Between listed cycles, all driven inputs hold and the clock continues to run. The fixture expectations apply to listed edges only.
- `fixtures/pass_case.json` constrains the reference trace. `fixtures/fail_case.json` is a comparator fixture with deliberate expectation differences. Actual RTL mismatch detection uses `tests/manchester_codec/candidates/broken_candidate.sv`.
