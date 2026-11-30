<#
.SYNOPSIS
    Runs the collector's Pester tests with the pinned Pester version.

.DESCRIPTION
    Pester 5.7.1 is required (Windows PowerShell ships 3.4, which is too old).
    With -Install, a missing Pester 5.7.1 is downloaded once from the PowerShell
    Gallery, checked against a pinned SHA-256, and kept in .tools/Modules
    (git-ignored).

    Windows PowerShell:  powershell -NoProfile -File collectors/tests/Run-Tests.ps1 -Install
    PowerShell 7:        pwsh -NoProfile -File collectors/tests/Run-Tests.ps1 -Install
#>
param([switch]$Install)

$ErrorActionPreference = 'Stop'
$pesterVersion = '5.7.1'
# SHA-256 of https://www.powershellgallery.com/api/v2/package/Pester/5.7.1
$pesterSha256 = '4a27904c6814a5fbe4758f8e49861f6a1994aee77b71165a5c43c0371ba6c580'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$tools = Join-Path (Join-Path $root '.tools') 'Modules'
$local = Join-Path (Join-Path $tools 'Pester') $pesterVersion

$available = Get-Module -ListAvailable -Name Pester | Where-Object { $_.Version -eq [version]$pesterVersion }
if (-not $available -and -not (Test-Path -LiteralPath $local)) {
    if (-not $Install) {
        Write-Error "Pester $pesterVersion is not installed. Run this script with -Install, or: Install-Module Pester -RequiredVersion $pesterVersion -Scope CurrentUser"
        exit 2
    }
    # Download the package itself (Windows PowerShell's old PowerShellGet can't bootstrap
    # NuGet non-interactively) and check it against the pinned SHA-256 before using it.
    if ([System.Net.ServicePointManager]::SecurityProtocol -ne 0) {
        [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor [System.Net.SecurityProtocolType]::Tls12
    }
    $download = Join-Path ([System.IO.Path]::GetTempPath()) "pester.$pesterVersion.zip"
    Invoke-WebRequest -UseBasicParsing -Uri "https://www.powershellgallery.com/api/v2/package/Pester/$pesterVersion" -OutFile $download
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $download).Hash.ToLowerInvariant()
    if ($actual -ne $pesterSha256) {
        Remove-Item -LiteralPath $download -Force
        Write-Error "The downloaded Pester package doesn't match the pinned SHA-256 ($actual). Nothing was installed."
        exit 2
    }
    New-Item -ItemType Directory -Force -Path $local | Out-Null
    Expand-Archive -LiteralPath $download -DestinationPath $local -Force
    Remove-Item -LiteralPath $download -Force
    foreach ($meta in @('_rels', 'package', '[Content_Types].xml', 'Pester.nuspec')) {
        Remove-Item -LiteralPath (Join-Path $local $meta) -Recurse -Force -ErrorAction SilentlyContinue
    }
}
if (Test-Path -LiteralPath $local) {
    Import-Module (Join-Path $local 'Pester.psd1') -Force
}
else {
    Import-Module Pester -RequiredVersion $pesterVersion -Force
}

$config = New-PesterConfiguration
$config.Run.Path = $PSScriptRoot
$config.Run.Exit = $true
$config.Output.Verbosity = 'Detailed'
Write-Output ("PowerShell {0} ({1}), Pester {2}" -f $PSVersionTable.PSVersion, $PSVersionTable.PSEdition, (Get-Module Pester).Version)
Invoke-Pester -Configuration $config
