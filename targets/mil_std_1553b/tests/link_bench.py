"""Exercise the four-block controller over its digital sync-qualified link."""

import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer
from pyuvm import test, uvm_test


@test()
class LinkedControllers(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        try:
            self.dut = cocotb.top
            self.cycle = 0
            evidence = {}
            for scenario in ("valid_transfer", "missing_rt", "bad_parity", "invalid_manchester", "valid_zero_payload",
                             "valid_other_address", "unsupported_command", "other_terminal"):
                evidence[scenario] = await self.exchange(scenario)
            Path(os.environ["RESIL_LINK_RESULT"]).write_text(json.dumps(evidence), encoding="utf-8")
        finally:
            self.drop_objection()

    async def tick(self):
        dut = self.dut
        dut.clk.value = 0
        await Timer(10416, unit="ps")
        dut.clk.value = 1
        await Timer(10417, unit="ps")
        self.cycle += 1

    async def write(self, role, address, value):
        dut = self.dut
        getattr(dut, f"{role}_write").value = 1
        getattr(dut, f"{role}_addr").value = address
        getattr(dut, f"{role}_wdata").value = value
        await self.tick()
        getattr(dut, f"{role}_write").value = 0

    async def exchange(self, scenario):
        dut = self.dut
        muted = scenario == "missing_rt"
        for name in ("bc_write", "rt_write", "bc_addr", "rt_addr", "bc_wdata", "rt_wdata", "corrupt_data"):
            getattr(dut, name).value = 0
        dut.mute_rt.value = int(muted)
        dut.rst_n.value = 0
        await self.tick()
        dut.rst_n.value = 1
        rt_address = 30 if scenario == "valid_other_address" else 5
        destination = 12 if scenario == "other_terminal" else rt_address
        command = (destination << 11) | (30 << 5 if scenario == "valid_other_address" else 1 << 5)
        command |= 2 if scenario == "unsupported_command" else 1
        payload = {"valid_zero_payload": 0, "valid_other_address": 0xFFFF}.get(scenario, 0xAC37)
        await self.write("bc", 0, 32 | rt_address)
        await self.write("rt", 0, rt_address)
        await self.write("bc", 1, command)
        await self.write("bc", 2, payload)
        await self.write("bc", 4, 1)
        dut.bc_addr.value = 3
        dut.rt_addr.value = 3

        parity_start = parity_mid = status_mid = timeout_at = None
        received, pin_samples = [], []
        for _ in range(4_100):
            await self.tick()
            if int(dut.bc_sync.value) and int(dut.bc_kind.value):
                parity_start = self.cycle + 840
            if int(dut.bc_mid.value) and int(dut.bc_kind.value):
                parity_mid = self.cycle
            if parity_start is not None and scenario == "bad_parity":
                dut.corrupt_data.value = int(0 <= self.cycle - parity_start < 48)
            if parity_mid is not None and scenario == "invalid_manchester":
                dut.corrupt_data.value = int(0 <= self.cycle - parity_mid < 23)
            if int(dut.rt_word_strobe.value):
                received.append(int(dut.rt_word.value))
            if not muted and int(dut.rt_sync.value):
                status_mid = self.cycle
            if int(dut.bc_events.value) & 2:
                timeout_at = self.cycle
            if parity_mid is not None and self.cycle >= parity_mid and self.cycle - parity_mid <= 720:
                pins = [int(dut.bc_line.value), 0 if muted else int(dut.rt_line.value),
                        0 if muted else int(dut.rt_sync.value)]
                if not pin_samples or pin_samples[-1][1:] != pins:
                    pin_samples.append([self.cycle - parity_mid, *pins])
            if int(dut.bc_rdata.value) & 7 and self.cycle - (parity_mid or self.cycle) > 1_280:
                break

        assert parity_mid is not None, "BC did not send the data word"
        bc_status, rt_status = int(dut.bc_rdata.value), int(dut.rt_rdata.value)
        if scenario.startswith("valid_"):
            assert received == [command, payload], received
            assert status_mid is not None and 192 <= status_mid - parity_mid <= 576, status_mid
            assert (bc_status, rt_status) == (1, 1), (bc_status, rt_status)
        elif scenario in ("missing_rt", "other_terminal"):
            assert timeout_at is not None and 672 <= timeout_at - parity_mid <= 673, timeout_at
            assert bc_status == 2 and status_mid is None, (bc_status, status_mid)
            if scenario == "other_terminal":
                assert rt_status == 0 and status_mid is None, (rt_status, status_mid)
        elif scenario in ("bad_parity", "invalid_manchester", "unsupported_command"):
            assert status_mid is None, f"RT responded in {scenario}"
            assert (bc_status, rt_status) == (2, 4), (bc_status, rt_status)
            if scenario == "bad_parity":
                assert received == [command, payload], received
        else:
            raise AssertionError(f"Unhandled scenario {scenario}")
        return {"received": received, "bc_status": bc_status, "rt_status": rt_status,
                "response_cycles": None if status_mid is None else status_mid - parity_mid,
                "timeout_cycles": None if timeout_at is None else timeout_at - parity_mid,
                "pins": pin_samples}
