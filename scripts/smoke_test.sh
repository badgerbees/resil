#!/usr/bin/env bash
set -euo pipefail

work_dir=$(mktemp -d)
trap 'rm -rf -- "$work_dir"' EXIT
cd "$work_dir"

verilator --version
yosys -V
z3 --version
python -m pip check
python - <<'PY'
from importlib.metadata import version

for package in ("cocotb", "pyuvm"):
    print(f"{package} {version(package)}")
PY

cat > smoke.sv <<'SV'
module smoke (
    input  logic clk,
    input  logic a,
    input  logic b,
    output logic q
);
    always_ff @(posedge clk) q <= a ^ b;

`ifdef FORMAL
    logic past_valid = 1'b0;

    always @(posedge clk) begin
        past_valid <= 1'b1;
        if (past_valid) assert (q == $past(a ^ b));
        cover (past_valid && q);
    end
`endif
endmodule
SV

echo 'Checking Verilator lint and cocotb/pyuvm simulation'
verilator --lint-only -Wall --top-module smoke smoke.sv

cat > test_smoke.py <<'PY'
import cocotb
from cocotb.triggers import Timer
from pyuvm import test, uvm_test


@test()
class SmokeTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        try:
            dut = cocotb.top
            for a, b in ((0, 0), (0, 1), (1, 0), (1, 1)):
                dut.clk.value = 0
                dut.a.value = a
                dut.b.value = b
                await Timer(1, unit="ns")
                dut.clk.value = 1
                await Timer(1, unit="ns")
                assert int(dut.q.value) == a ^ b, f"Unexpected q for {a=}, {b=}"
        finally:
            self.drop_objection()
PY

cat > run_sim.py <<'PY'
from cocotb_tools.check_results import get_results
from cocotb_tools.runner import get_runner

runner = get_runner("verilator")
runner.build(
    sources=["smoke.sv"],
    hdl_toplevel="smoke",
    timescale=("1ns", "1ps"),
    build_args=["--coverage", "--trace-fst"],
    waves=True,
)
results = runner.test(
    hdl_toplevel="smoke",
    test_module="test_smoke",
    test_dir=".",
    test_args=["--trace-file", "smoke.fst"],
    waves=True,
)
tests, failures = get_results(results)
if tests != 1 or failures:
    raise SystemExit(f"Expected one passing test, got {tests} tests and {failures} failures")
PY

python run_sim.py
test -s smoke.fst
verilator_coverage --write-info smoke.info coverage.dat
test -s smoke.info

echo 'Checking SymbiYosys proof and cover with Z3'
cat > smoke.sby <<'SBY'
[tasks]
prove
cover

[options]
prove: mode prove
cover: mode cover
depth 4

[engines]
smtbmc z3

[script]
read -formal smoke.sv
prep -top smoke

[files]
smoke.sv
SBY

sby smoke.sby

echo 'Checking Yosys iCE40 synthesis'
yosys -Q -T -q -p '
    read_verilog -sv smoke.sv;
    synth_ice40 -top smoke -json smoke.json;
    check -assert;
    select -assert-count 1 t:SB_LUT4;
    select -assert-count 1 t:SB_DFF;
'
test -s smoke.json

echo 'ReSil toolchain smoke test passed.'
