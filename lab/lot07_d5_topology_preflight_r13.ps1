# Read-only supply-chain preflight. Never install/load a driver, import a cert,
# change display settings, edit the registry, reboot, or execute downloaded code.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_REPOSITORY -ne 'lafabriquedapollon-cpu/DC_MVP-' -or
    $env:GITHUB_REF_NAME -ne 'qualification/lot07-d5-r1-20261215' -or
    $env:GITHUB_SHA -notmatch '^[a-f0-9]{40}$' -or (git rev-parse HEAD) -ne $env:GITHUB_SHA) { throw 'D5_R17_SCOPE_REFUSED' }
$runner=(Resolve-Path -LiteralPath $env:RUNNER_TEMP).Path
$root=Join-Path $runner ('dc-d5-r17-topology-preflight-'+[Guid]::NewGuid().ToString('N'))
$report=[ordered]@{head=$env:GITHUB_SHA;scope='READ_ONLY_DRIVER_PACKAGE_PREFLIGHT';driverInstalled=$false;displayChanged=$false;physical=$false;clinical=$false;packageQualified=$false}
$stage='baseline'
try {
    Add-Type -AssemblyName System.Windows.Forms
    $report.osBuild=(Get-CimInstance Win32_OperatingSystem).BuildNumber
    $report.monitorCount=[System.Windows.Forms.Screen]::AllScreens.Count
    $report.architecture=$env:PROCESSOR_ARCHITECTURE
    if ($report.architecture -ne 'AMD64') { throw 'D5_R17_ARCH_REFUSED' }
    Write-Host ('D5_R17_BASELINE_MONITORS='+$report.monitorCount)
    $stage='vendor_download'
    # First observation of exact bytes from vendor HTTPS URL; no published immutable digest assumed.
    $url='https://www.amyuni.com/downloads/usbmmidd_v2.zip'
    $report.sourceUrl=$url
    $report.publisherDigestAvailable=$false
    New-Item -ItemType Directory -Path $root | Out-Null
    $zip=Join-Path $root 'candidate.zip'
    $response=Invoke-WebRequest -Uri $url -OutFile $zip -PassThru -MaximumRedirection 0 -TimeoutSec 90
    if ($response.StatusCode -ne 200 -or (Get-Item -LiteralPath $zip).Length -le 0 -or (Get-Item -LiteralPath $zip).Length -gt 52428800) { throw 'D5_R17_DOWNLOAD_REFUSED' }
    $report.sha256=(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    $report.bytes=(Get-Item -LiteralPath $zip).Length
    if ($report.sha256 -cne '629b51e9944762bae73948171c65d09a79595cf4c771a82ebc003fbba5b24f51') { throw 'D5_R17_PINNED_HASH_MISMATCH' }
    $stage='archive_inventory'
    $extract=Join-Path $root 'archive'
    New-Item -ItemType Directory -Path $extract | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $licenses=[Collections.Generic.List[object]]::new()
    $report.archiveFiles=@()
    $report.vendorInstructionIndicators=@()
    $archive=[IO.Compression.ZipFile]::OpenRead($zip)
    try {
        if ($archive.Entries.Count -gt 300) { throw 'D5_R17_ARCHIVE_ENTRY_CAP' }
        $total=0L; $seen=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        foreach ($entry in $archive.Entries) {
            $relative=$entry.FullName.Replace('\','/').TrimEnd('/')
            if ($relative -notmatch '^[A-Za-z0-9_. /()-]+$' -or $relative -match '(^|/)\.\.?(/|$)' -or $relative.StartsWith('/') -or !$seen.Add($relative)) { throw 'D5_R17_ARCHIVE_PATH_REFUSED' }
            $total+=$entry.Length
            if ($total -gt 134217728) { throw 'D5_R17_ARCHIVE_SIZE_CAP' }
            if ($entry.FullName.EndsWith('/')) { continue }
            $ext=[IO.Path]::GetExtension($relative).ToLowerInvariant()
            $report.archiveFiles+=@([ordered]@{path=$relative;bytes=$entry.Length})
            if ([IO.Path]::GetFileName($relative) -in @('idd_instructions.txt','usbmmidd.bat')) {
                if ($entry.Length -gt 65536) { throw 'D5_R17_INSTRUCTIONS_CAP' }
                $reader=[IO.StreamReader]::new($entry.Open())
                try { $instructionText=$reader.ReadToEnd() } finally { $reader.Dispose() }
                # Publish only factual keyword indicators, not vendor instructions or scripts.
                $indicators=@()
                foreach ($term in @('deviceinstaller64','deviceinstaller','enable','disable','install','remove','pnputil','devgen','devcon','advertisement','browser')) {
                    if ($instructionText -match ('(?i)\b'+[regex]::Escape($term)+'\b')) { $indicators+=@($term) }
                }
                $report.vendorInstructionIndicators+=@([ordered]@{path=$relative;indicators=$indicators})
            }
            if ([IO.Path]::GetFileName($relative) -match '(?i)^licen[cs]e.*\.txt$') {
                if ($entry.Length -gt 65536) { throw 'D5_R17_LICENSE_SIZE_REFUSED' }
                $ls=$entry.Open()
                try {
                    $sha=[Security.Cryptography.SHA256]::Create()
                    try { $licenseHash=[Convert]::ToHexString($sha.ComputeHash($ls)).ToLowerInvariant() } finally { $sha.Dispose() }
                    if ($licenseHash -cne '44c73fc4110979899dbb5054662de581f7d4350939f19bb2d50574f613314ba2') { throw 'D5_R17_LICENSE_HASH_MISMATCH' }
                    $licenseStream=$entry.Open()
                    try {
                        $memory=[IO.MemoryStream]::new()
                        try { $licenseStream.CopyTo($memory); $licenseBytes=$memory.ToArray() } finally { $memory.Dispose() }
                    } finally { $licenseStream.Dispose() }
                    # Publicly downloadable license notice only; no driver binaries in artifacts.
                    $licenses.Add([ordered]@{name=$relative;sha256=$licenseHash;bytes=$entry.Length;noticeBase64=[Convert]::ToBase64String($licenseBytes)})
                } finally { $ls.Dispose() }
            }
            if ($ext -notin @('.inf','.cat','.dll','.sys','.exe')) { continue }
            $dst=[IO.Path]::GetFullPath((Join-Path $extract $relative))
            if (!$dst.StartsWith($extract+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'D5_R17_ARCHIVE_ESCAPE' }
            New-Item -ItemType Directory -Path (Split-Path -Parent $dst) -Force | Out-Null
            $sourceStream=$entry.Open()
            try {
                $output=[IO.File]::Open($dst,[IO.FileMode]::CreateNew)
                try { $sourceStream.CopyTo($output) } finally { $output.Dispose() }
            } finally { $sourceStream.Dispose() }
        }
    } finally { $archive.Dispose() }
    $report.licenses=@($licenses.ToArray())
    if ($report.licenses.Count -ne 1) { throw 'D5_R17_LICENSE_COUNT_REFUSED' }
    $report.licenseReview='PENDING_MANUAL_REVIEW'
    $stage='catalog_and_members'
    $infs=@(Get-ChildItem -LiteralPath $extract -Recurse -File -Filter '*.inf')
    $cats=@(Get-ChildItem -LiteralPath $extract -Recurse -File -Filter '*.cat')
    $bins=@(Get-ChildItem -LiteralPath $extract -Recurse -File | Where-Object {$_.Extension -in @('.dll','.sys')})
    if ($infs.Count -ne 1 -or $cats.Count -ne 1 -or $bins.Count -lt 1) { throw 'D5_R17_PACKAGE_LAYOUT_REVIEW_REQUIRED' }
    $inf=$infs[0]; $cat=$cats[0]
    $infText=Get-Content -LiteralPath $inf.FullName -Raw
    if ($infText -notmatch '(?i)NTamd64' -or $infText -notmatch '(?im)^\s*Class\s*=\s*Display\s*(?:;.*)?$' -or
        $infText -notmatch ('(?im)^\s*CatalogFile(?:\.NTamd64)?\s*=\s*"?'+[regex]::Escape($cat.Name)+'"?\s*(?:;.*)?$')) { throw 'D5_R17_INF_REVIEW_REQUIRED' }
    $report.infDriverVersion=[regex]::Match($infText,'(?im)^\s*DriverVer\s*=\s*([0-9., /]+)').Groups[1].Value.Trim()
    $report.infName=$inf.Name; $report.catalogName=$cat.Name
    $sig=Get-AuthenticodeSignature -LiteralPath $cat.FullName
    $report.catalogStatus=[string]$sig.Status
    if ($sig.Status -ne 'Valid' -or $null -eq $sig.SignerCertificate) { throw 'D5_R17_CATALOG_UNTRUSTED' }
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
    Write-Host ('D5_R17_CATALOG_SIGNER='+$report.catalogSigner)
    Write-Host ('D5_R17_OBSERVED_PACKAGE_SHA256='+$report.sha256)
    if ($sig.SignerCertificate.Subject -notmatch '(?i)(Microsoft Windows Hardware Compatibility Publisher|Microsoft Windows Hardware Compatibility)') { throw 'D5_R17_MICROSOFT_PUBLISHER_REQUIRED' }
    $sdk=Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Windows Kits\10\bin'
    $tools=@(Get-ChildItem -LiteralPath $sdk -Directory | Where-Object {$_.Name -match '^\d+\.\d+\.\d+\.\d+$'} | Sort-Object {[version]$_.Name} -Descending | ForEach-Object {Join-Path $_.FullName 'x64\signtool.exe'} | Where-Object {Test-Path -LiteralPath $_ -PathType Leaf})
    if ($tools.Count -lt 1) { throw 'D5_R17_SIGNTOOL_MISSING' }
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
    if ($report.infArchitectureMap.Count -gt 250) { throw 'D5_R17_INF_INVENTORY_CAP' }
    $report.inventory=@()
    $report.memberChecks=@()
    foreach ($bin in $bins) {
        $stream=[IO.File]::OpenRead($bin.FullName)
        try {
            $br=[IO.BinaryReader]::new($stream)
            if ($br.ReadUInt16() -ne 0x5a4d) { throw 'D5_R17_PE_HEADER' }
            $stream.Position=0x3c; $offset=$br.ReadInt32()
            if ($offset -lt 64 -or $offset -gt $stream.Length-6) { throw 'D5_R17_PE_OFFSET' }
            $stream.Position=$offset
            if ($br.ReadUInt32() -ne 0x4550) { throw 'D5_R17_PE_SIGNATURE' }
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
        Write-Host ('D5_R17_MEMBER_CHECK '+$relative+' RC='+$rc)
    }
    $report.amd64Count=@($report.inventory | Where-Object {$_.machine -eq '0x8664'}).Count
    $report.nonAmd64Count=@($report.inventory | Where-Object {$_.machine -ne '0x8664'}).Count
    $report.packageQualified=$false
    $report.compatibility='UNTESTED_INSTALLATION_AND_TOPOLOGY'
    if ($report.memberChecks.Count -ne 3 -or @($report.memberChecks | Where-Object {$_.exitCode -ne 0}).Count -ne 0) { throw 'D5_R17_CATALOG_MEMBER_CHECK_FAILED' }
    $amd=@($report.inventory | Where-Object {$_.path -eq 'usbmmidd_v2\x64\usbmmIdd.dll' -and $_.machine -eq '0x8664' -and $_.sha256 -ceq 'dc135d675127113915a7e5aa9fe57c84edad6be41d0890b265ef124ab26ea9e3'})
    if ($amd.Count -ne 1) { throw 'D5_R17_AMD64_IDENTITY_REFUSED' }
    $stage='auxiliary_inventory'
    $report.auxiliaries=@()
    foreach ($exe in @(Get-ChildItem -LiteralPath $extract -Recurse -File -Filter '*.exe')) {
        $stream=[IO.File]::OpenRead($exe.FullName)
        try {
            $br=[IO.BinaryReader]::new($stream)
            if ($br.ReadUInt16() -ne 0x5a4d) { throw 'D5_R17_AUX_PE_HEADER' }
            $stream.Position=0x3c; $offset=$br.ReadInt32()
            if ($offset -lt 64 -or $offset -gt $stream.Length-6) { throw 'D5_R17_AUX_PE_OFFSET' }
            $stream.Position=$offset
            if ($br.ReadUInt32() -ne 0x4550) { throw 'D5_R17_AUX_PE_SIGNATURE' }
            $machine=$br.ReadUInt16()
        } finally { $stream.Dispose() }
        $auth=Get-AuthenticodeSignature -LiteralPath $exe.FullName
        $ErrorActionPreference='Continue'
        try {
            $result=@(& $signTool verify /v /pa $exe.FullName 2>&1 | ForEach-Object { "$_" })
            $rc=$LASTEXITCODE
        } finally { $ErrorActionPreference='Stop' }
        $report.auxiliaries+=@([ordered]@{path=[IO.Path]::GetRelativePath($extract,$exe.FullName);machine=('0x{0:X4}' -f $machine);sha256=(Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256).Hash.ToLowerInvariant();authenticode=[string]$auth.Status;signer=$auth.SignerCertificate.Subject;timestampSigner=$auth.TimeStamperCertificate.Subject;signToolExit=$rc;output=@($result | Select-Object -Last 70);executed=$false})
    }
    $stage='native_tool_inventory'
    $report.nativeTools=@()
    $candidates=@()
    $pnputil=Join-Path $env:windir 'System32\pnputil.exe'
    if (Test-Path -LiteralPath $pnputil -PathType Leaf) { $candidates+=@(Get-Item -LiteralPath $pnputil) }
    $kits=Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Windows Kits\10\Tools'
    if (Test-Path -LiteralPath $kits -PathType Container) {
        $candidates+=@(Get-ChildItem -LiteralPath $kits -Recurse -File -Filter 'devgen.exe' -ErrorAction Stop | Where-Object {$_.FullName -match '(?i)\\x64\\'})
        $candidates+=@(Get-ChildItem -LiteralPath $kits -Recurse -File -Filter 'devcon.exe' -ErrorAction Stop | Where-Object {$_.FullName -match '(?i)\\x64\\'})
    }
    foreach ($candidate in $candidates) {
        $nativeSig=Get-AuthenticodeSignature -LiteralPath $candidate.FullName
        $report.nativeTools+=@([ordered]@{name=$candidate.Name;version=$candidate.VersionInfo.FileVersion;path=$candidate.FullName;sha256=(Get-FileHash -LiteralPath $candidate.FullName -Algorithm SHA256).Hash.ToLowerInvariant();status=[string]$nativeSig.Status;signer=$nativeSig.SignerCertificate.Subject;executed=$false})
    }
    $report.diagnosticComplete=$true
    $report.admission='HOLD_UNSIGNED_HELPERS_AND_ADVERTISEMENT_RISK'
    Write-Host 'D5_R17_DIAGNOSTIC_PASS_ADMISSION_HOLD'
} catch {
    $report.failureStage=$stage
    Write-Host ('D5_R17_PREFLIGHT_HOLD stage='+$stage+' type='+$_.Exception.GetType().Name)
    throw
} finally {
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
    $report.cleanup=!(Test-Path -LiteralPath $root)
    $report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $runner 'd5-r17-topology-preflight.json') -Encoding utf8NoBOM
    if (!$report.cleanup) { throw 'D5_R17_PREFLIGHT_CLEANUP_FAILED' }
}
Write-Host 'D5_R17_NO_INSTALL_NO_DISPLAY_CHANGE_PASS'
# Diagnostic job success is not package admission; unsigned helpers remain excluded.
exit 0
