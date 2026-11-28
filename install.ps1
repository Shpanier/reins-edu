# Install REINS Edu on Windows and start it. In PowerShell:
#
#   irm https://raw.githubusercontent.com/Shpanier/reins-edu/main/install.ps1 | iex
#
# It puts the latest release in your user folder, in "REINS-Edu" (set
# $env:REINS_DIR for another folder). After that the dashboard tells you when a
# new version is out, and "Update now" installs it. Running this line again also
# updates; either way your settings, database and labs, all in data\, are kept.
#
# $env:REINS_BRANCH installs a branch instead of the latest release (for
# development and for the CI).
$ErrorActionPreference = "Stop"
# Windows PowerShell 5.1 downloads many times slower while it draws a progress bar.
$ProgressPreference = "SilentlyContinue"
$repo = if ($env:REINS_REPO) { $env:REINS_REPO } else { "https://github.com/Shpanier/reins-edu" }
$dir = if ($env:REINS_DIR) { $env:REINS_DIR } else { Join-Path $HOME "REINS-Edu" }

function Install-Zip($url, $sha) {
    $zip = Join-Path $env:TEMP "reins-edu-download.zip"
    $tmp = Join-Path $env:TEMP "reins-unpack"
    Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
    if ($sha -and ((Get-FileHash $zip -Algorithm SHA256).Hash.ToLower() -ne $sha.ToLower())) {
        Remove-Item $zip -Force
        throw "The downloaded file doesn't match its fingerprint. Nothing was changed; try again later."
    }
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip -DestinationPath $tmp
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    # Only the program's files are written: data\ (settings, database, labs) stays.
    Copy-Item -Path (Join-Path (Get-ChildItem $tmp | Select-Object -First 1).FullName "*") -Destination $dir -Recurse -Force
    Remove-Item $zip, $tmp -Recurse -Force
}

function Install-Branch($branch) {
    if ((Test-Path (Join-Path $dir ".git")) -and (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-Host "==> Updating REINS Edu in $dir (branch $branch)"
        git -C $dir pull --ff-only
    } else {
        Write-Host "==> Downloading REINS Edu to $dir (branch $branch)"
        Install-Zip "$repo/archive/refs/heads/$branch.zip" $null
    }
}

if ($env:REINS_BRANCH) {
    Install-Branch $env:REINS_BRANCH
} else {
    Write-Host "==> Downloading the latest release of REINS Edu"
    $sha = $null
    try {
        $sha = ((Invoke-WebRequest "$repo/releases/latest/download/reins-edu.zip.sha256" -UseBasicParsing).Content -split '\s+')[0]
    } catch { }
    if ($sha) {
        Write-Host "==> Installing REINS Edu in $dir"
        Install-Zip "$repo/releases/latest/download/reins-edu.zip" $sha
    } else {
        Write-Host "  (no release to download yet: installing the main branch)"
        Install-Branch "main"
    }
}
Write-Host "==> Starting. Next time: double-click start.bat in $dir"
& (Join-Path $dir "start.bat") @args
