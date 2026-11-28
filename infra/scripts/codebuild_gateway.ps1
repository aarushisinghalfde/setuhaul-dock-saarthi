# Build + push the gateway Lambda image in AWS CodeBuild (no local Docker). Run from the repo root in PowerShell:
#   $env:AWS_PROFILE = "docksaarthi-tf"; .\infra\scripts\codebuild_gateway.ps1
# Uses `git archive HEAD`, so only COMMITTED files are sent (never .env / .env.cloud / .venv).
param([string]$Region = "ap-south-1")
$ErrorActionPreference = "Stop"
Push-Location (Resolve-Path "$PSScriptRoot\..\..")
try {
  $acct    = aws sts get-caller-identity --query Account --output text
  $project = "docksaarthi-pilot-gateway-build"
  $bucket  = "$project-src-$acct"
  $repo    = "$acct.dkr.ecr.$Region.amazonaws.com/docksaarthi-pilot-gateway"
  $tag     = git rev-parse --short HEAD
  if (git status --porcelain --untracked-files=no) { Write-Warning "Uncommitted changes are NOT included (building HEAD $tag)." }

  $zip = Join-Path $env:TEMP "docksaarthi-src.zip"
  git archive --format=zip -o $zip HEAD
  aws s3 cp $zip "s3://$bucket/src.zip" --region $Region --only-show-errors
  Remove-Item $zip

  $id = aws codebuild start-build --region $Region --project-name $project `
        --environment-variables-override "name=IMAGE_TAG,value=$tag,type=PLAINTEXT" --query build.id --output text
  Write-Host "Started $id (about 6-10 min)"
  do {
    Start-Sleep -Seconds 20
    $b = aws codebuild batch-get-builds --region $Region --ids $id --query "builds[0].[buildStatus,currentPhase]" --output text
    Write-Host ("  " + (Get-Date -Format HH:mm:ss) + "  " + $b)
  } while ($b -like "IN_PROGRESS*")

  if ($b -like "SUCCEEDED*") {
    Write-Host ""
    Write-Host "gateway_image_uri = `"${repo}:$tag`""
  } else {
    $link = aws codebuild batch-get-builds --region $Region --ids $id --query "builds[0].logs.deepLink" --output text
    Write-Host "Build failed. Logs: $link"
    aws logs tail "/aws/codebuild/$project" --region $Region --since 30m | Select-Object -Last 40
    exit 1
  }
} finally { Pop-Location }
