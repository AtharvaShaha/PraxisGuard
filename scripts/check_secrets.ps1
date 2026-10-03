$ErrorActionPreference = "Stop"

$tracked = @(git ls-files)
if ($tracked -contains ".env") {
    throw ".env is tracked; remove it from the index and keep it ignored."
}

$keyPrefix = "AIza" + "[A-Za-z0-9_-]{20,}"
$postgresPattern = "postgres(ql)?://[^/:[:space:]]+:[^@[:space:]]+@"
$matches = @(
    git grep -n -I -E ($keyPrefix + "|" + $postgresPattern) -- $tracked 2>$null
)
$matches = @($matches | Where-Object {
    $_ -notmatch "\[user\]|\[password\]|USER:PASSWORD|replace-with|example\.invalid"
})
if ($matches.Count -gt 0) {
    $matches | ForEach-Object { Write-Error $_ }
    throw "Key-like strings found in tracked files."
}

Write-Output "PASS | .env is untracked and ignored; no key-like strings found in tracked files."
