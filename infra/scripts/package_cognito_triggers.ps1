# Windows equivalent of package_cognito_triggers.sh. Builds infra/.build/cognito_triggers (Terraform zips it):
# gateway/cognito_triggers.py + common/ + psycopg wheels for Lambda python3.12 x86_64. Uploads nothing.
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$out = Join-Path $root "infra\.build\cognito_triggers"
if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force "$out\gateway", "$out\common" | Out-Null
Copy-Item "$root\gateway\cognito_triggers.py" "$out\gateway\"
New-Item -ItemType File -Force "$out\gateway\__init__.py" | Out-Null
Copy-Item "$root\common\__init__.py", "$root\common\settings.py", "$root\common\db.py", "$root\common\secrets.py" "$out\common\"
python -m pip install --quiet --target $out --platform manylinux2014_x86_64 --implementation cp `
  --python-version 3.12 --only-binary=:all: "psycopg[binary]>=3.2"
if ($LASTEXITCODE -ne 0) { throw "pip install for the trigger package failed" }
Write-Host "Built $out"
