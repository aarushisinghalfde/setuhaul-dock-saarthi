<#
  Reset the Sydney (Sunlit) database to clean, real-dated demo data, then run every test and evaluation
  against it and publish the results to the console (Metrics -> Testing).

  Run from the repo root, AFTER the new code is deployed (git push -> Release workflow green):
    .\scripts\reset_and_evaluate.ps1                 # asks before wiping anything
    .\scripts\reset_and_evaluate.ps1 -SkipReset      # only run the tests and evaluations

  Needs: .env.sunlit (DATABASE_URL, OPENROUTER_API_KEY, ...), AWS CLI profile "sunlit" signed in (aws login),
  Python 3.12 with requirements-dev.txt installed. Passwords are typed at the prompt (hidden), never on the command line.

  What it does
    1. Checks the AWS sign-in and the deployed version (/api/health).
    2. RESET (asks you to type RESET): applies migrations, reloads the snapshot onto today's date with the real clock
       (all test conversations, tickets, holds and published runs are removed), creates slots for the next days,
       re-links the Cognito users and sets the demo passwords you type.
    3. Evaluates, publishing each result to the console:
       pytest (all unit/integration tests) -> golden set, rules only -> golden set with the real model
       -> LLM judge on those replies -> live_check (normal + stress day, 50-way race, on a throwaway copy)
       -> e2e_live (the real API: sign-in, chat, hold/release, guardrails, console scope)
       -> live_feed (30 realistic late trucks through the real API) -> online judge on the live turns.
#>
param(
  [string]$Api = "https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com",
  [string]$Pool = "ap-southeast-2_H3FZOer8p",
  [string]$Region = "ap-southeast-2",
  [string]$Profile = "sunlit",
  [switch]$SkipReset,
  [switch]$SkipLlm
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path .env.sunlit)) { throw "Run from the repo root: .env.sunlit not found in $(Get-Location)" }

# environment from .env.sunlit (values never printed)
Get-Content .env.sunlit | Where-Object { $_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$' } | ForEach-Object {
  $k = $Matches[1]; $v = ($Matches[2] -replace '\s+#.*$', '').Trim().Trim('"')
  Set-Item -Path "Env:$k" -Value $v
}
$env:AWS_PROFILE = $Profile; $env:AWS_REGION = $Region; $env:APP_ENV = "aws"; $env:AUTH_MODE = "cognito"
$env:PUBLISH_DATABASE_URL = $env:DATABASE_URL
# Admin authenticator: set up in the browser at the first /admin sign-in (or kept across resets via ADMIN_TOTP_SECRET).
$results = [ordered]@{}
function Step($name, [scriptblock]$cmd) {
  Write-Host "`n=== $name" -ForegroundColor Cyan
  & $cmd
  $results[$name] = if ($LASTEXITCODE -eq 0) { "ok" } else { "FAILED (exit $LASTEXITCODE)" }
  $global:LASTEXITCODE = 0
}

Write-Host "Checking AWS sign-in ($Profile)..."
aws sts get-caller-identity --query Account --output text
if ($LASTEXITCODE -ne 0) { throw "AWS session expired: run  aws login --profile $Profile --region $Region  and retry" }
$health = Invoke-RestMethod "$Api/api/health"
Write-Host "Deployed version $($health.version), clock $($health.mode.clock), agent $($health.mode.agent)"

if (-not $SkipReset) {
  $ans = Read-Host "This WIPES the Sydney database and reloads clean demo data for today. Type RESET to continue"
  if ($ans -ne "RESET") { throw "Stopped: nothing was changed." }
  $sp = Read-Host "Staff password (coordinators and shift managers)" -AsSecureString
  $dp = Read-Host "Driver fallback password (for drivers without their booking code)" -AsSecureString
  $ap = Read-Host "Admin password (different from the staff password)" -AsSecureString
  $env:LOCAL_STAFF_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sp))
  $env:LOCAL_DRIVER_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($dp))
  $env:LOCAL_ADMIN_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($ap))
  $env:E2E_STAFF_PASSWORD = $env:LOCAL_STAFF_PASSWORD
  Step "reset: load snapshot on $(Get-Date -Format yyyy-MM-dd), real clock" {
    python -m scripts.load_seed --date (Get-Date -Format yyyy-MM-dd) --clock real --quiet }
  Step "reset: link Cognito users" { python -m scripts.provision_cognito --pool $Pool --region $Region }
  if ($env:ADMIN_TOTP_SECRET) { Step "reset: admin authenticator (from ADMIN_TOTP_SECRET)" { python -m scripts.admin_mfa } }
  else { Write-Host "Admin authenticator: set it up at the first sign-in on /admin (the key is shown there once)." -ForegroundColor Yellow }
  Remove-Item Env:LOCAL_DRIVER_PASSWORD, Env:LOCAL_ADMIN_PASSWORD
} else {
  $sp = Read-Host "Staff demo password (for the API test)" -AsSecureString
  $env:E2E_STAFF_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sp))
}

# tests and evals on throwaway databases (they publish their results to the console DB)
$live = $env:DATABASE_URL
Remove-Item Env:DATABASE_URL
$env:APP_ENV = "local"; $env:AUTH_MODE = "local"
Step "pytest (all tests)" { python -m pytest -q -p no:cacheprovider --basetemp=.pytest_tmp }
Step "golden set, rules only" { python -m evals.run }
if (-not $SkipLlm) {
  $env:LLM_FAKE = "0"
  Step "golden set, real model" { python -m evals.run --mode llm }
  Step "LLM judge on golden-set replies" { python -m evals.judge }
  Step "live_check: normal + stress day, race, real model" { python -m scripts.live_check --llm }
  Remove-Item Env:LLM_FAKE
} else {
  Step "live_check: normal + stress day, race (rules)" { python -m scripts.live_check }
}

# the real deployment
$env:DATABASE_URL = $live; $env:APP_ENV = "aws"; $env:AUTH_MODE = "cognito"
Step "e2e_live: real API, guardrails, scope" {
  python -m scripts.e2e_live --base $Api --driver DRV013:XW76NV --driver DRV006:UQHRVJ }
Step "live_feed: setup 30 late trucks" { python -m scripts.live_feed setup --pool $Pool --region $Region }
Step "live_feed: run them through the API" { python -m scripts.live_feed run --base $Api }
Step "online judge on live turns" { python -m evals.online }

Remove-Item Env:E2E_STAFF_PASSWORD -ErrorAction SilentlyContinue
Write-Host "`n=== Summary" -ForegroundColor Cyan
$results.GetEnumerator() | ForEach-Object { Write-Host ("{0,-55} {1}" -f $_.Key, $_.Value) }
Write-Host "`nOpen the console -> Metrics -> 'Load detailed analytics' to see every published run."
