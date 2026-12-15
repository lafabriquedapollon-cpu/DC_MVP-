# Replay the existing D5 native suites under an actual disposable standard account.
# No service, driver, product modification, clinical data, or physical monitor use.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_REPOSITORY -ne 'lafabriquedapollon-cpu/DC_MVP-' -or
    $env:GITHUB_REF_NAME -ne 'qualification/lot07-d5-r1-20261215' -or
    $env:GITHUB_SHA -notmatch '^[a-f0-9]{40}$' -or (git rev-parse HEAD) -ne $env:GITHUB_SHA) {
    throw 'D5_STANDARD_USER_SCOPE_REFUSED'
}
$head = $env:GITHUB_SHA
$python = (Get-Command python.exe -ErrorAction Stop).Source
$admin = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$adminRole = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$adminRole.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'D5_HOST_ADMIN_REQUIRED_FOR_TEST_ACCOUNT' }
$suffix = [Guid]::NewGuid().ToString('N')
$name = 'dcd5' + $suffix.Substring(0,12)
$root = Join-Path $env:PUBLIC ('dc-d5-ci-' + $suffix)
if (Test-Path -LiteralPath $root) { throw 'D5_STAGE_EXISTS' }
if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { throw 'D5_ACCOUNT_EXISTS' }
$created = $false
$staged = $false
$process = $null
function Set-TestAcl($target, [string[]]$grants) {
    & icacls.exe $target /inheritance:r /grant:r @grants | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'D5_TEST_ACL_FAILED' }
}
try {
    $password = ConvertTo-SecureString ('Aa9!' + [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')) -AsPlainText -Force
    $user = New-LocalUser -Name $name -Password $password -Description 'Disposable synthetic D5 CI' -ErrorAction Stop
    $created = $true
    $sid = $user.SID.Value
    $usersSid = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-545')
    $adminsSid = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
    if (!(@(Get-LocalGroupMember -SID $usersSid | ForEach-Object { $_.SID.Value }) -contains $sid)) {
        Add-LocalGroupMember -SID $usersSid -Member $user
    }
    if (@(Get-LocalGroupMember -SID $adminsSid | ForEach-Object { $_.SID.Value }) -contains $sid) {
        throw 'D5_ACCOUNT_ADMIN_MEMBERSHIP'
    }
    if ($sid -eq $admin) { throw 'D5_ACCOUNT_NOT_DISTINCT' }
    New-Item -ItemType Directory -Path $root | Out-Null
    $staged = $true
    Set-TestAcl $root @("*$($admin):(OI)(CI)F", '*S-1-5-18:(OI)(CI)F', "*$($sid):(OI)(CI)RX")
    $code = Join-Path $root 'code'
    $out = Join-Path $root 'evidence'
    New-Item -ItemType Directory -Path $code,$out | Out-Null
    Set-TestAcl $out @("*$($admin):(OI)(CI)F", '*S-1-5-18:(OI)(CI)F', "*$($sid):(OI)(CI)M")
    $files = @('lot07_d5_native_target.py','lot07_d5_native_target_test.py','lot07_d5_native_ipc.py','lot07_d5_native_ipc_test.py')
    foreach ($file in $files) {
        $source = Join-Path $env:GITHUB_WORKSPACE ('lab\' + $file)
        $dest = Join-Path $code $file
        Copy-Item -LiteralPath $source -Destination $dest
        if ((Get-FileHash -LiteralPath $source).Hash -ne (Get-FileHash -LiteralPath $dest).Hash) {
            throw 'D5_STAGE_HASH_MISMATCH'
        }
    }
    $bootstrap = Join-Path $code 'standard_user.py'
    @'
import csv
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys

head, target, expected_sid = sys.argv[1:]
out = Path(target)
system = Path(os.environ["SystemRoot"]) / "System32"
identity = subprocess.check_output([str(system / "whoami.exe"), "/user", "/fo", "csv", "/nh"], text=True)
row = next(csv.reader([identity.strip()]))
if len(row) != 2 or row[1] != expected_sid or ctypes.windll.shell32.IsUserAnAdmin():
    raise RuntimeError("D5_ACTUAL_STANDARD_TOKEN_REQUIRED")
env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "SYSTEMDRIVE", "COMSPEC"}}
env.update(GITHUB_SHA=head, RUNNER_TEMP=str(out), TEMP=str(out), TMP=str(out))
for filename in ("lot07_d5_native_target_test.py", "lot07_d5_native_ipc_test.py"):
    subprocess.run([sys.executable, "-B", str(Path(__file__).with_name(filename))],
                   env=env, cwd=Path(__file__).parent, check=True, timeout=90)
(out / "standard-user.json").write_text(json.dumps({
    "head": head, "distinctAccountToken": True, "isAdmin": False,
    "clinicalAuthority": False, "physical": False
}), encoding="utf-8")
'@ | Set-Content -LiteralPath $bootstrap -Encoding utf8NoBOM
    $credential = [PSCredential]::new(('.\' + $name), $password)
    $arguments = '-I -B "' + $bootstrap + '" "' + $head + '" "' + $out + '" "' + $sid + '"'
    $process = Start-Process -FilePath $python -ArgumentList $arguments -Credential $credential -UseNewEnvironment -WorkingDirectory $code -WindowStyle Hidden -PassThru
    if (!$process.WaitForExit(210000)) { throw 'D5_STANDARD_PROCESS_TIMEOUT' }
    if ($process.ExitCode -ne 0) { throw "D5_STANDARD_PROCESS_FAILED exit=$($process.ExitCode)" }
    $identity = Get-Content -LiteralPath (Join-Path $out 'standard-user.json') -Raw | ConvertFrom-Json
    $target = Get-Content -LiteralPath (Join-Path $out 'd5-alt01-report.json') -Raw | ConvertFrom-Json
    $ipc = Get-Content -LiteralPath (Join-Path $out 'd5-alt02-report.json') -Raw | ConvertFrom-Json
    if ($identity.head -ne $head -or $identity.distinctAccountToken -ne $true -or $identity.isAdmin -ne $false -or
        $target.head -ne $head -or $target.policy.tests -ne 23 -or $target.policy.failures -ne 0 -or $target.policy.errors -ne 0 -or $target.policy.skipped -ne 0 -or
        $target.sameScreenNativeDenied -ne $true -or $target.nativeMoveReadback -ne $true -or $target.cleanup -ne $true -or
        $ipc.head -ne $head -or $ipc.runnerIsAdmin -ne $false -or $ipc.tests.run -ne 21 -or $ipc.tests.errors -ne 0 -or $ipc.tests.failures -ne 0 -or $ipc.tests.skipped -ne 0) {
        throw 'D5_STANDARD_USER_EVIDENCE_INVALID'
    }
    $evidence = [ordered]@{head=$head; identity=$identity; target=$target; ipc=$ipc; browserBinding=$false; visibleRendering=$false; physical=$false}
    $evidence | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'd5-standard-user-report.json') -Encoding utf8NoBOM
    Write-Host 'D5_STANDARD_USER_NATIVE_44_OF_44_PASS'
}
finally {
    try {
        if ($null -ne $process) {
            if (!$process.HasExited) {
                & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F | Out-Null
                if (!$process.WaitForExit(15000)) { throw 'D5_TEST_PROCESS_CLEANUP_FAILED' }
            }
            $process.Dispose()
        }
        if ($staged) {
            Remove-Item -LiteralPath $root -Recurse -Force
            if (Test-Path -LiteralPath $root) { throw 'D5_STAGE_CLEANUP_FAILED' }
        }
    } finally {
        if ($created) {
            Remove-LocalUser -Name $name -ErrorAction Stop
            if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { throw 'D5_TEST_ACCOUNT_CLEANUP_FAILED' }
        }
    }
}
Write-Host 'D5_STANDARD_USER_CLEANUP_PASS'
