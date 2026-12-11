# Publish Rootline

Deadline: **2026-12-12 07:30 IST**. The source, seed and persistent
`store/rootline.rl` are already committed. Publishing and submitting are
separate from local verification.

## Prepare and publish (recommended)

`publish.ps1` prepares **only** the clean `public-submission` snapshot, not
this folder's development history or tags. It creates a fresh checkout on
each run unless you give it an explicit destination; it never overwrites an
existing directory. Run from `D:\Newton_Engine\WINNER`:

```powershell
$dest = '.verify\publish-rootline-' + [guid]::NewGuid().ToString('N')
powershell -ExecutionPolicy Bypass -File .\publish.ps1 -Destination $dest
if ($LASTEXITCODE -ne 0) { throw 'Public checkout verification failed; do not push.' }
Set-Location $dest
```

This makes no network changes. Stay in the verified checkout for either route:

- If `gh auth status` already succeeds:

  ```powershell
  gh repo create rootline --public --source . --remote origin --push
  gh repo edit --add-topic relate
  ```

  Then add the remaining topics and the About text below on the repository
  page (About -> Topics / gear icon). Discoverability in this field runs
  through exactly those fields - paste verbatim:

  - **About:** `The family tree of every song - one Relate file, offline.
    Search a track, trace its samples, covers and clearance gaps.`
  - **Topics:** `relate`, `relate-neo4j-hackathon`, `neo4j`, `graph-database`,
    `cypher`, `mcp`, `musicbrainz`, `knowledge-graph`, `python`, `hackathon`

- Otherwise, create a **public** repository named `rootline` at
  <https://github.com/new> (no README, no .gitignore, no license), then:

  ```powershell
  git remote add origin https://github.com/YOUR-USER/rootline.git
  git push -u origin main
  ```

  Add `relate` (required), `relate-neo4j-hackathon` (recommended), `neo4j`,
  `graph-database`, `cypher`, `mcp`, `musicbrainz`, `knowledge-graph`,
  `python`, `hackathon`, and the About text from the route above, on the
  repository page under **About -> Topics**.

If you already have a public repo URL and want the script to push directly,
run it from `WINNER` with `-RepoUrl` and a new, unused `-Destination`. Do not
rerun the script against the checkout you just prepared.

`-DryRun` stops before the push and prints the exact commands instead.

**Do not push `WINNER` itself, its tags, or its development history.** The
preparation step checks the snapshot against `HEAD` and `last_good`, requires
neutral project author and committer metadata, and verifies the Relate store
in a one-commit checkout before either push route above.

## Check before submitting

- In a signed-out browser, confirm the repo is public, the `relate` topic is
  visible, and `store/rootline.rl` is in the repository tree. Keep the repo
  public with those topics through judging (Dec 12-16) and the winner
  announcement (Dec 17).
- Clone the public URL into a new folder and run the README quickstart and
  `powershell -ExecutionPolicy Bypass -File .\verify.ps1` (or `python verify.py`).
  The seed and the `.rl` are regular Git files, not LFS pointers.
- Record the 1-2 minute video using [DEMO_SCRIPT.md](DEMO_SCRIPT.md). Paste
  [SUBMISSION_TEXT.md](SUBMISSION_TEXT.md) into Devpost, attach the public repo
  URL and the video, and submit before the deadline.

## Maintainer note: refreshing the snapshot after a verified change

Only after `verify.ps1` passes on the current, clean `HEAD`, run the block
below from `WINNER`. It uses a project identity for both the public author
and committer, without changing your Git config or signing the commit.

```powershell
git tag -f last_good HEAD
if ($LASTEXITCODE -ne 0) { throw 'Could not update last_good.' }
$tree = git rev-parse 'last_good^{tree}'
if ($LASTEXITCODE -ne 0) { throw 'Could not read the verified tree.' }
$neutral = @{
    GIT_AUTHOR_NAME     = 'Rootline contributors'
    GIT_AUTHOR_EMAIL    = 'rootline@example.invalid'
    GIT_COMMITTER_NAME  = 'Rootline contributors'
    GIT_COMMITTER_EMAIL = 'rootline@example.invalid'
}
$saved = @{}
try {
    foreach ($key in $neutral.Keys) {
        $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $neutral[$key], 'Process')
    }
    $c = git commit-tree $tree --no-gpg-sign -m 'Rootline - Relate hackathon submission'
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the public snapshot.' }
} finally {
    foreach ($key in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process')
    }
}
git branch -f public-submission $c
if ($LASTEXITCODE -ne 0) { throw 'Could not update public-submission.' }
git rev-parse 'last_good^{tree}' 'public-submission^{tree}'
git rev-list --count public-submission
```

Both tree IDs must match and the commit count must be `1`. Never merge the
development branch into the public snapshot.
