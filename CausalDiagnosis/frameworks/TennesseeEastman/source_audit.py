"""Verify pinned source files and trace model exports without running MATLAB."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.request import urlopen
import xml.etree.ElementTree as ET


MANIFEST = Path(__file__).with_name("source.json")


def checksum(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(root, download=False):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    root = Path(root)
    for entry in manifest["files"]:
        path = root / entry["path"]
        if download and (not path.is_file() or checksum(path) != entry["sha256"]):
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + ".part")
            try:
                with urlopen(entry["url"], timeout=90) as response, temporary.open("wb") as output:
                    while chunk := response.read(1024 * 1024):
                        output.write(chunk)
                if checksum(temporary) != entry["sha256"]:
                    raise ValueError(f"source checksum mismatch: {entry['path']}")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        if not path.is_file() or checksum(path) != entry["sha256"]:
            raise ValueError(f"missing or changed source: {entry['path']}; use --download")
    return manifest


def model_parts(text):
    """Read XML parts inside a MathWorks OPC text package, not the package as XML."""
    parts = dict(re.findall(r"__MWOPC_PART_BEGIN__ ([^\n]+)\n(.*?)(?=\n__MWOPC_PART_BEGIN__|\n__MWOPC_PACKAGE_END__|\Z)",
                            text, re.S))
    required = ("/simulink/systems/system_root.xml", "/simulink/systems/system_31.xml")
    if not all(name in parts for name in required):
        raise ValueError("expected model system parts are absent")
    return {name: ET.fromstring(parts[name].strip()) for name in required}


def properties(block):
    return {item.get("Name"): item.text for item in block.findall("P")}


def linked(system, source, destination):
    return any(properties(line).get("Src") == source and any(
        item.get("Name") == "Dst" and item.text == destination for item in line.iter("P"))
        for line in system.findall("Line"))


def measured_channels(source):
    """Read the public output dictionary, including wrapped descriptions."""
    section = source.split("Output 1 - Measured Values", 1)[1].split("additional   output", 1)[0]
    rows = {}
    current = None
    for line in section.splitlines():
        match = re.match(r"\s*(\d+)\s*\|([^|]+)\|([^|]*)", line)
        if match:
            number = int(match[1])
            if number > 41:
                break
            if 1 <= number <= 41:
                current = number
                rows[number] = {"column": f"xmv-{number}", "model_output": f"xmeas_{number}",
                                "description": match[2].strip(), "unit": match[3].strip()}
        elif current is not None and re.match(r"\s*\|", line):
            rows[current]["description"] += " " + line.split("|")[1].strip()
    if set(rows) != set(range(1, 42)):
        raise ValueError("source does not define exactly 41 measured channels")
    return [rows[i] for i in range(1, 42)]


def audit(root):
    root = Path(root)
    manifest = verify(root)
    parts = model_parts((root / "MultiLoop_mode1.mdl").read_text(encoding="utf-8"))
    system, plant = parts.values()
    blocks = {block.get("SID"): block for block in system.findall("Block")}
    inner = {block.get("SID"): block for block in plant.findall("Block")}
    output_path = (properties(blocks["230"]).get("VariableName") == "simout"
                   and properties(inner["248"]).get("FunctionName") == "temexd_mod"
                   and inner["227"].get("Name") == "xmeas"
                   and linked(plant, "248#out:1", "227#in:1")
                   and linked(system, "31#out:1", "230#in:1"))
    delay_path = (properties(blocks["3"]).get("Value") == "dist"
                  and blocks["250"].get("BlockType") == "VariableTransportDelay"
                  and properties(blocks["249"]).get("Value") == "10"
                  and linked(system, "3#out:1", "250#in:1")
                  and linked(system, "249#out:1", "250#in:2")
                  and linked(system, "250#out:1", "31#in:13"))
    init = (root / "Mode_1_Init.m").read_text()
    if not output_path or not delay_path or not re.search(r"Ts_save\s*=\s*1/60\s*;", init):
        raise ValueError("pinned model export or disturbance path differs from the audited contract")
    channels = measured_channels((root / "temexd_mod.c").read_text(encoding="latin-1"))
    return {"revision": manifest["revision"], "checksums_verified": True,
            "model_output_path_verified": output_path, "measured_channels": len(channels),
            "time_unit_in_model": "hours", "save_period_hours": 1 / 60,
            "candidate_disturbance_delay_hours": 10, "delay_path_verified": delay_path,
            "workbook_model_provenance_verified": False, "workbook_fault_onset_verified": False,
            "fault_21_mapping_verified": False, "scored_port_ready": False,
            "blockers": ["Workbook batches are not linked to the checked model by generation provenance.",
                         "The README fault 21 description differs from the C source disturbance 21.",
                         "The current generation script names different fault/batch ranges from the released files."],
            "model_calls": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).with_name("data"))
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--channel-map-out", type=Path, help="new JSON file for source-documented model channels")
    args = parser.parse_args(argv)
    verify(args.root, args.download)
    report = audit(args.root)
    if args.channel_map_out:
        source = (args.root / "temexd_mod.c").read_text(encoding="latin-1")
        with args.channel_map_out.open("x", encoding="utf-8") as stream:
            json.dump({"revision": report["revision"], "scope": "model dictionary, workbook provenance unverified",
                       "channels": measured_channels(source)}, stream, indent=2, ensure_ascii=False)
    text = json.dumps(report, indent=2) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
