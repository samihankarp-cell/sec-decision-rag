# Builds the secrag image (linux/amd64), pushes it to ECR, and writes infra/image.auto.tfvars so the
# next `terraform plan/apply` uses it. Windows PowerShell 5.1 compatible. Run from anywhere.
#   .\infra\build_and_push.ps1            # build + push
#   .\infra\build_and_push.ps1 -BuildOnly # build locally only (no AWS calls)
param([switch]$BuildOnly)
$ErrorActionPreference = "Stop"
$Profile_ = "redstone"
$Region   = "us-east-2"
$Account  = "054317483721"
$Repo     = "secrag-agent"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$sha = (git rev-parse --short HEAD).Trim()
$status = git status --porcelain -- src config infra
if ($status) { $sha = "$sha-dirty" }
$registry = "$Account.dkr.ecr.$Region.amazonaws.com"
$image = "$registry/${Repo}:$sha"

Write-Host "Building $image (one image at a time; this is the heavy step)"
docker build --platform linux/amd64 --provenance=false --sbom=false -f infra/Dockerfile -t $image .
if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
if ($BuildOnly) { Write-Host "Built $image (not pushed)"; exit 0 }

$who = aws sts get-caller-identity --profile $Profile_ --query Account --output text
if ($who.Trim() -ne $Account) { throw "Wrong AWS account '$who' (expected $Account). Stop." }

# Docker Desktop's Windows credential store rejects the large ECR token ("stub received bad data"),
# so the login goes into a throwaway copy of the docker config that has no credential store.
$oldCfg = $env:DOCKER_CONFIG
$tmpCfg = Join-Path $env:TEMP ("secrag-docker-" + [guid]::NewGuid().ToString())
$tokenFile = Join-Path $env:TEMP ("secrag-token-" + [guid]::NewGuid().ToString())
try {
  $srcCfg = if ($oldCfg) { $oldCfg } else { Join-Path $env:USERPROFILE ".docker" }
  New-Item -ItemType Directory -Path $tmpCfg | Out-Null
  Copy-Item (Join-Path $srcCfg "config.json") $tmpCfg
  if (Test-Path (Join-Path $srcCfg "contexts")) {   # keeps the Docker Desktop connection
    $null = robocopy (Join-Path $srcCfg "contexts") (Join-Path $tmpCfg "contexts") /E /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { throw "could not copy docker contexts" }
  }
  $cfgFile = Join-Path $tmpCfg "config.json"
  $cfg = Get-Content $cfgFile -Raw | ConvertFrom-Json
  $cfg.PSObject.Properties.Remove("credsStore")
  $cfg.PSObject.Properties.Remove("credHelpers")
  [System.IO.File]::WriteAllText($cfgFile, ($cfg | ConvertTo-Json -Depth 10), (New-Object System.Text.UTF8Encoding($false)))
  $env:DOCKER_CONFIG = $tmpCfg

  # token -> file with no trailing newline -> docker's stdin (never printed, never on a command line)
  $pw = (aws ecr get-login-password --profile $Profile_ --region $Region | Out-String).Trim()
  if (-not $pw) { throw "could not get an ECR token" }
  [System.IO.File]::WriteAllText($tokenFile, $pw, (New-Object System.Text.UTF8Encoding($false)))
  cmd /c "docker login --username AWS --password-stdin $registry < `"$tokenFile`""
  if ($LASTEXITCODE -ne 0) { throw "ECR login failed" }
  docker push $image
  if ($LASTEXITCODE -ne 0) { throw "docker push failed" }
} finally {
  $env:DOCKER_CONFIG = $oldCfg
  Remove-Item $tokenFile -Force -ErrorAction SilentlyContinue
  Remove-Item $tmpCfg -Recurse -Force -ErrorAction SilentlyContinue
}

Set-Content -Path (Join-Path $PSScriptRoot "image.auto.tfvars") -Value "image_uri = `"$image`"" -Encoding ASCII
Write-Host "Pushed $image"
Write-Host "Wrote infra/image.auto.tfvars"
