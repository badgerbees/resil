"""Draft public pin contracts from approved datasheet inputs."""

import hashlib
import json
import re
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener


Z80_MANUAL = "https://ax-h.com/emulating-the-gameboy-cpu-on-dot-net/UM0080.pdf"
CATALOG = {"z80": Z80_MANUAL, "z84c00": Z80_MANUAL}
LIMIT = 20 * 1024 * 1024
PIN = re.compile(r"^\s*(?:\d+[.)]?\s+)?([A-Za-z_]\w*)(?:\[(\d+):(\d+)\])?\s+"
                 r"(input/output|in/out|I/O|input|output)\b(?:\s+([1-9]\d*)\b)?", re.I)
DESCRIBED = re.compile(r"^([A-Z][A-Z0-9_]*)(?:[–—-]([A-Z][A-Z0-9_]*))?\.\s+"
                       r"[^()]{1,70}\((input/output|input|output)(?:,|\))")
EVIDENCE = {
    "Clock and reset": re.compile(r"reset|clock|posedge|negedge|rising edge|falling edge", re.I),
    "Protocol rules": re.compile(r"register|opcode|command|frame|protocol|read cycle|write cycle", re.I),
    "Timing bounds": re.compile(r"\b\d+(?:\.\d+)?\s*(?:n?s|[µμu]s|ms|MHz|kHz|Mbps|kbps)\b", re.I),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def slug(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name):
        raise ValueError("Use a lowercase target identifier, with letters, digits, and underscores")
    return name


def source(state, part, name):
    if bool(part) == bool(name):
        raise ValueError("Provide one catalog part number or one inbox filename")
    if name:
        if name != Path(name).name or ":" in name or Path(name).suffix.lower() not in (".txt", ".md", ".pdf"):
            raise ValueError("Use a PDF, MD, or TXT filename in the lab inbox")
        inbox = state / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        path = inbox / name
        if path.resolve().parent != inbox or path.is_symlink() or not path.is_file():
            raise ValueError("The source must be a regular file in the lab inbox")
        with path.open("rb") as stream:
            return stream.read(LIMIT + 1), name
    url = CATALOG.get(part.lower())
    if not url:
        raise ValueError("Part is outside the catalog. Drop its manufacturer's public datasheet in the lab inbox.")
    with build_opener(NoRedirect()).open(url, timeout=20) as response:
        return response.read(LIMIT + 1), url


def pages(raw):
    if len(raw) > LIMIT:
        raise ValueError("Datasheet exceeds the 20 MiB intake limit")
    if raw.startswith(b"%PDF"):
        import io
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ValueError("Install the intake PDF dependency with pip install -r openclaw_integration/requirements.txt") from None
        reader = PdfReader(io.BytesIO(raw))
        return [page.extract_text(extraction_mode="layout") or "" for page in reader.pages[:150]]
    return [raw.decode("utf-8-sig")]


def draft(state, target, part, name):
    target = slug(target)
    output = state / "drafts" / target / "spec"
    if output.exists():
        raise ValueError("A draft already exists for this target")
    raw, origin = source(state, part, name)
    if part and not raw.startswith(b"%PDF"):
        raise ValueError("The catalog source did not return a PDF")
    blocks = {"inputs": {}, "outputs": {}, "functional_bins": []}
    excerpts = {topic: [] for topic in EVIDENCE}
    locations = {}
    text_pages = pages(raw)
    if not any(page.strip() for page in text_pages):
        raise ValueError("No extractable text. OCR the datasheet before intake.")
    for page, contents in enumerate(text_pages, 1):
        for row in contents.splitlines():
            line = re.sub(r"\s+", " ", row).strip()[:240]
            if match := PIN.fullmatch(row.strip()):
                pin, hi, lo, direction, size = match.groups()
                width = abs(int(hi) - int(lo)) + 1 if hi else int(size or 1)
            elif match := DESCRIBED.match(line):
                pin, last, direction = match.groups()
                width = 1
                if last:
                    first_bit = re.fullmatch(r"([A-Z_]+)(\d+)", pin)
                    last_bit = re.fullmatch(r"([A-Z_]+)(\d+)", last)
                    if not first_bit or not last_bit or first_bit[1] != last_bit[1]:
                        continue
                    pin = first_bit[1]
                    width = abs(int(first_bit[2]) - int(last_bit[2])) + 1
            else:
                pin = None
            if pin:
                bucket = {"input": "inputs", "output": "outputs"}.get(direction.lower())
                if width <= 1024 and pin not in locations:
                    if bucket:
                        blocks[bucket][pin] = width
                    locations[pin] = (bucket or "bidirectional, review", width, page)
            for topic, pattern in EVIDENCE.items():
                if len(excerpts[topic]) < 12 and pattern.search(line):
                    excerpts[topic].append((page, line))
    output.mkdir(parents=True, exist_ok=False)
    contract = {"target": target, "reference": f"{target}_unprovisioned", "blocks": {target: blocks}}
    (output / "ports.json").write_text(json.dumps(contract, indent=2) + "\n", encoding="utf-8")
    lines = [f"# {target} public port draft", "", f"Source {origin}", f"SHA-256 {hashlib.sha256(raw).hexdigest()}",
             "", "Review pin widths and clock/reset semantics. Oracle and fixtures are provisioned separately.", "",
             "| Pin | Direction | Width | Source page |", "| --- | --- | ---: | ---: |"]
    lines.extend(f"| {pin} | {direction} | {width} | {page} |" for pin, (direction, width, page) in locations.items())
    for topic, evidence in excerpts.items():
        lines.extend(["", f"## {topic}", ""])
        for page, line in evidence:
            clean = line.replace("<", "&lt;").replace(">", "&gt;")
            lines.append(f"> p. {page} · {clean}")
        if not evidence:
            lines.append("Unresolved. Add a cited specification before verification.")
    (output / "port_spec.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"Drafted {len(locations)} pins under {output}. Review source evidence before provisioning verification."
