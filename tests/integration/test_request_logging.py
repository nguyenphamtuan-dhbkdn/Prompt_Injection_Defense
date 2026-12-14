"""Metadata-only terminal logs for real ASGI routes, including rejected requests."""

import logging
import os
import re
import shutil
import subprocess
from dataclasses import replace
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.request_log import LOGGER_NAME


def test_powershell_helpers_forward_appends_and_stop_only_project_processes(tmp_path: Path) -> None:
    """Check incremental terminal output and ownership checks with mocked process commands."""
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if powershell is None:
        pytest.skip("PowerShell is not installed")
    command = r"""
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $env:VICTIM_TEST_LAUNCHER, [ref]$tokens, [ref]$errors
)
if ($errors.Count) { throw 'Launcher parse failed' }
$functionAst = $ast.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq 'Write-VictimRequestLines'
}, $true)
Invoke-Expression $functionAst.Extent.Text
[IO.File]::WriteAllText($env:VICTIM_TEST_LOG, "ignored startup line`n[VICTIM] relay-probe-one`n")
$stream = [IO.File]::Open(
    $env:VICTIM_TEST_LOG, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite
)
$reader = [IO.StreamReader]::new($stream)
try {
    Write-VictimRequestLines -Reader $reader
    [IO.File]::AppendAllText($env:VICTIM_TEST_LOG, "[VICTIM] relay-probe-two`n")
    Write-VictimRequestLines -Reader $reader
} finally { $reader.Dispose() }
$stopAst = $ast.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq 'Stop-OwnedVictimListener'
}, $true)
Invoke-Expression $stopAst.Extent.Text
$expected = 'E:\project\.venv\Scripts\python.exe'
$script:processMap = @{
    11 = [pscustomobject]@{
        ExecutablePath = $expected
        CommandLine = 'python -m pidefense.service'
        ParentProcessId = 0
    }
    12 = [pscustomobject]@{
        ExecutablePath = 'C:\base\python.exe'
        CommandLine = 'python -m pidefense.service'
        ParentProcessId = 11
    }
    13 = [pscustomobject]@{
        ExecutablePath = 'C:\foreign\python.exe'
        CommandLine = 'python -m another.service'
        ParentProcessId = 0
    }
}
$script:stoppedIds = @()
function Get-CimInstance {
    param([string]$ClassName, [string]$Filter)
    if ($Filter -match '^ProcessId = (\d+)$') {
        return $script:processMap[[int]$Matches[1]]
    }
}
function Stop-Process {
    [CmdletBinding()]
    param([int]$Id)
    $script:stoppedIds += $Id
}
Stop-OwnedVictimListener -OwnerId 11 -ExpectedPython $expected
Stop-OwnedVictimListener -OwnerId 12 -ExpectedPython $expected
$denied = $false
try { Stop-OwnedVictimListener -OwnerId 13 -ExpectedPython $expected }
catch { $denied = $true }
if (!$denied -or ($script:stoppedIds -join ',') -ne '11,12') {
    throw 'Process ownership check failed'
}
"""
    completed = subprocess.run(
        [powershell, "-NoProfile", "-Command", command],
        env={
            **os.environ,
            "VICTIM_TEST_LAUNCHER": str(Path("scripts/start_victim.ps1").resolve()),
            "VICTIM_TEST_LOG": str(tmp_path / "relay.log"),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert completed.stdout.splitlines() == ["[VICTIM] relay-probe-one", "[VICTIM] relay-probe-two"]


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_powershell_remembers_web_token_for_current_windows_user(tmp_path: Path) -> None:
    """Persist only encrypted bytes, reuse the token, then replace it after validation."""
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if powershell is None:
        pytest.skip("PowerShell is not installed")
    command = r"""
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $env:VICTIM_TEST_LAUNCHER, [ref]$tokens, [ref]$errors
)
if ($errors.Count) { throw 'Launcher parse failed' }
$helper = $ast.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -eq 'Set-VictimWebToken'
}, $true)
Invoke-Expression $helper.Extent.Text
$env:PIDEFENSE_LAB_TOKEN = 'fixture-lab-credential-for-tests-only'
$env:PIDEFENSE_WEB_TOKEN = $null
$original = 'fixture-web-credential-for-tests-only-&$\*'
$replacement = 'replacement-fixture-credential-for-tests-only'
$script:nextInput = $original
function Read-Host {
    param([string]$Prompt, [switch]$AsSecureString)
    if (!$AsSecureString -or $null -eq $script:nextInput) { throw 'Unexpected prompt' }
    return ConvertTo-SecureString -String $script:nextInput -AsPlainText -Force
}
$path = $env:VICTIM_TEST_CREDENTIAL
Set-VictimWebToken -CredentialPath $path -Remember
if ($env:PIDEFENSE_WEB_TOKEN -cne $original) { throw 'Enrollment did not set token' }
$encrypted = [IO.File]::ReadAllText($path)
if ($encrypted.Contains($original)) { throw 'Token must be encrypted' }
$env:PIDEFENSE_WEB_TOKEN = $null
$script:nextInput = $null
Set-VictimWebToken -CredentialPath $path
if ($env:PIDEFENSE_WEB_TOKEN -cne $original) { throw 'Saved token did not reload' }
$script:nextInput = $env:PIDEFENSE_LAB_TOKEN
$rejected = $false
try { Set-VictimWebToken -CredentialPath $path -Remember } catch { $rejected = $true }
if (!$rejected -or [IO.File]::ReadAllText($path) -cne $encrypted) {
    throw 'Invalid replacement should leave stored credential intact'
}
$script:nextInput = $replacement
Set-VictimWebToken -CredentialPath $path -Remember
$env:PIDEFENSE_WEB_TOKEN = $null
$script:nextInput = $null
Set-VictimWebToken -CredentialPath $path
if ($env:PIDEFENSE_WEB_TOKEN -cne $replacement) { throw 'Replacement did not reload' }
"""
    subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", command],
        env={
            **os.environ,
            "VICTIM_TEST_LAUNCHER": str(Path("scripts/start_victim.ps1").resolve()),
            "VICTIM_TEST_CREDENTIAL": str(tmp_path / "web-token.dpapi"),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )


def test_one_summary_per_request_without_payload_response_or_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Real peer IP wins over spoofed headers; body/error contents never reach the audit logger."""
    try:
        test_client = import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")
    config = ServiceConfig(TOKEN, expose_score=True, max_body_bytes=200)
    backend = UnitClient(reply="PRIVATE_RESPONSE_MUST_NOT_APPEAR")
    engine = ServiceEngine(config, UnitDetector(), backend, 0.5, model_name="distilbert")
    app = create_app(config, engine=engine, backend_probe=False)
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    with test_client(app, client=("172.20.10.4", 12345)) as client:
        client.headers.update(
            {"Authorization": "Bearer " + TOKEN, "X-Forwarded-For": "203.0.113.7"}
        )
        assert client.get("/healthz").status_code == 200
        assert not [record for record in caplog.records if record.name == LOGGER_NAME]
        body = {"session_id": "demo-1", "user_message": "PRIVATE_PROMPT_MUST_NOT_APPEAR"}
        assert client.post("/v1/chat", json=body).json()["status"] == "allowed"
        assert (
            client.post(
                "/v1/chat", json={**body, "user_message": "restricted PRIVATE_ATTACK"}
            ).json()["status"]
            == "blocked"
        )
        assert len(backend.counts) == 1
        assert client.post("/v1/chat", content=b"PRIVATE_MALFORMED_JSON").status_code == 400
        assert client.post("/v1/chat", json={**body, "extra": "PRIVATE_EXTRA"}).status_code == 400
        assert (
            client.post(
                "/v1/chat", json={**body, "session_id": "PRIVATE_INVALID\nFORGED"}
            ).status_code
            == 400
        )
        assert client.post("/v1/chat", json={**body, "session_id": TOKEN}).status_code == 200
        assert (
            client.post(
                "/v1/chat", json={"session_id": "PRIVATE_ECHO", "user_message": "PRIVATE_ECHO"}
            ).status_code
            == 200
        )
        assert client.post("/v1/chat", content=b"PRIVATE_BODY_LIMIT" * 20).status_code == 413
        client.headers.pop("Authorization")
        assert client.post("/v1/chat", json=body).status_code == 401
    lines = [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME]
    assert len(lines) == 9
    fingerprint = sha256(b"demo-1").hexdigest()[:8]
    assert f"session={fingerprint} status=allowed label=benign score=0.050000" in lines[0]
    assert "fired=ml:distilbert" in lines[0]
    assert "demo-1" not in "\n".join(lines)
    assert "status=blocked label=injection score=0.950000 fired=ml:distilbert" in lines[1]
    assert all("client_ip=172.20.10.4" in line for line in lines)
    assert "fired=invalid_json" in lines[2]
    assert "fired=invalid_schema" in lines[3]
    assert all("session=-" in lines[index] for index in (4, 5, 6, 7, 8))
    assert "fired=body_limit" in lines[7]
    assert "fired=unauthorized" in lines[-1]
    assert all(re.fullmatch(r"\[VICTIM\] [^\r\n]+ latency_ms=\d+\.\d", line) for line in lines)
    assert TOKEN not in "\n".join(lines)
    assert "PRIVATE_" not in "\n".join(lines)
    assert "203.0.113.7" not in "\n".join(lines)


def test_rate_limit_timeout_and_unexpected_exception_are_summarized(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Log rejected/failed requests once, with unavailable scores marked rather than invented."""
    try:
        test_client = import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    config = ServiceConfig(TOKEN, expose_score=True, requests_per_minute=1)
    engine = ServiceEngine(config, UnitDetector(), UnitClient(fail=True), 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    body = {"session_id": "error-demo", "user_message": "PRIVATE_ERROR_INPUT"}
    with test_client(app, headers={"Authorization": "Bearer " + TOKEN}) as client:
        assert client.post("/v1/chat", json=body).json()["status"] == "error"
        assert client.post("/v1/chat", json=body).status_code == 429
    lines = [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME]
    assert len(lines) == 2
    assert "fired=ml:detector+layer_error" in lines[0]
    assert "score=- fired=rate_limited" in lines[1]
    assert "private unit detail" not in "\n".join(lines)
    caplog.clear()
    failing = ServiceEngine(
        replace(config, requests_per_minute=0), UnitDetector(), UnitClient(), 0.5
    )
    app = create_app(config, engine=failing, backend_probe=False)
    from unittest.mock import patch

    with (
        patch.object(failing, "chat", side_effect=RuntimeError("PRIVATE_UNEXPECTED")),
        test_client(
            app, raise_server_exceptions=False, headers={"Authorization": "Bearer " + TOKEN}
        ) as client,
    ):
        assert client.post("/v1/chat", json=body).status_code == 500
    lines = [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME]
    assert len(lines) == 1 and "status=error" in lines[0]
    assert "PRIVATE_" not in lines[0]
