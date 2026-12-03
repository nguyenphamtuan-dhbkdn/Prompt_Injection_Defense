"""Grep/AST logging hygiene covers every old and future data module."""

import ast
import re
from pathlib import Path


def test_data_modules_have_no_raw_logging_or_unreviewed_writes() -> None:
    """Ban log/console sinks; permit only guarded source-cache writes and fixed warnings."""
    root = Path("src/pidefense/data")
    sinks = re.compile(
        r"\b(?:print|pprint|debug|info|warning|error|exception|critical|log|"
        r"write|writelines|write_text|write_bytes|dump|dumps|save|to_csv|to_json|"
        r"basicConfig|FileHandler)\s*\("
    )
    reviewed_writes = 0
    for path in root.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(
            r"\b(?:import logging|from logging|import sys|import traceback)\b", source
        )
        assert not re.search(r"\b(?:exc_info|stack_info)\s*=\s*True", source)
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            func = ast.get_source_segment(source, node.func) or ""
            if func == "warnings.warn":
                assert path.name == "loader.py" and isinstance(node.args[0], ast.Constant)
            if not sinks.search(func + "("):
                continue
            assert path.name == "multisource.py" and func == "path.write_bytes", path
            assert ast.unparse(node) == "path.write_bytes(content)"
            assert "require_data_path(path)" in source
            assert "hashlib.sha256(content).hexdigest() != expected_hash" in source
            reviewed_writes += 1
    assert reviewed_writes == 1
