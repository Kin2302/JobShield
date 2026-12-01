param(
    [string]$VmHost,
    [string]$VmUser,
    [string]$SshKey,
    [string]$AppDir,
    [string]$Domain,
    [switch]$SkipGitCheck,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo 'services/ai/.venv/Scripts/python.exe'
$localConfig = Join-Path $repo '.env.deploy.local'

$cfg = @{
    AZURE_VM_HOST    = '172.197.177.206'
    AZURE_VM_USER    = 'azureuser'
    AZURE_SSH_KEY    = Join-Path $env:USERPROFILE '.ssh\vm-jobshield_key.pem'
    AZURE_APP_DIR    = '~/JobShield'
    JOBSHIELD_DOMAIN = 'jobshield.tech'
}

if (Test-Path -LiteralPath $localConfig) {
    Get-Content -LiteralPath $localConfig | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith('#') -and $line -match '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            $cfg[$matches[1]] = $matches[2].Trim()
        }
    }
}

if (-not $VmHost) { $VmHost = $cfg['AZURE_VM_HOST'] }
if (-not $VmUser) { $VmUser = $cfg['AZURE_VM_USER'] }
if (-not $SshKey) { $SshKey = $cfg['AZURE_SSH_KEY'] }
if (-not $AppDir) { $AppDir = $cfg['AZURE_APP_DIR'] }
if (-not $Domain) { $Domain = $cfg['JOBSHIELD_DOMAIN'] }

if (-not (Test-Path -LiteralPath $SshKey)) {
    throw "Khong tim thay SSH key tai '$SshKey'. Hay cau hinh .env.deploy.local hoac truyen -SshKey."
}

$expandedAppDir = if ($AppDir -eq '~') {
    '$HOME'
} elseif ($AppDir.StartsWith('~/')) {
    '$HOME/' + $AppDir.Substring(2)
} else {
    $AppDir
}

Push-Location $repo
try {
    if (-not $SkipGitCheck) {
        $branch = (git rev-parse --abbrev-ref HEAD).Trim()
        if ($branch -ne 'main') {
            throw "Chi deploy tu nhanh 'main' (hien tai: '$branch')."
        }
        $dirty = git status --porcelain
        if ($dirty) {
            throw 'Working tree dang co thay doi chua commit. Hay commit va push len origin/main truoc khi deploy.'
        }
        git fetch origin main --quiet
        $localSha = (git rev-parse HEAD).Trim()
        $remoteSha = (git rev-parse origin/main).Trim()
        if ($localSha -ne $remoteSha) {
            throw "HEAD ($localSha) chua dong bo voi origin/main ($remoteSha). Hay git push origin main truoc."
        }
    }

    $remoteTemplate = @'
set -euo pipefail
cd "__APP_DIR__"
if [ ! -f models/v4/jobshield-xlmr-v4/model_meta.json ]; then
  echo 'ERROR: Thieu model weights models/v4/jobshield-xlmr-v4/ tren Azure VM.' >&2
  exit 1
fi
if [ -d "$HOME/.docker" ] && [ ! -w "$HOME/.docker" -o -e "$HOME/.docker/buildx/.lock" -a ! -w "$HOME/.docker/buildx/.lock" ]; then
  sudo -n chown -R "$(id -un):$(id -gn)" "$HOME/.docker" 2>/dev/null || true
fi
DOCKER_CMD="docker"
if ! docker info >/dev/null 2>&1 && sudo -n docker info >/dev/null 2>&1; then
  DOCKER_CMD="sudo docker"
fi
git fetch origin --prune
git checkout main
git pull --ff-only origin main
if [ ! -f .env ]; then
  echo 'WARNING: Chua co file .env tren VM (neu can Google Forms hay tao .env tu .env.example).'
fi
export JOBSHIELD_DOMAIN="__DOMAIN__"
$DOCKER_CMD compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d
for i in $(seq 1 36); do
  if $DOCKER_CMD compose -f docker-compose.yml -f docker-compose.prod.yml ps --format json | grep -q '"Health":"unhealthy"'; then
    echo 'ERROR: Co container unhealthy.' >&2
    $DOCKER_CMD compose -f docker-compose.yml -f docker-compose.prod.yml ps
    exit 1
  fi
  if curl -fsSk --resolve "__DOMAIN__:443:127.0.0.1" "https://__DOMAIN__/health" >/dev/null 2>&1 || curl -fsS http://127.0.0.1:80/health >/dev/null 2>&1; then
    break
  fi
  sleep 5
done
$DOCKER_CMD compose -f docker-compose.yml -f docker-compose.prod.yml ps
'@

    $remoteCmd = $remoteTemplate.Replace('__APP_DIR__', $expandedAppDir).Replace('__DOMAIN__', $Domain) -replace "`r`n", "`n"
    $remoteB64 = [Convert]::ToBase64String([System.Text.UTF8Encoding]::new($false).GetBytes($remoteCmd))
    $target = "$VmUser@$VmHost"

    if ($DryRun) {
        Write-Host "[DryRun] Se SSH toi $target, pull main trong $AppDir, rebuild prod cho https://$Domain va chay test_live_smoke.py" -ForegroundColor Yellow
        Write-Host $remoteCmd
        exit 0
    }

    Write-Host "=== 1. Dong bo ma nguon & rebuild Production tren $target ===" -ForegroundColor Cyan
    & ssh -i $SshKey -o StrictHostKeyChecking=accept-new $target "echo '$remoteB64' | base64 -d | bash"
    if ($LASTEXITCODE -ne 0) {
        throw "SSH deploy that bai voi ma loi $LASTEXITCODE"
    }

    Write-Host "`n=== 2. Kiem chung Live Smoke Test (khong dot 429) tai https://$Domain ===" -ForegroundColor Cyan
    $prevUrl = $env:JOBSHIELD_BASE_URL
    $prevReq = $env:JOBSHIELD_REQUIRE_LIVE
    $env:JOBSHIELD_BASE_URL = "https://$Domain"
    $env:JOBSHIELD_REQUIRE_LIVE = '1'
    try {
        & $python -m pytest (Join-Path $repo 'tests/test_live_smoke.py') -v
        if ($LASTEXITCODE -ne 0) {
            throw 'Live smoke test tren Azure that bai.'
        }
    } finally {
        $env:JOBSHIELD_BASE_URL = $prevUrl
        $env:JOBSHIELD_REQUIRE_LIVE = $prevReq
    }

    Write-Host "`nDeploy & kiem chung thanh cong: https://$Domain" -ForegroundColor Green
} finally {
    Pop-Location
}
