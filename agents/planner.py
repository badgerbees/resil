"""Build the static generation context from public artifacts and approved pin samples."""

import json


def build_prefix(port_spec, coverage, probe_samples):
    # Only expose the port names, widths and directions from the public table.
    # Timing beyond the clock/reset contract is represented by probe samples.
    ports = []
    for line in port_spec.splitlines():
        fields = [field.strip() for field in line.strip("|").split("|")]
        if len(fields) == 4 and fields[2] in ("in", "out"):
            ports.append(" | ".join(fields[:3]))
    if not ports:
        raise ValueError("Public port table has no recognized ports")
    interface = "\n".join(ports)
    return (
        "Reconstruct the observable codec behavior in synthesizable SystemVerilog. "
        "Use the supplied public evidence. An independent verifier determines all results. "
        "The top module must be named manchester_codec. Return only SystemVerilog. "
        "Use one self-contained source file, synchronous logic, and explicit widths. "
        "File I/O, DPI, compiler directives, and simulation-only constructs are outside the candidate contract.\n\n"
        f"PUBLIC PORT CONTRACT\n48 MHz clock, synchronous active-low reset. Sample after the rising edge.\n"
        f"Pin | Width | Direction\n{interface}\n\n"
        f"PUBLIC COVERAGE PLAN\n{coverage.strip()}\n\n"
        "APPROVED PIN SAMPLES — each row is a rising-edge observation. "
        "Within each scenario, omitted cycles hold the previous recorded levels.\n"
        f"{json.dumps(probe_samples, sort_keys=True, separators=(',', ':'))}"
    )
