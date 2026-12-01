param(
    [switch]$Live,
    [string]$BaseUrl = 'http://127.0.0.1:5173'
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo 'services/ai/.venv/Scripts/python.exe'
$results = [System.Collections.Generic.List[object]]::new()

function Resolve-NodeExe {
    $cmd = Get-Command node -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $fnmDir = Join-Path $env:APPDATA 'fnm\node-versions'
    if (Test-Path -LiteralPath $fnmDir) {
        $fnmNode = Get-ChildItem -Path $fnmDir -Filter 'node.exe' -Recurse -Depth 2 -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($fnmNode) {
            $env:PATH = "$($fnmNode.DirectoryName);$env:PATH"
            return $fnmNode.FullName
        }
    }
    throw 'Khong tim thay node.exe trong PATH hoac fnm.'
}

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
    Invoke-Check '1. Backend (.NET 10) Build & Tests' {
        dotnet test (Join-Path $repo 'backend/JobShield.slnx') -c Release
    }

    Invoke-Check '2. AI Service Unit & Contract Tests' {
        Push-Location (Join-Path $repo 'services/ai')
        try {
            & $python -m pytest tests/test_v4_core.py tests/test_analyze.py -v
        } finally {
            Pop-Location
        }
    }

    Invoke-Check '3. AI Golden Smoke (xlmr-v4 real model)' {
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

    Invoke-Check '4. Frontend Production Build' {
        $null = Resolve-NodeExe
        npm --prefix (Join-Path $repo 'frontend') run build
    }

    Invoke-Check '5. Frontend Playwright UI Flow (Mock API)' {
        $pwPython = $null
        foreach ($candidate in @($python, 'python')) {
            try {
                & $candidate -c "import playwright" 2>$null
                if ($LASTEXITCODE -eq 0) {
                    $pwPython = $candidate
                    break
                }
            } catch {
                # Try next Python interpreter
            }
        }
        if (-not $pwPython) {
            throw "Thieu goi 'playwright' trong Python. Cai bang: $python -m pip install playwright && $python -m playwright install chromium"
        }

        $nodeExe = Resolve-NodeExe
        $viteJs = Join-Path $repo 'frontend/node_modules/vite/bin/vite.js'
        $previewProc = Start-Process -FilePath $nodeExe `
            -ArgumentList "`"$viteJs`" preview --host 127.0.0.1 --port 4173 --strictPort" `
            -WorkingDirectory (Join-Path $repo 'frontend') `
            -WindowStyle Hidden -PassThru
        try {
            $ready = $false
            for ($i = 0; $i -lt 30; $i++) {
                if ($previewProc.HasExited) { throw 'Vite preview thoat som.' }
                try {
                    $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:4173' -TimeoutSec 2 -UseBasicParsing
                    if ($resp.StatusCode -eq 200) { $ready = $true; break }
                } catch {
                    Start-Sleep -Milliseconds 300
                }
            }
            if (-not $ready) { throw 'Vite preview khong san sang tai http://127.0.0.1:4173' }

            $prevWebUrl = $env:JOBSHIELD_WEB_URL
            $env:JOBSHIELD_WEB_URL = 'http://127.0.0.1:4173'
            try {
                & $pwPython -m unittest (Join-Path $repo 'tests/test_frontend_flow.py') -v
            } finally {
                $env:JOBSHIELD_WEB_URL = $prevWebUrl
            }
        } finally {
            if ($previewProc -and -not $previewProc.HasExited) {
                Stop-Process -Id $previewProc.Id -Force -ErrorAction SilentlyContinue
            }
        }
    }

    if ($Live) {
        $prevUrl = $env:JOBSHIELD_BASE_URL
        $prevReq = $env:JOBSHIELD_REQUIRE_LIVE
        $env:JOBSHIELD_BASE_URL = $BaseUrl
        $env:JOBSHIELD_REQUIRE_LIVE = '1'
        try {
            Invoke-Check '6. Live E2E & Safe Smoke (Docker :5173)' {
                & $python -m pytest (Join-Path $repo 'tests/test_demo.py') (Join-Path $repo 'tests/test_live_smoke.py') -v
            }

            Invoke-Check '7. Live Security 4-Layer Audit (Docker, 429 LAST)' {
                & $python -m pytest (Join-Path $repo 'tests/security/test_security_live.py') -v
            }
        } finally {
            $env:JOBSHIELD_BASE_URL = $prevUrl
            $env:JOBSHIELD_REQUIRE_LIVE = $prevReq
        }
    }
} finally {
    Pop-Location
}

Write-Host "`n================ TONG KET KIEM THU ================" -ForegroundColor White
foreach ($r in $results) {
    $color = if ($r.Status -eq 'PASS') { 'Green' } else { 'Red' }
    Write-Host ("[{0}] {1,-52} ({2}s)" -f $r.Status, $r.Name, $r.Duration) -ForegroundColor $color
}

$failed = @($results | Where-Object { $_.Status -ne 'PASS' }).Count
if ($failed -gt 0) {
    exit 1
}
exit 0
