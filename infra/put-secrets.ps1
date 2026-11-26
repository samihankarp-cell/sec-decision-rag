# Copies the 4 runtime secrets from the repo's .env into AWS SSM Parameter Store (SecureString).
# Windows PowerShell 5.1 compatible. Prints parameter NAMES only, never values.
#   Run from the repo folder:   .\infra\put-secrets.ps1
$ErrorActionPreference = "Stop"
$Profile_ = "redstone"
$Region   = "us-east-2"
$Account  = "054317483721"

$EnvFile = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
if (-not (Test-Path $EnvFile)) { throw ".env not found at $EnvFile" }

$who = aws sts get-caller-identity --profile $Profile_ --query Account --output text
if ($who.Trim() -ne $Account) { throw "Wrong AWS account '$who' (expected $Account). Run: aws login --profile redstone" }

# .env name -> SSM parameter
$map = [ordered]@{
  "GEMINI_API_KEY"               = "/secrag/gemini-api-key"
  "NVIDIA_API_KEY_1"             = "/secrag/nvidia-api-key-1"
  "NVIDIA_API_KEY_2"             = "/secrag/nvidia-api-key-2"
  "NEON_DATABASE_URL_UNPOOLED"   = "/secrag/database-url"
}

$vals = @{}
foreach ($line in Get-Content $EnvFile) {
  if ($line -match '^\s*([A-Za-z0-9_]+)\s*=\s*(.*)$') {
    $v = $Matches[2].Trim()
    if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) {
      $v = $v.Substring(1, $v.Length - 2)
    }
    $vals[$Matches[1]] = $v
  }
}

foreach ($k in $map.Keys) {
  if (-not $vals.ContainsKey($k) -or [string]::IsNullOrWhiteSpace($vals[$k])) { throw "$k is missing or empty in .env" }
}

foreach ($k in $map.Keys) {
  $name = $map[$k]
  # the value goes through a temp file so it never appears on a command line or in the console
  $tmp = [System.IO.Path]::GetTempFileName()
  try {
    [System.IO.File]::WriteAllText($tmp, $vals[$k], (New-Object System.Text.UTF8Encoding($false)))
    $null = aws ssm put-parameter --name $name --type SecureString --overwrite `
      --value ("file://" + ($tmp -replace '\', '/')) --profile $Profile_ --region $Region
    if ($LASTEXITCODE -ne 0) { throw "put-parameter failed for $name" }
    Write-Host "stored $name"
  } finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
  }
}
Write-Host "Done. 4 parameters stored."
