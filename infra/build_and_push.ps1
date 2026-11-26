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

# the password goes straight from aws to docker; it is never printed
aws ecr get-login-password --profile $Profile_ --region $Region | docker login --username AWS --password-stdin $registry
if ($LASTEXITCODE -ne 0) { throw "ECR login failed" }
docker push $image
if ($LASTEXITCODE -ne 0) { throw "docker push failed" }

Set-Content -Path (Join-Path $PSScriptRoot "image.auto.tfvars") -Value "image_uri = `"$image`"" -Encoding ASCII
Write-Host "Pushed $image"
Write-Host "Wrote infra/image.auto.tfvars"
