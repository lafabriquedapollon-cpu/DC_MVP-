# Read-only supply-chain preflight. Never install/load a driver, import a cert,
# change display settings, edit the registry, reboot, or execute downloaded code.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_REPOSITORY -ne 'lafabriquedapollon-cpu/DC_MVP-' -or
    $env:GITHUB_REF_NAME -ne 'qualification/lot07-d5-r1-20261215' -or
    $env:GITHUB_SHA -notmatch '^[a-f0-9]{40}$' -or (git rev-parse HEAD) -ne $env:GITHUB_SHA) { throw 'D5_R15_SCOPE_REFUSED' }
$runner=(Resolve-Path -LiteralPath $env:RUNNER_TEMP).Path
$root=Join-Path $runner ('dc-d5-r15-topology-preflight-'+[Guid]::NewGuid().ToString('N'))
$report=[ordered]@{head=$env:GITHUB_SHA;scope='READ_ONLY_DRIVER_PACKAGE_PREFLIGHT';driverInstalled=$false;displayChanged=$false;physical=$false;clinical=$false;packageQualified=$false}
$stage='baseline'
try {
    Add-Type -AssemblyName System.Windows.Forms
    $report.osBuild=(Get-CimInstance Win32_OperatingSystem).BuildNumber
    $report.monitorCount=[System.Windows.Forms.Screen]::AllScreens.Count
    $report.architecture=$env:PROCESSOR_ARCHITECTURE
    if ($report.architecture -ne 'AMD64') { throw 'D5_R15_ARCH_REFUSED' }
    Write-Host ('D5_R15_BASELINE_MONITORS='+$report.monitorCount)
    $stage='vendor_download'
    # First observation of exact bytes from vendor HTTPS URL; no published immutable digest assumed.
    $url='https://www.amyuni.com/downloads/usbmmidd_v2.zip'
    $report.sourceUrl=$url
    $report.publisherDigestAvailable=$false
    New-Item -ItemType Directory -Path $root | Out-Null
    $zip=Join-Path $root 'candidate.zip'
    $response=Invoke-WebRequest -Uri $url -OutFile $zip -PassThru -MaximumRedirection 0 -TimeoutSec 90
    if ($response.StatusCode -ne 200 -or (Get-Item -LiteralPath $zip).Length -le 0 -or (Get-Item -LiteralPath $zip).Length -gt 52428800) { throw 'D5_R15_DOWNLOAD_REFUSED' }
    $report.sha256=(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    $report.bytes=(Get-Item -LiteralPath $zip).Length
    if ($report.sha256 -cne '629b51e9944762bae73948171c65d09a79595cf4c771a82ebc003fbba5b24f51') { throw 'D5_R15_PINNED_HASH_MISMATCH' }
    $stage='archive_inventory'
    $extract=Join-Path $root 'archive'
    New-Item -ItemType Directory -Path $extract | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $licenses=[Collections.Generic.List[object]]::new()
    $archive=[IO.Compression.ZipFile]::OpenRead($zip)
    try {
        if ($archive.Entries.Count -gt 300) { throw 'D5_R15_ARCHIVE_ENTRY_CAP' }
        $total=0L; $seen=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        foreach ($entry in $archive.Entries) {
            $relative=$entry.FullName.Replace('\','/').TrimEnd('/')
            if ($relative -notmatch '^[A-Za-z0-9_. /()-]+$' -or $relative -match '(^|/)\.\.?(/|$)' -or $relative.StartsWith('/') -or !$seen.Add($relative)) { throw 'D5_R15_ARCHIVE_PATH_REFUSED' }
            $total+=$entry.Length
            if ($total -gt 134217728) { throw 'D5_R15_ARCHIVE_SIZE_CAP' }
            if ($entry.FullName.EndsWith('/')) { continue }
            $ext=[IO.Path]::GetExtension($relative).ToLowerInvariant()
            if ([IO.Path]::GetFileName($relative) -match '(?i)^licen[cs]e.*\.txt$') {
                if ($entry.Length -gt 65536) { throw 'D5_R15_LICENSE_SIZE_REFUSED' }
                $ls=$entry.Open()
                try {
                    $sha=[Security.Cryptography.SHA256]::Create()
                    try { $licenseHash=[Convert]::ToHexString($sha.ComputeHash($ls)).ToLowerInvariant() } finally { $sha.Dispose() }
                    $licenses.Add([ordered]@{name=$relative;sha256=$licenseHash;bytes=$entry.Length})
                } finally { $ls.Dispose() }
            }
            if ($ext -notin @('.inf','.cat','.dll','.sys')) { continue }
            $dst=[IO.Path]::GetFullPath((Join-Path $extract $relative))
            if (!$dst.StartsWith($extract+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'D5_R15_ARCHIVE_ESCAPE' }
            New-Item -ItemType Directory -Path (Split-Path -Parent $dst) -Force | Out-Null
            $sourceStream=$entry.Open()
            try {
                $output=[IO.File]::Open($dst,[IO.FileMode]::CreateNew)
                try { $sourceStream.CopyTo($output) } finally { $output.Dispose() }
            } finally { $sourceStream.Dispose() }
        }
    } finally { $archive.Dispose() }
    $report.licenses=@($licenses.ToArray())
    $report.licenseReview='PENDING_MANUAL_REVIEW'
    $stage='catalog_and_members'
    $infs=@(Get-ChildItem -LiteralPath $extract -Recurse -File -Filter '*.inf')
    $cats=@(Get-ChildItem -LiteralPath $extract -Recurse -File -Filter '*.cat')
    $bins=@(Get-ChildItem -LiteralPath $extract -Recurse -File | Where-Object {$_.Extension -in @('.dll','.sys')})
    if ($infs.Count -ne 1 -or $cats.Count -ne 1 -or $bins.Count -lt 1) { throw 'D5_R15_PACKAGE_LAYOUT_REVIEW_REQUIRED' }
    $inf=$infs[0]; $cat=$cats[0]
    $infText=Get-Content -LiteralPath $inf.FullName -Raw
    if ($infText -notmatch '(?i)NTamd64' -or $infText -notmatch '(?im)^\s*Class\s*=\s*Display\s*(?:;.*)?$' -or
        $infText -notmatch ('(?im)^\s*CatalogFile(?:\.NTamd64)?\s*=\s*"?'+[regex]::Escape($cat.Name)+'"?\s*(?:;.*)?$')) { throw 'D5_R15_INF_REVIEW_REQUIRED' }
    $report.infDriverVersion=[regex]::Match($infText,'(?im)^\s*DriverVer\s*=\s*([0-9., /]+)').Groups[1].Value.Trim()
    $report.infName=$inf.Name; $report.catalogName=$cat.Name
    $sig=Get-AuthenticodeSignature -LiteralPath $cat.FullName
    $report.catalogStatus=[string]$sig.Status
    if ($sig.Status -ne 'Valid' -or $null -eq $sig.SignerCertificate) { throw 'D5_R15_CATALOG_UNTRUSTED' }
    $report.catalogSigner=$sig.SignerCertificate.Subject
    $report.catalogThumbprint=$sig.SignerCertificate.Thumbprint
    $report.catalogIssuer=$sig.SignerCertificate.Issuer
    $chain=[Security.Cryptography.X509Certificates.X509Chain]::new()
    try {
        $chain.ChainPolicy.RevocationMode=[Security.Cryptography.X509Certificates.X509RevocationMode]::Online
        $chain.ChainPolicy.UrlRetrievalTimeout=[TimeSpan]::FromSeconds(15)
        $report.chainBuild=$chain.Build($sig.SignerCertificate)
        $report.chainSubjects=@($chain.ChainElements | ForEach-Object { $_.Certificate.Subject })
        $report.chainStatus=@($chain.ChainStatus | ForEach-Object { [string]$_.Status })
    } finally { $chain.Dispose() }
    Write-Host ('D5_R15_CATALOG_SIGNER='+$report.catalogSigner)
    Write-Host ('D5_R15_OBSERVED_PACKAGE_SHA256='+$report.sha256)
    if ($sig.SignerCertificate.Subject -notmatch '(?i)(Microsoft Windows Hardware Compatibility Publisher|Microsoft Windows Hardware Compatibility)') { throw 'D5_R15_MICROSOFT_PUBLISHER_REQUIRED' }
    $sdk=Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Windows Kits\10\bin'
    $tools=@(Get-ChildItem -LiteralPath $sdk -Directory | Where-Object {$_.Name -match '^\d+\.\d+\.\d+\.\d+$'} | Sort-Object {[version]$_.Name} -Descending | ForEach-Object {Join-Path $_.FullName 'x64\signtool.exe'} | Where-Object {Test-Path -LiteralPath $_ -PathType Leaf})
    if ($tools.Count -lt 1) { throw 'D5_R15_SIGNTOOL_MISSING' }
    $signTool=$tools[0]
    # Inventory every architecture rather than assuming the distribution is AMD64-only.
    # This is a diagnostic run: no file is excluded from inspection and nothing is installed.
    $report.infArchitectureMap=@()
    $section=''
    foreach ($line in ($infText -split '\r?\n')) {
        $clean=($line -replace ';.*$','').Trim()
        if ($clean -match '^\[([^\]]+)\]$') { $section=$Matches[1]; continue }
        if ($clean.Length -gt 0 -and ($section -match '^(Manufacturer|SourceDisksFiles(?:\..*)?|SourceDisksNames(?:\..*)?)$' -or $clean -match '^(CopyFiles|ServiceBinary|UmdfService|UmdfServiceOrder|Include|Needs)\s*=' -or $section -match '(?i)(amd64|x86|arm64)')) {
            $report.infArchitectureMap+=@([ordered]@{section=$section;entry=$clean})
        }
    }
    if ($report.infArchitectureMap.Count -gt 250) { throw 'D5_R15_INF_INVENTORY_CAP' }
    $report.inventory=@()
    $report.memberChecks=@()
    foreach ($bin in $bins) {
        $stream=[IO.File]::OpenRead($bin.FullName)
        try {
            $br=[IO.BinaryReader]::new($stream)
            if ($br.ReadUInt16() -ne 0x5a4d) { throw 'D5_R15_PE_HEADER' }
            $stream.Position=0x3c; $offset=$br.ReadInt32()
            if ($offset -lt 64 -or $offset -gt $stream.Length-6) { throw 'D5_R15_PE_OFFSET' }
            $stream.Position=$offset
            if ($br.ReadUInt32() -ne 0x4550) { throw 'D5_R15_PE_SIGNATURE' }
            $machine=$br.ReadUInt16()
        } finally { $stream.Dispose() }
        $relative=[IO.Path]::GetRelativePath($extract,$bin.FullName)
        $report.inventory+=@([ordered]@{path=$relative;machine=('0x{0:X4}' -f $machine);sha256=(Get-FileHash -LiteralPath $bin.FullName -Algorithm SHA256).Hash.ToLowerInvariant()})
    }
    foreach ($member in @($inf)+$bins) {
        $relative=[IO.Path]::GetRelativePath($extract,$member.FullName)
        # Preserve native exit code and timestamp verification evidence for each member.
        $ErrorActionPreference='Continue'
        try {
            $result=@(& $signTool verify /v /kp /c $cat.FullName $member.FullName 2>&1 | ForEach-Object { "$_" })
            $rc=$LASTEXITCODE
        } finally { $ErrorActionPreference='Stop' }
        $report.memberChecks+=@([ordered]@{path=$relative;exitCode=$rc;output=@($result | Select-Object -Last 45)})
        Write-Host ('D5_R15_MEMBER_CHECK '+$relative+' RC='+$rc)
    }
    $report.amd64Count=@($report.inventory | Where-Object {$_.machine -eq '0x8664'}).Count
    $report.nonAmd64Count=@($report.inventory | Where-Object {$_.machine -ne '0x8664'}).Count
    $report.packageQualified=$false
    $report.compatibility='UNTESTED_INSTALLATION_AND_TOPOLOGY'
    $report.failureStage='architecture_scope_and_license_review'
    Write-Host 'D5_R15_INVENTORY_COMPLETE_REVIEW_REQUIRED'
    throw 'D5_R15_HOLD_ARCHITECTURE_SCOPE_AND_LICENSE_REVIEW'
} catch {
    $report.failureStage=$stage
    Write-Host ('D5_R15_PREFLIGHT_HOLD stage='+$stage+' type='+$_.Exception.GetType().Name)
    throw
} finally {
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
    $report.cleanup=!(Test-Path -LiteralPath $root)
    $report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $runner 'd5-r15-topology-preflight.json') -Encoding utf8NoBOM
    if (!$report.cleanup) { throw 'D5_R15_PREFLIGHT_CLEANUP_FAILED' }
}
Write-Host 'D5_R15_NO_INSTALL_NO_DISPLAY_CHANGE_PASS'
