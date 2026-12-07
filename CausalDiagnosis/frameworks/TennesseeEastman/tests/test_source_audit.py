"""Invented source fragments verify the audit without asserting release provenance."""

import hashlib
import json
import xml.etree.ElementTree as ET

import pytest

from CausalDiagnosis.frameworks.TennesseeEastman import source_audit as audit


def test_model_package_is_split_before_xml_parsing():
    text = "# MathWorks OPC Text Package\n"
    for name in ("system_root", "system_31"):
        text += f"__MWOPC_PART_BEGIN__ /simulink/systems/{name}.xml\n<System/>\n"
    text += "__MWOPC_PACKAGE_END__\n"
    parts = audit.model_parts(text)
    assert len(parts) == 2 and all(part.tag == "System" for part in parts.values())
    with pytest.raises(ValueError, match="absent"):
        audit.model_parts("<System/>")


def test_export_connections_include_branches_but_not_unrelated_destinations():
    system = ET.fromstring('<System><Line><P Name="Src">a#out:1</P><Branch>'
                           '<P Name="Dst">b#in:1</P></Branch></Line></System>')
    assert audit.linked(system, "a#out:1", "b#in:1")
    assert not audit.linked(system, "a#out:2", "b#in:1")


def test_channel_dictionary_keeps_wrapped_text_and_stops_before_additional_outputs():
    source = "Output 1 - Measured Values\n"
    for number in range(1, 42):
        source += f" {number} |Measured channel {number}|unit\n"
        if number == 37:
            source += "   |continuation|\n"
    source += " 42 |Additional channel|unit\nOutput 2\n 1 |Wrong replacement|unit\n"
    rows = audit.measured_channels(source)
    assert len(rows) == 41 and rows[0]["description"] == "Measured channel 1"
    assert rows[36]["description"].endswith("continuation")
    assert rows[-1]["model_output"] == "xmeas_41"
    with pytest.raises(ValueError, match="41 measured"):
        audit.measured_channels("Output 1 - Measured Values\n1 |Only one|unit\n")


def test_source_file_changes_are_refused_before_parsing(monkeypatch, tmp_path):
    data = b"pinned model"
    path = tmp_path / "model"
    path.write_bytes(data)
    manifest = tmp_path / "source.json"
    manifest.write_text(json.dumps({"files": [{"path": "model", "sha256": hashlib.sha256(data).hexdigest()}]}))
    monkeypatch.setattr(audit, "MANIFEST", manifest)
    assert audit.verify(tmp_path)["files"]
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed source"):
        audit.verify(tmp_path)
