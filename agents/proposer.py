"""Turn previous RTL and compact verifier evidence into the dynamic repair request."""

import json
import re


def repair_request(plan, previous_code=None, result=None):
    if result is None:
        return f"Implement the initial candidate.\nPlanning notes (advisory only):\n{plan}"
    evidence = {name: gate for name, gate in result["gates"].items() if gate["status"] in ("fail", "error")}
    if result.get("validation_error"):
        evidence["candidate_validation"] = result["validation_error"]
    return (
        "Repair the candidate using only the deterministic evidence below. Return the complete source.\n"
        f"Previous candidate:\n{previous_code}\n\n"
        f"Gate results:\n{json.dumps(evidence, sort_keys=True)}\n"
        f"Compact diff:\n{result.get('trace_diff') or '(none)'}"
    )


def candidate_source(response):
    source = response.strip()
    fenced = re.fullmatch(r"```(?:systemverilog|sv|verilog)?\s*\n(.*?)\n```", source, re.DOTALL | re.IGNORECASE)
    if fenced:
        source = fenced[1].strip()
    # Disallow foreign/file access and tool overrides in this single-file RTL interface.
    code = re.sub(r"//[^\n]*|/\*.*?\*/", " ", source, flags=re.DOTALL)
    forbidden = re.search(r'[`"\\]|\b(?:import|export|bind|initial|final)\b', code)
    system_names = set(re.findall(r"\$[A-Za-z_][\w$]*", code))
    directive = re.search(r"\b(?:verilator|synopsys|synthesis|pragma)\s+(?:lint|translate|public|coverage)\w*",
                          source, re.IGNORECASE)
    if forbidden or system_names - {"$bits", "$clog2", "$signed", "$unsigned"} or directive:
        raise ValueError("Candidate must use self-contained synthesizable RTL without external or simulator directives")
    return source + "\n"
