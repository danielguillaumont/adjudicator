# Local check: must pass before every push. Mirrors CI.
# Works in Windows PowerShell 5.1 and PowerShell 7.
# Usage: ./scripts/check.ps1            (full check)
#        ./scripts/check.ps1 -ApiOnly | -WebOnly
[CmdletBinding()]
param(
    [switch]$ApiOnly,
    [switch]$WebOnly
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot

$Python = Join-Path $Root 'apps\api\.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { $Python = 'python' }

function Invoke-Step {
    param([string]$Name, [scriptblock]$Command)
    Write-Host ""
    Write-Host "==> $Name" -ForegroundColor Cyan
    & $Command
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED: $Name" -ForegroundColor Red
        exit $LASTEXITCODE
    }
}

Invoke-Step 'Name check' { & $Python (Join-Path $Root 'scripts\ci\check_names.py') }

if (-not $WebOnly) {
    Push-Location (Join-Path $Root 'apps\api')
    try {
        Invoke-Step 'ruff check' { & $Python -m ruff check --output-format concise . ..\..\scripts }
        Invoke-Step 'ruff format' { & $Python -m ruff format --check . ..\..\scripts }
        Invoke-Step 'mypy' { & $Python -m mypy adjudicator }
        Invoke-Step 'catalogs' { & $Python -m adjudicator.cli catalog validate }
        Invoke-Step 'pytest' { & $Python -m pytest -q }
        Invoke-Step 'bandit' { & $Python -m bandit -q -c pyproject.toml -r adjudicator }
        Invoke-Step 'pip-audit' { & $Python -m pip_audit -r requirements.txt }
    }
    finally { Pop-Location }
}

if (-not $WebOnly) {
    # The collector's Pester tests (Pester 5.7.1 is downloaded once into .tools, hash-checked).
    $shell = if (Get-Command pwsh -ErrorAction SilentlyContinue) { 'pwsh' } else { 'powershell' }
    Invoke-Step 'collector (Pester)' { & $shell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'collectors/tests/Run-Tests.ps1') -Install }
}

if (-not $ApiOnly) {
    Push-Location (Join-Path $Root 'apps\web')
    try {
        Invoke-Step 'eslint' { npm run -s lint }
        Invoke-Step 'web tests' { npm test }
        Invoke-Step 'next build' { npm run -s build }
        Invoke-Step 'npm audit' { npm audit --omit=dev }
    }
    finally { Pop-Location }
}

Write-Host ""
Write-Host 'All checks passed.' -ForegroundColor Green
