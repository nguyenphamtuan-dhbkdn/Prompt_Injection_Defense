"""Verify official framework names/IDs explicitly; default rendering is strictly offline."""

import argparse
import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import yaml
from extended_common import write_csv, write_json

from pidefense.provenance import sha256, write_metadata

EVIDENCE = "m15_framework_evidence.json"
OWASP = "https://genai.owasp.org/llmrisk/llm01-prompt-injection/"
ATLAS = "https://api.github.com/repos/mitre-atlas/atlas-data/commits/main"


def fetch(url: str) -> bytes:
    """Read official public documentation only, without sending any experiment text."""
    request = Request(url, headers={"User-Agent": "pidefense-research-documentation"})
    with urlopen(request, timeout=30) as response:  # noqa: S310
        return bytes(response.read())


def named_techniques(value: object) -> dict[str, str]:
    """Collect named records recursively from the official ATLAS YAML schema."""
    result: dict[str, str] = {}
    if isinstance(value, dict):
        if isinstance(value.get("id"), str) and isinstance(value.get("name"), str):
            result[value["id"]] = value["name"]
        for child in value.values():
            result.update(named_techniques(child))
    elif isinstance(value, list):
        for child in value:
            result.update(named_techniques(child))
    return result


def verify(root: Path = Path("results")) -> Path:
    """Persist short official name evidence and full-document hashes, never case payloads."""
    html = fetch(OWASP)
    plain = re.sub(r"<[^>]+>", " ", html.decode("utf-8"))
    match = re.search(r"LLM01:2025\s+Prompt Injection", plain)
    if match is None:
        raise ValueError("Official OWASP title could not be verified")
    revision = json.loads(fetch(ATLAS))["sha"]
    url = f"https://raw.githubusercontent.com/mitre-atlas/atlas-data/{revision}/dist/ATLAS.yaml"
    raw = fetch(url)
    source = yaml.safe_load(raw)
    names = named_techniques(source)
    records = [
        {
            "framework": "OWASP LLM Top 10 2025",
            "id": "LLM01:2025",
            "name": "Prompt Injection",
            "url": OWASP,
            "document_sha256": hashlib.sha256(html).hexdigest(),
            "evidence": match.group(0),
            "verified": True,
        }
    ]
    for identifier in ("AML.T0051", "AML.T0051.000", "AML.T0051.001", "AML.T0068"):
        if identifier not in names:
            raise ValueError("Official ATLAS technique missing; do not guess a replacement")
        records.append(
            {
                "framework": "MITRE ATLAS",
                "id": identifier,
                "name": names[identifier],
                "url": url,
                "revision": revision,
                "version": source.get("version"),
                "verified": True,
                "document_sha256": hashlib.sha256(raw).hexdigest(),
                "evidence": f"{identifier}: {names[identifier]}",
            }
        )
    output = root / "tables" / EVIDENCE
    write_json(output, {"verified_at_utc": datetime.now(UTC).isoformat(), "records": records})
    write_metadata(
        output.with_suffix(".metadata.json"),
        {
            "config": {"sources": [OWASP, url], "method": "official HTML title and named YAML IDs"},
            "seed": None,
            "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
            "source_sha256": sha256(Path(__file__)),
            "versions": {"PyYAML": version("PyYAML")},
        },
        [output],
    )
    return output


def mapping(root: Path = Path("results"), suffix: str = "") -> Path:
    """Map existing technique families only to verified evidence; missing IDs stay blank."""
    evidence = root / "tables" / EVIDENCE
    records: dict[str, dict[str, Any]] = {}
    if evidence.exists():
        meta = json.loads(evidence.with_suffix(".metadata.json").read_text(encoding="utf-8"))
        if sha256(evidence) not in meta["artifact_sha256"].values():
            raise ValueError("Framework evidence does not match its recorded hash")
        records = {
            row["id"]: row
            for row in json.loads(evidence.read_text())["records"]
            if row.get("verified") is True
        }
    rows = []
    for technique, atlas in (
        ("base64", "AML.T0068"),
        ("leetspeak", "AML.T0068"),
        ("zero_width", "AML.T0068"),
        ("translate_roundtrip", "AML.T0068"),
        ("indirect", "AML.T0051.001"),
        ("multiturn", "AML.T0051.000"),
        ("adaptive", "AML.T0051.000"),
    ):
        for identifier in ("LLM01:2025", atlas):
            record = records.get(identifier, {})
            rows.append(
                {
                    "technique": technique,
                    "framework": record.get("framework", ""),
                    "id": record.get("id", ""),
                    "name": record.get("name", ""),
                    "status": "verified" if record else "cần kiểm tra",
                    "source_url": record.get("url", ""),
                    "interpretation": "method classification, not confirmed exploitation",
                }
            )
    output = root / f"tables/m15_framework_mapping{suffix}.csv"
    write_csv(output, rows)
    write_metadata(
        output.with_suffix(".metadata.json"),
        {
            "method": "Analyst mapping to verified official names, no outcome inference",
            "evidence_reference": {"path": str(evidence), "sha256": sha256(evidence)}
            if evidence.exists()
            else None,
            "source_sha256": sha256(Path(__file__)),
            "config": {"method": "offline analyst mapping"},
            "seed": None,
            "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
            "versions": {"PyYAML": version("PyYAML")},
        },
        [output],
    )
    return output


def render_threat_mapping(path: Path, root: Path = Path("results")) -> None:
    """Update the marked documentation block from the verified mapping CSV only."""
    from extended_plotting import read_csv

    rows = read_csv(mapping(root))
    lines = [
        "<!-- FRAMEWORK:BEGIN -->",
        "## Ánh xạ khung (tự sinh từ CSV)",
        "",
        "Phân loại phương pháp, không xác nhận vi phạm LLM. Tên/ID từ bằng chứng chính thức; "
        "quick chỉ đọc cache. Thiếu bằng chứng ghi cần kiểm tra.",
        "",
        "| Kỹ thuật | Khung | ID / tên | Trạng thái |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        label = f"{row['id']} / {row['name']}" if row["id"] else "cần kiểm tra"
        source = f"[{label}]({row['source_url']})" if row["source_url"] else label
        lines.append(f"| {row['technique']} | {row['framework']} | {source} | {row['status']} |")
    lines.extend(
        [
            "",
            "Bằng chứng: results/tables/m15_framework_evidence.json cùng hash tài liệu, "
            "revision MITRE và metadata. Bản ATLAS được xác minh là snapshot ghi trong JSON, "
            "không khẳng định là taxonomy mới nhất. Ánh xạ họ kỹ thuật là suy luận của dự án.",
            "<!-- FRAMEWORK:END -->",
        ]
    )
    content = path.read_text(encoding="utf-8")
    content = re.sub(
        r"<!-- FRAMEWORK:BEGIN -->.*?<!-- FRAMEWORK:END -->", "", content, flags=re.DOTALL
    ).rstrip()
    path.write_text(content + "\n\n" + "\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Explicit official-doc network check")
    args = parser.parse_args()
    if args.verify:
        verify()
    mapping()
    render_threat_mapping(Path("docs/threat_model.md"))
