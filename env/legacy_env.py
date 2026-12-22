"""Offline environment and JSON CLI for the trusted RTL verifier."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from env.verifier import FAMILIES, SPEC, capture_reference, verify


class LegacyEnv:
    def reset(self):
        return {
            "target": "mil_std_1553b", "subblock": "manchester_codec",
            "port_spec": (SPEC / "port_spec.md").read_text(encoding="utf-8"),
            "coverage": (SPEC / "coverage.yml").read_text(encoding="utf-8"),
        }

    def step(self, sv_code):
        """Evaluate a candidate with top module manchester_codec."""
        with TemporaryDirectory(prefix="resil-rtl-") as tmp:
            candidate = Path(tmp) / "manchester_codec.sv"
            candidate.write_text(sv_code, encoding="utf-8")
            result = verify(candidate)
        observation = {"trace_diff": result["trace_diff"], "error_hash": result["error_hash"]}
        return observation, result["reward"], result["status"] == "pass", result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--candidate", type=Path, help="Candidate file named after its top module")
    action.add_argument("--capture-reference", action="store_true", help="Export the trusted reference's sampled outputs")
    parser.add_argument("--reference-trace", type=Path, help="Grade using a previously captured trace")
    parser.add_argument("--source", action="append", type=Path, default=[], help="Additional public RTL source")
    parser.add_argument("--fixture", action="append", type=Path, default=[], help="Additional passing replay fixture")
    parser.add_argument("--family", choices=FAMILIES, default="ice40", help="Yosys synthesis family")
    args = parser.parse_args()
    try:
        if args.capture_reference:
            print(json.dumps(capture_reference(args.fixture), separators=(",", ":")))
            return 0
        reference = None
        if args.reference_trace is not None:
            reference = json.loads(args.reference_trace.read_text(encoding="utf-8"))
            if not isinstance(reference, list):
                parser.error("Reference trace must be a JSON array of samples")
        result = verify(args.candidate, sources=args.source, extra_fixtures=args.fixture,
                        family=args.family, reference=reference)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(result["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
