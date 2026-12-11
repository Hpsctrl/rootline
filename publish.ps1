# publish.ps1 - publish ONLY the clean public snapshot of Rootline.
#
# The development history of this folder is private. This script never pushes
# it, never pushes tags, and refuses to run if the snapshot and the verified
# tree differ. It builds a fresh single-branch checkout of the parentless
# `public-submission` commit, verifies it, and only then pushes `main`.
#
#   powershell -ExecutionPolicy Bypass -File .\publish.ps1
#       Prepare and verify the public checkout, print the last two commands.
#
#   powershell -ExecutionPolicy Bypass -File .\publish.ps1 -RepoUrl https://github.com/USER/rootline.git
#       Do the same, then push that URL and print the topic command.
#
#   add -DryRun to stop before any push and print the commands instead.
#
# ASCII only on purpose: Windows PowerShell 5.1 mis-reads smart quotes.

[CmdletBinding()]
param(
    [string]$RepoUrl = "",
    [string]$Destination = "",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

function Fail($message) {
    Write-Host ""
    Write-Host "PUBLISH ABORTED: $message" -ForegroundColor Red
    exit 1
}

function Step($message) {
    Write-Host ""
    Write-Host "== $message" -ForegroundColor Cyan
}

# 1. Repository and tooling checks -------------------------------------------
$root = $PSScriptRoot
Push-Location $root
try {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Fail "git is not on PATH."
    }
    if ($RepoUrl -and $RepoUrl -notmatch '^(https://|git@|ssh://)') {
        Fail "RepoUrl must start with https://, git@ or ssh:// (got '$RepoUrl')."
    }
    if (-not (Test-Path (Join-Path $root "store\rootline.rl"))) {
        Fail "store\rootline.rl is missing from this checkout."
    }

    $branch = (& git rev-parse --abbrev-ref HEAD).Trim()
    $dirty = (& git status --porcelain)
    if ($dirty) {
        Write-Host "Note: the working tree has uncommitted changes. They are NOT published;" -ForegroundColor Yellow
        Write-Host "      only committed snapshots are. Continuing." -ForegroundColor Yellow
    }

    $snapshot = (& git rev-parse --verify --quiet "refs/heads/public-submission^{commit}")
    if (-not $snapshot) {
        Fail "branch 'public-submission' does not exist. Rebuild the snapshot first (see PUBLISH_STEPS.md)."
    }
    $snapshotTree = (& git rev-parse "${snapshot}^{tree}").Trim()

    $headTree = (& git rev-parse "HEAD^{tree}").Trim()
    if ($headTree -ne $snapshotTree) {
        Fail ("HEAD tree $headTree does not match public-submission tree $snapshotTree." +
              " Refresh the snapshot from the current verified commit before publishing.")
    }

    $goodTree = (& git rev-parse --verify --quiet "refs/tags/last_good^{tree}")
    if (-not $goodTree -or $goodTree -ne $snapshotTree) {
        Fail "last_good is missing or has a different tree. Run verify.ps1 and refresh the snapshot (see PUBLISH_STEPS.md)."
    }

    $neutral = 'Rootline contributors <rootline@example.invalid>'
    $identities = @(& git show -s --no-use-mailmap --format='%an <%ae>%n%cn <%ce>' $snapshot)
    if ($LASTEXITCODE -ne 0 -or $identities.Count -ne 2 -or $identities[0] -cne $neutral -or $identities[1] -cne $neutral) {
        Fail "The public snapshot lacks the neutral project author or committer. Refresh it using PUBLISH_STEPS.md."
    }

    Step "Preparing snapshot $($snapshot.Substring(0,7)) (tree $($snapshotTree.Substring(0,7)))"
    Write-Host "  source branch: $branch"
    Write-Host "  verified tree matches last_good: yes"

    # 2. Fresh single-branch checkout, no tags, no development history --------
    if (-not $Destination) {
        $Destination = '.verify\publish-rootline-' + [guid]::NewGuid().ToString('N')
    }
    $dest = Join-Path $root $Destination
    if (Test-Path $dest) {
        Fail "$Destination already exists. Pass an unused -Destination. Nothing in it was changed."
    }

    Step "Cloning the snapshot only (no tags, one reachable commit)"
    & git clone --no-local --single-branch --no-tags --branch public-submission $root $dest
    if ($LASTEXITCODE -ne 0) { Fail "git clone failed with exit code $LASTEXITCODE." }

    Push-Location $dest
    try {
        if ((& git rev-parse HEAD) -ne $snapshot) {
            Fail "public-submission moved during the clone. Retry into a fresh checkout."
        }
        $commits = (& git rev-list --count HEAD).Trim()
        Write-Host "  reachable commits: $commits (expected 1)"
        if ($commits -ne "1") { Fail "the public checkout has $commits commits; it must have exactly 1." }

        & git remote remove origin
        if ($LASTEXITCODE -ne 0) { Fail "could not detach the local origin remote." }
        & git branch -M main
        if ($LASTEXITCODE -ne 0) { Fail "could not name the public branch main." }
        & git ls-files --error-unmatch store/rootline.rl | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "store/rootline.rl is not tracked in the snapshot." }

        Step "Verifying the public checkout"
        & powershell -ExecutionPolicy Bypass -File (Join-Path $dest "verify.ps1")
        if ($LASTEXITCODE -ne 0) { Fail "verify.ps1 failed inside the public checkout." }
    }
    finally {
        Pop-Location
    }

    # 3. Push only when explicitly asked --------------------------------------
    if (-not $RepoUrl) {
        Step "Public checkout ready: $dest"
        Write-Host "Next, from that folder:"
        Write-Host "  git remote add origin https://github.com/YOUR-USER/rootline.git"
        Write-Host "  git push -u origin main"
        Write-Host ""
        Write-Host "Then add the topic (About -> Topics on GitHub, or):"
        Write-Host "  gh repo edit --add-topic relate"
        exit 0
    }

    if ($DryRun) {
        Step "DryRun: would run, inside $dest"
        Write-Host "  git remote add origin $RepoUrl"
        Write-Host "  git push -u origin main"
        exit 0
    }

    Step "Pushing main to the public repository"
    Push-Location $dest
    try {
        & git remote add origin $RepoUrl
        if ($LASTEXITCODE -ne 0) { Fail "could not add remote '$RepoUrl'." }
        & git push -u origin main
        if ($LASTEXITCODE -ne 0) { Fail "git push failed with exit code $LASTEXITCODE. Nothing else was changed." }
    }
    finally {
        Pop-Location
    }

    Step "Published"
    Write-Host "  repo: $RepoUrl"
    Write-Host "  next: add the topic 'relate' (About -> Topics), confirm the repo is public,"
    Write-Host "        and check that store/rootline.rl appears in the repository tree."
    exit 0
}
finally {
    Pop-Location
}
