# Copy secrets from .env.cloud into SSM SecureString parameters (/docksaarthi/*). Values are never printed.
#   $env:AWS_PROFILE = "docksaarthi-tf"; .\infra\scripts\put_secrets.ps1
param([string]$EnvFile = ".env.cloud", [string]$Region = "ap-south-1")
$ErrorActionPreference = "Stop"
$map = [ordered]@{ DATABASE_URL = "database_url"; OPENROUTER_API_KEY = "openrouter_api_key";
                   LANGSMITH_API_KEY = "langsmith_api_key"; CLOUDFRONT_SECRET = "cloudfront_origin_secret";
                   GEOAPIFY_API_KEY = "geoapify_api_key" }
$lines = Get-Content $EnvFile
foreach ($k in $map.Keys) {
  $line = $lines | Where-Object { $_ -match "^$k=" } | Select-Object -First 1
  $v = if ($line) { $line.Substring($k.Length + 1).Trim() } else { "" }
  if (-not $v -or $v -match "FILL_ME|PASTE_|dummy") { Write-Host "skip $k (empty or placeholder)"; continue }
  $name = "/docksaarthi/$($map[$k])"
  $tmp = New-TemporaryFile
  try {
    [IO.File]::WriteAllText($tmp, $v)   # value via file, so it never appears in the process list or history
    aws ssm put-parameter --region $Region --name $name --type SecureString --overwrite --value "file://$tmp" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "failed: $name" }
    Write-Host "set $name"
  } finally { Remove-Item $tmp -Force }
}
