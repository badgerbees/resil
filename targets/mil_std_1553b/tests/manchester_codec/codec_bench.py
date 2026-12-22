"""Pin-only pyuvm test used for the independent reference and candidate simulations."""

import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge, Timer
from pyuvm import test, uvm_analysis_port, uvm_driver, uvm_monitor, uvm_subscriber, uvm_test

from env.cex_slicer import MAX_FAILING_CYCLES


class CodecDriver(uvm_driver):
    async def replay(self, dut, vectors):
        dut.clk.value = 0
        for cycle, inputs in enumerate(vectors):
            for signal, value in inputs.items():
                getattr(dut, signal).value = value
            # Distribute picosecond rounding across the 48 MHz clock periods.
            period = ((cycle + 1) * 1_000_000 // 48) - (cycle * 1_000_000 // 48)
            await Timer(period // 2, unit="ps")
            dut.clk.value = 1
            await Timer(period - period // 2, unit="ps")
            dut.clk.value = 0


class CodecMonitor(uvm_monitor):
    def build_phase(self):
        self.samples = uvm_analysis_port("samples", self)

    async def observe(self, dut, count, output_pins):
        for cycle in range(count):
            await RisingEdge(dut.clk)
            await ReadOnly()
            outputs = {pin: int(getattr(dut, pin).value) for pin in output_pins}
            self.samples.write((cycle, outputs))


class CodecScoreboard(uvm_subscriber):
    def build_phase(self):
        self.observed = []
        self.compared = 0
        self.matched = 0
        self.mismatches = []

    def write(self, sample):
        cycle, outputs = sample
        if self.reference is None:
            self.observed.append(outputs)
            return
        self.compared += 1
        expected = self.reference[cycle]
        different = [pin for pin, value in expected.items() if outputs[pin] != value]
        if not different:
            self.matched += 1
        elif len(self.mismatches) < MAX_FAILING_CYCLES:
            self.mismatches.append({
                "cycle": cycle,
                "inputs": self.vectors[cycle],
                "expected": {pin: expected[pin] for pin in different},
                "observed": {pin: outputs[pin] for pin in different},
            })


@test()
class CodecReplay(uvm_test):
    def build_phase(self):
        self.driver = CodecDriver("driver", self)
        self.monitor = CodecMonitor("monitor", self)
        self.scoreboard = CodecScoreboard("scoreboard", self)

    def connect_phase(self):
        self.monitor.samples.connect(self.scoreboard.analysis_export)

    async def run_phase(self):
        self.raise_objection()
        try:
            stimulus = json.loads(Path(os.environ["RESIL_SIM_INPUT"]).read_text())
            vectors = stimulus["vectors"]
            self.scoreboard.vectors = vectors
            self.scoreboard.reference = stimulus.get("reference")
            dut = cocotb.top
            output_pins = stimulus.get("outputs", ("tx_manch", "rx_valid", "rx_bit"))
            monitor = cocotb.start_soon(self.monitor.observe(dut, len(vectors), output_pins))
            await self.driver.replay(dut, vectors)
            await monitor
            if self.scoreboard.reference is None:
                result = {"observed": self.scoreboard.observed}
            else:
                result = {
                    "compared": self.scoreboard.compared,
                    "matched": self.scoreboard.matched,
                    "mismatches": self.scoreboard.mismatches,
                }
            Path(os.environ["RESIL_SIM_RESULT"]).write_text(json.dumps(result))
        finally:
            self.drop_objection()
