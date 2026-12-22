"""Target clock adapter for ReSil's existing pyUVM monitor and scoreboard."""

import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge, Timer
from pyuvm import test, uvm_driver, uvm_test

from targets.mil_std_1553b.tests.manchester_codec.codec_bench import CodecMonitor, CodecScoreboard


class ArincDriver(uvm_driver):
    async def replay(self, dut, vectors):
        dut.clk.value = 0
        for inputs in vectors:
            for signal, value in inputs.items():
                getattr(dut, signal).value = value
            await Timer(500, unit="ns")
            dut.clk.value = 1
            await Timer(500, unit="ns")
            dut.clk.value = 0


class ArincMonitor(CodecMonitor):
    async def observe(self, dut, count, pins):
        for cycle in range(count):
            await RisingEdge(dut.clk)
            await ReadOnly()
            self.samples.write((cycle, {pin: int(getattr(dut, pin).value) for pin in pins}))


@test()
class ArincReplay(uvm_test):
    def build_phase(self):
        self.driver = ArincDriver("driver", self)
        self.monitor = ArincMonitor("monitor", self)
        self.scoreboard = CodecScoreboard("scoreboard", self)

    def connect_phase(self):
        self.monitor.samples.connect(self.scoreboard.analysis_export)

    async def run_phase(self):
        self.raise_objection()
        try:
            stimulus = json.loads(Path(os.environ["RESIL_SIM_INPUT"]).read_text(encoding="utf-8"))
            vectors = stimulus["vectors"]
            self.scoreboard.vectors = vectors
            self.scoreboard.reference = stimulus.get("reference")
            dut = cocotb.top
            monitor = cocotb.start_soon(self.monitor.observe(dut, len(vectors), stimulus["outputs"]))
            await self.driver.replay(dut, vectors)
            await monitor
            if self.scoreboard.reference is None:
                result = {"observed": self.scoreboard.observed}
            else:
                result = {"compared": self.scoreboard.compared, "matched": self.scoreboard.matched,
                          "mismatches": self.scoreboard.mismatches}
            Path(os.environ["RESIL_SIM_RESULT"]).write_text(json.dumps(result), encoding="utf-8")
        finally:
            self.drop_objection()
