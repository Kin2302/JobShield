param(
    [switch]$Live,
    [string]$BaseUrl = 'http://127.0.0.1:5173'
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo 'services/ai/.venv/Scripts/python.exe'
$results = [System.Collections.Generic.List[object]]::new()

function Invoke-Check {
    param(
        [string]$Name,
        [scriptblock]$Action
    )

    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $passed = $false
    try {
        & $Action
        if ($LASTEXITCODE -eq 0) {
            $passed = $true
        }
    } catch {
        Write-Host $_ -ForegroundColor Red
    }
    $sw.Stop()

    $results.Add([pscustomobject]@{
        Name     = $Name
        Status   = if ($passed) { 'PASS' } else { 'FAIL' }
        Duration = [math]::Round($sw.Elapsed.TotalSeconds, 2)
    })
}

Push-Location $repo
try {
    Invoke-Check 'Backend (.NET 10) Build & Tests' {
        dotnet test (Join-Path $repo 'backend/JobShield.slnx') -c Release
    }

    Invoke-Check 'AI Service Unit & Contract Tests' {
        Push-Location (Join-Path $repo 'services/ai')
        try {
            & $python -m pytest tests/test_v4_core.py tests/test_analyze.py -v
        } finally {
            Pop-Location
        }
    }

    Invoke-Check 'AI Golden Smoke (xlmr-v4 real model)' {
        Push-Location (Join-Path $repo 'services/ai')
        $prevRequire = $env:JOBSHIELD_REQUIRE_MODEL
        $env:JOBSHIELD_REQUIRE_MODEL = '1'
        try {
            & $python -m pytest tests/test_golden_smoke_v4.py -s -v
        } finally {
            $env:JOBSHIELD_REQUIRE_MODEL = $prevRequire
            Pop-Location
        }
    }

    Invoke-Check 'Frontend Production Build' {
        npm --prefix (Join-Path $repo 'frontend') run build
    }

    if ($Live) {
        $prevUrl = $env:JOBSHIELD_BASE_URL
        $env:JOBSHIELD_BASE_URL = $BaseUrl
        try {
            Invoke-Check 'Live E2E (Docker :5173)' {
                & $python -m pytest (Join-Path $repo 'tests/test_demo.py') -v
            }

            Invoke-Check 'Live Security 4-Layer Audit (Docker, 429 LAST)' {
                & $python -m pytest (Join-Path $repo 'tests/security/test_security_live.py') -v
            }
        } finally {
            $env:JOBSHIELD_BASE_URL = $prevUrl
        }
    }
} finally {
    Pop-Location
}

Write-Host "`n================ TONG KET KIEM THU ================" -ForegroundColor White
foreach ($r in $results) {
    $color = if ($r.Status -eq 'PASS') { 'Green' } else { 'Red' }
    Write-Host ("[{0}] {1,-50} ({2}s)" -f $r.Status, $r.Name, $r.Duration) -ForegroundColor $color
}

$failed = @($results | Where-Object { $_.Status -ne 'PASS' }).Count
if ($failed -gt 0) {
    exit 1
}
exit 0
