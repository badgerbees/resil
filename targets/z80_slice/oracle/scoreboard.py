"""Trusted test harness used for both the oracle and candidate compilations."""

import json
import os
from pathlib import Path

import cocotb
from pyuvm import test, uvm_test

from targets.arinc_429.tests.bench import ArincDriver
from targets.mil_std_1553b.tests.manchester_codec.codec_bench import CodecMonitor, CodecScoreboard


@test()
class Z80PinReplay(uvm_test):
    def build_phase(self):
        self.driver = ArincDriver("driver", self)
        self.monitor = CodecMonitor("monitor", self)
        self.scoreboard = CodecScoreboard("scoreboard", self)

    def connect_phase(self):
        self.monitor.samples.connect(self.scoreboard.analysis_export)

    async def run_phase(self):
        self.raise_objection()
        try:
            config = json.loads(Path(os.environ["RESIL_SIM_INPUT"]).read_text())
            self.scoreboard.vectors = config["vectors"]
            self.scoreboard.reference = config["reference"]
            dut = cocotb.top
            monitor = cocotb.start_soon(self.monitor.observe(dut, len(config["vectors"]), config["outputs"]))
            await self.driver.replay(dut, config["vectors"])
            await monitor
            if config["reference"] is None:
                result = {"observed": self.scoreboard.observed}
            else:
                result = {"compared": self.scoreboard.compared, "matched": self.scoreboard.matched,
                          "mismatches": self.scoreboard.mismatches}
            Path(os.environ["RESIL_SIM_RESULT"]).write_text(json.dumps(result))
        finally:
            self.drop_objection()
