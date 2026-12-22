# ARINC 429 digital protocol-model benchmark v1.0

This target models the 3.3 V digital side of a high-speed link. The two pins encode line states as `00` NULL, `10` HIGH, `01` LOW, and `11` invalid. The clock is 1 MHz, with ten rising edges per bit at 100 kbps. Each bit contains five samples of one active polarity and five NULL samples. The inter-word gap adds at least forty NULL samples after the last bit cell, in addition to that cell’s return-to-zero half. Reset is synchronous and active low. Drive inputs before `posedge clk` and sample outputs after it.

The host word uses `[7:0]` for the numeric label, `[9:8]` for SDI, `[28:10]` for data, `[30:29]` for SSM, and `[31]` for odd parity. Wire order is host bits `7,6,…,0,8,9,…,31`. This preserves the label’s MSB-first order and the remaining fields’ LSB-first order. [AIM’s ARINC 429 tutorial](https://www.aim-online.com/wp-content/uploads/2019/07/aim-tutorial-oview429-190712-u.pdf)

| Block | Input and output behavior |
| --- | --- |
| `arinc429_tx` | Accept `word_data` on an edge with `word_valid` and `word_ready`. The first active output is visible after that edge. Replace bit 31 with the bit needed for odd parity. Ready rises after the 40th additional NULL sample, so the earliest next acceptance is the following edge. Reset aborts a word, drives NULL, and returns the interface to ready. |
| `arinc429_rx_parity` | A correctly framed word pulses `word_valid` at the end of its final bit cell and updates `word_data` only when odd parity holds. Bad parity pulses `parity_err`. A sampled `11`, broken active/NULL timing, or premature word start asserts `line_err` and discards the partial word. Each invalid `11` sample asserts the flag. The next acquisition requires forty clean idle samples. Reset clears outputs and permits immediate first-word acquisition. |

The timing fixture uses synchronous ideal samples at the declared digital boundary. Real receiver tolerance, analog conversion, and physical qualification have separate acceptance criteria.
