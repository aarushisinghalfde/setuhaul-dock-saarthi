<#
  Release the gateway (PayNest pattern): the version tag IS the approval.

  Usage (repo root, after committing and after `git push origin main`):
    .\scripts\release.ps1 v1.0.0

  1. Refuses if there are uncommitted changes (the tag would not contain them) or the tag already exists.
  2. Tags HEAD and pushes the tag. GitHub Actions "Release" then: tests -> build image v1.0.0 -> push to ECR
     -> roll the Lambda -> smoke test.
  3. Prints the Actions link. Infrastructure is not touched (Terraform stays on your laptop).
#>
param(
  [Parameter(Mandatory = $true, Position = 0)]
  [ValidatePattern('^v\d+\.\d+\.\d+$')]
  [string]$Version
)
$ErrorActionPreference = "Stop"

if (git status --porcelain --untracked-files=no) { throw "Uncommitted changes: commit them first (the tag would not include them)." }
git fetch origin --tags --quiet
if (git tag --list $Version) { throw "Tag $Version already exists. Pick the next version." }
$ahead = git rev-list --count origin/main..HEAD
if ([int]$ahead -gt 0) { throw "HEAD has $ahead commit(s) not on origin/main. Run: git push origin main" }

git tag -a $Version -m "Release $Version"
git push origin $Version
Write-Host ""
Write-Host "Release $Version pushed. Watch: https://github.com/aarushisinghalfde/setuhaul-dock-saarthi/actions/workflows/release.yml" -ForegroundColor Cyan
Write-Host "When it is green, /api/health reports version $Version."
