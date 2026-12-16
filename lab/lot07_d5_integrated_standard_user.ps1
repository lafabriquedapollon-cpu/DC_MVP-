# R7: reuse the exact R6 source qualification under a genuine standard account.
# Hosted CI only. Source and dependencies immutable to the test user; synthetic work only writable.
param([Parameter(Mandatory=$true)][string]$QualifiedLab,[string]$InstalledBundle="")
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_REPOSITORY -ne 'lafabriquedapollon-cpu/DC_MVP-' -or
    $env:GITHUB_REF_NAME -ne 'qualification/lot07-d5-r1-20261215' -or
    $env:GITHUB_SHA -notmatch '^[a-f0-9]{40}$' -or (git rev-parse HEAD) -ne $env:GITHUB_SHA) { throw 'D5_R7_SCOPE_REFUSED' }
$QualifiedLab=(Resolve-Path -LiteralPath $QualifiedLab).Path
if ((Split-Path -Parent $QualifiedLab) -ne (Resolve-Path -LiteralPath $env:RUNNER_TEMP).Path -or
    (Split-Path -Leaf $QualifiedLab) -notmatch '^dc-full-deps-[a-f0-9]{32}$') { throw 'D5_R7_LAB_REFUSED' }
$head=$env:GITHUB_SHA
$originalTemp=$env:RUNNER_TEMP
$admin=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$role=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$role.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'D5_R7_ADMIN_SETUP_REQUIRED' }
$id=[Guid]::NewGuid().ToString('N')
$name='dcd5'+$id.Substring(0,12)
$root=Join-Path $env:PUBLIC ('dc-d5-integrated-'+$id)
if ((Test-Path -LiteralPath $root) -or (Get-LocalUser -Name $name -ErrorAction SilentlyContinue)) { throw 'D5_R7_COLLISION' }
$created=$false; $staged=$false; $process=$null
function Set-TestAcl($target,[string[]]$grants) {
    & icacls.exe $target /inheritance:r /grant:r @grants | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'D5_R7_ACL_FAILED' }
}
try {
    $password=ConvertTo-SecureString ('Aa9!'+[Guid]::NewGuid().ToString('N')+[Guid]::NewGuid().ToString('N')) -AsPlainText -Force
    $user=New-LocalUser -Name $name -Password $password -Description 'Disposable D5 integrated synthetic CI' -ErrorAction Stop
    $created=$true; $sid=$user.SID.Value
    $users=[Security.Principal.SecurityIdentifier]::new('S-1-5-32-545')
    $admins=[Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
    if (!(@(Get-LocalGroupMember -SID $users | ForEach-Object {$_.SID.Value}) -contains $sid)) {
        Add-LocalGroupMember -SID $users -Member $user
    }
    if ($sid -eq $admin -or @(Get-LocalGroupMember -SID $admins | ForEach-Object {$_.SID.Value}) -contains $sid) { throw 'D5_R7_STANDARD_MEMBERSHIP' }
    New-Item -ItemType Directory -Path $root | Out-Null; $staged=$true
    Set-TestAcl $root @("*$($admin):(OI)(CI)F",'*S-1-5-18:(OI)(CI)F',"*$($sid):(OI)(CI)RX")
    $code=Join-Path $root 'code'; $work=Join-Path $root 'work'
    $lab=Join-Path $root (Split-Path -Leaf $QualifiedLab)
    New-Item -ItemType Directory -Path $code,$work,$lab | Out-Null
    Set-TestAcl $work @("*$($admin):(OI)(CI)F",'*S-1-5-18:(OI)(CI)F',"*$($sid):(OI)(CI)M")
    # Select tracked executable source and necessary public font/template assets only.
    # No .env, DB, patient media, repository metadata, or untracked files.
    & git diff --quiet HEAD --
    if ($LASTEXITCODE -ne 0) { throw 'D5_R7_TRACKED_DIRTY' }
    $names=@(git ls-files -- backend dc_release_gate relay lab scripts/ci_r02_relocated_native_probe.py scripts/ci_r02_installer_rehearsal.py)
    if ($LASTEXITCODE -ne 0) { throw 'D5_R7_GIT_LIST_FAILED' }
    $manifest=@()
    foreach ($rel in $names) {
        $allowed=($rel -match '^(backend|dc_release_gate|relay)/.+\.py$' -and $rel -notmatch '(^|/)tests?/|(^|/)test_[^/]+\.py$') -or
            ($rel -match '^backend/templates/.+\.html$') -or
            ($rel -match '^backend/static/assets/fonts/[A-Za-z0-9_. /-]+\.(ttf|otf)$') -or
            ($rel -match '^lab/lot07_d5_[A-Za-z0-9_]+\.py$' -and $rel -notmatch '_test\.py$') -or
            ($rel -eq 'backend/static/assets/fonts/dc-latin-v1/LICENSE_DEJAVU') -or
            ($rel -in @('scripts/ci_r02_relocated_native_probe.py','scripts/ci_r02_installer_rehearsal.py')) -or ($rel -eq 'backend/alembic.ini')
        if (!$allowed) { continue }
        if ($rel -notmatch '^[A-Za-z0-9_. /-]+$' -or $rel -match '(^|/)\.\.(/|$)') { throw 'D5_R7_UNSAFE_PATH' }
        $src=Join-Path $env:GITHUB_WORKSPACE $rel; $dst=Join-Path $code $rel
        $item=Get-Item -LiteralPath $src
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'D5_R7_UNSAFE_FILE' }
        New-Item -ItemType Directory -Path (Split-Path -Parent $dst) -Force | Out-Null
        Copy-Item -LiteralPath $src -Destination $dst
        $hash=(Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash
        if ((Get-FileHash -LiteralPath $dst -Algorithm SHA256).Hash -ne $hash) { throw 'D5_R7_SOURCE_HASH_MISMATCH' }
        $manifest+=@{path=$rel;sha256=$hash}
    }
    if ($manifest.Count -le 400 -or !(Test-Path -LiteralPath (Join-Path $code 'backend/main.py'))) { throw 'D5_R7_SOURCE_INCOMPLETE' }
    @{head=$head;files=$manifest} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $code 'd5-source-manifest.json') -Encoding utf8NoBOM
    # Reuse the already qualified graph, no new installation or package resolution.
    foreach ($part in @('Lib','Scripts','native-bundle','browsers')) {
        $src=Join-Path $QualifiedLab $part; $dst=Join-Path $lab $part
        if (!(Test-Path -LiteralPath $src -PathType Container)) { throw 'D5_R7_DEPENDENCY_MISSING' }
        & robocopy.exe $src $dst /E /COPY:DAT /DCOPY:DAT /XJ /R:1 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw 'D5_R7_DEPENDENCY_COPY_FAILED' }
    }
    Copy-Item -LiteralPath (Join-Path $QualifiedLab 'pyvenv.cfg') -Destination (Join-Path $lab 'pyvenv.cfg')
    $py=Join-Path $lab 'Scripts\python.exe'
    $base=(& $py -I -B -c 'import sys; print(sys._base_executable)').Trim()
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $base -PathType Leaf)) { throw 'D5_R7_BASE_PYTHON_MISSING' }
    # Public pinned font assets provisioned as admin before immutable user replay.
    & $py -I -B -c 'import sys;sys.path.insert(0,sys.argv[1]);from backend.scripts.ci_v15_lot04_latin_fonts import provision;provision()' $code
    if ($LASTEXITCODE -ne 0) { throw 'D5_R7_FONT_PROVISION_FAILED' }
    if ($InstalledBundle) {
        $InstalledBundle=(Resolve-Path -LiteralPath $InstalledBundle).Path
        if ($InstalledBundle -ne (Join-Path $QualifiedLab 'dist\dc_d5_rehearsal')) { throw 'D5_R8_BUNDLE_SCOPE' }
        $bundle=Join-Path $work 'bundle'
        New-Item -ItemType Directory -Path $bundle | Out-Null
        Set-TestAcl $bundle @("*$($admin):(OI)(CI)F",'*S-1-5-18:(OI)(CI)F',"*$($sid):(OI)(CI)RX")
        & robocopy.exe $InstalledBundle $bundle /E /COPY:DAT /DCOPY:DAT /XJ /R:1 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw 'D5_R8_BUNDLE_COPY_FAILED' }
        $sourceFiles=@(Get-ChildItem -LiteralPath $InstalledBundle -Recurse -File)
        if ($sourceFiles.Count -ne @(Get-ChildItem -LiteralPath $bundle -Recurse -File).Count) { throw 'D5_R8_BUNDLE_COUNT' }
        foreach ($item in $sourceFiles) {
            $dest=Join-Path $bundle ($item.FullName.Substring($InstalledBundle.Length+1))
            if ((Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash -ne (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash) { throw 'D5_R8_BUNDLE_HASH' }
        }
        Write-Host 'D5_R8_BUNDLE_STAGE_HASH_PASS'
    }
    $bootstrap=Join-Path $code 'd5_standard_bootstrap.py'
    @'
import csv
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys

head,sid,root_arg,lab_arg=sys.argv[1:]
root=Path(root_arg).resolve(strict=True); lab=Path(lab_arg).resolve(strict=True)
code=root/"code"; work=root/"work"
system=Path(os.environ["SystemRoot"])/"System32"
identity=next(csv.reader([subprocess.check_output([str(system/"whoami.exe"),"/user","/fo","csv","/nh"],text=True).strip()]))
assert len(identity)==2 and identity[1]==sid and not ctypes.windll.shell32.IsUserAnAdmin()
# Verify that actual write access is restricted to the synthetic work directory.
for directory in (root,code,lab,lab/"Lib",lab/"native-bundle"):
    try:
        with (directory/"d5-write-probe.tmp").open("xb") as f:f.write(b"synthetic")
    except PermissionError:pass
    else:
        (directory/"d5-write-probe.tmp").unlink()
        raise RuntimeError("D5_R7_CODE_OR_DEPENDENCY_WRITABLE")
print("D5_R7_IMMUTABLE_STAGE_PASS",flush=True)
keep={"SYSTEMROOT","WINDIR","COMSPEC","PATHEXT","SYSTEMDRIVE","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","PUBLIC","COMPUTERNAME","USERNAME"}
env={k:v for k,v in os.environ.items() if k.upper() in keep}
env.update(PATH=os.pathsep.join([str(system),os.environ["SystemRoot"]]),GITHUB_ACTIONS="true",RUNNER_ENVIRONMENT="github-hosted",GITHUB_REPOSITORY="lafabriquedapollon-cpu/DC_MVP-",GITHUB_REF_NAME="qualification/lot07-d5-r1-20261215",GITHUB_SHA=head,
           RUNNER_TEMP=str(work),DC_D5_STANDARD_SID=sid,PLAYWRIGHT_BROWSERS_PATH=str(lab/"browsers"),
           HOME=str(work),USERPROFILE=str(work),APPDATA=str(work),LOCALAPPDATA=str(work),TEMP=str(work),TMP=str(work))
entry="lot07_d5_windows_r3.py"
if (work/"bundle").is_dir():
    entry="lot07_d5_installed_supervisor.py"
    env.update(DC_INNO_VERSION="6.7.1",DC_D5_INSTALLED_BUNDLE=str(work/"bundle"))
result=subprocess.run([str(lab/"Scripts"/"python.exe"),"-I","-B",str(code/"lab"/entry)],
                      env=env,cwd=code,stdin=subprocess.DEVNULL,check=False)
if result.returncode:raise SystemExit(result.returncode)
(work/"standard-user.json").write_text(json.dumps({"head":head,"distinctAccountToken":True,"isAdmin":False,"immutableStage":True}),encoding="utf-8")
'@ | Set-Content -LiteralPath $bootstrap -Encoding utf8NoBOM
    $credential=[PSCredential]::new(('.\'+$name),$password)
    $arguments='-I -B "'+$bootstrap+'" "'+$head+'" "'+$sid+'" "'+$root+'" "'+$lab+'"'
    $process=Start-Process -FilePath $base -ArgumentList $arguments -Credential $credential -UseNewEnvironment -WorkingDirectory $code -WindowStyle Hidden -PassThru
    if (!$process.WaitForExit($(if ($InstalledBundle) { 2400000 } else { 360000 }))) { throw 'D5_R7_STANDARD_TIMEOUT' }
    $reportPath=Join-Path $work 'd5-r3-evidence\d5-r3.json'
    $out=Join-Path $originalTemp 'd5-r3-evidence'
    New-Item -ItemType Directory -Path $out -Force | Out-Null
    if (Test-Path -LiteralPath $reportPath -PathType Leaf) { Copy-Item -LiteralPath $reportPath -Destination (Join-Path $out 'd5-r3.json') }
    if ($process.ExitCode -ne 0) { throw "D5_R7_STANDARD_RUNTIME_FAILED exit=$($process.ExitCode)" }
    $proof=Get-Content -LiteralPath (Join-Path $work 'standard-user.json') -Raw | ConvertFrom-Json
    $report=Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
    if ($proof.head -ne $head -or $proof.distinctAccountToken -ne $true -or $proof.isAdmin -ne $false -or $proof.immutableStage -ne $true -or
        $report.head -ne $head -or $report.standardUser -ne $true -or $report.monitorCount -ne 1 -or $report.peerCleanup -ne $true -or
        $report.clinicalPayload -ne $false -or $report.visiblePatientRendering -ne $false -or $report.physical -ne $false) { throw 'D5_R7_REPORT_INVALID' }
    $required=@('REAL_BROWSER_LOGIN','PAGE_AUTHENTICATED_SAME_CONTEXT','UNIQUE_OWNED_BROWSER_HWND','BROWSER_SAME_STANDARD_ACCOUNT','KERNEL_PID_HWND_SESSION','NATIVE_PEER_EXACT_PROCESS','NATIVE_PEER_SAME_STANDARD_ACCOUNT','UNAUTHENTICATED_LEASE_DENIED','OWNED_NATIVE_PEER_LEASE','LEASE_CONSUMED_BEFORE_ARM','MONO_NATIVE_DENIED','LEASE_REPLAY_DENIED','WRONG_PRACTITIONER_PID_DENIED','REAL_LOGOUT_DENIES_NATIVE_LEASE','NO_ARM_WITHOUT_LEASE','CLINICAL_DIGEST_UNCHANGED')
    foreach ($check in $required) {
        if ($report.checks.$check -ne $true) { throw "D5_R7_CHECK_MISSING $check" }
    }
    if ($InstalledBundle) {
        if ($report.installedRuntime -ne $true -or $report.checks.INSTALLED_FRONTEND_HEAD -ne $true -or $report.checks.INSTALLED_PRODUCT_SHELL -ne $true) { throw 'D5_R8_INSTALLED_PROOF_MISSING' }
        $installedProof=Get-Content -LiteralPath (Join-Path $work 'd5-installed-closeout.json') -Raw | ConvertFrom-Json
        if ($installedProof.head -ne $head -or $installedProof.uninstall -ne $true -or $installedProof.immutable -ne $true) { throw 'D5_R8_CLOSEOUT_MISSING' }
        Copy-Item -LiteralPath (Join-Path $work 'd5-installed-closeout.json') -Destination $out
        if ($report.logicalFixtureDual -ne $true -or $report.nativeDualVerified -ne $false) { throw 'D5_R11_LOGICAL_BOUNDARY_MISSING' }
        foreach ($check in @('LOGICAL_DUAL_LEASE_STAGE_REVOKE_CLEAR','LOGICAL_DUAL_LEASE_EXPIRY_CLEAR','LOGICAL_DUAL_REAL_MOVE_CLEAR','NATIVE_MONO_STILL_DENIED_AFTER_LOGICAL_DUAL')) {
            if ($report.checks.$check -ne $true) { throw "D5_R11_LOGICAL_CHECK_MISSING $check" }
        }
        Write-Host 'D5_R8_INSTALLED_STANDARD_18_OF_18_PASS'
        Write-Host 'D5_R11_LOGICAL_DUAL_4_OF_4_PASS NATIVE_DUAL_UNTESTABLE'
    } else { Write-Host 'D5_R7_INTEGRATED_STANDARD_16_OF_16_PASS' }
}
finally {
    try {
        if ($null -ne $process) {
            if (!$process.HasExited) {
                & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F | Out-Null
                if (!$process.WaitForExit(15000)) { throw 'D5_R7_PROCESS_CLEANUP_FAILED' }
            }
            $process.Dispose()
        }
        if ($staged) {
            Remove-Item -LiteralPath $root -Recurse -Force
            if (Test-Path -LiteralPath $root) { throw 'D5_R7_STAGE_CLEANUP_FAILED' }
        }
    } finally {
        if ($created) {
            Remove-LocalUser -Name $name -ErrorAction Stop
            if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { throw 'D5_R7_ACCOUNT_CLEANUP_FAILED' }
        }
    }
}
Write-Host 'D5_R7_STANDARD_ACCOUNT_AND_STAGE_CLEANUP_PASS'
# Native tools such as robocopy may return nonzero success codes. All native
# failures, proof mismatches and cleanup failures above throw before this point.
Write-Host ('D5_R10_PREVIOUS_NATIVE_EXIT_CODE=' + $LASTEXITCODE)
exit 0
