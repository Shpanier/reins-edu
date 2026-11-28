#!/usr/bin/env bash
# Install REINS Edu on macOS or Linux and start it:
#
#   curl -fsSL https://raw.githubusercontent.com/Shpanier/reins-edu/main/install.sh | bash
#
# It puts the latest release in ~/REINS-Edu (set REINS_DIR for another folder).
# After that the dashboard tells you when a new version is out, and "Update now"
# installs it. Running this line again also updates; either way your settings,
# database and labs, all in data/, are kept.
#
# REINS_BRANCH installs a branch instead of the latest release (for development
# and for the CI).
set -euo pipefail
REPO="${REINS_REPO:-https://github.com/Shpanier/reins-edu}"
DIR="${REINS_DIR:-$HOME/REINS-Edu}"

from_branch() {
  local branch="$1"
  if [ -d "$DIR/.git" ]; then
    echo "==> Updating REINS Edu in $DIR (branch $branch)"
    git -C "$DIR" pull --ff-only
  elif command -v git >/dev/null 2>&1 && [ ! -e "$DIR" ]; then
    echo "==> Downloading REINS Edu to $DIR (branch $branch)"
    git clone --depth 1 --branch "$branch" "$REPO" "$DIR"
  else
    echo "==> Downloading REINS Edu to $DIR (branch $branch)"
    mkdir -p "$DIR"
    curl -fsSL "$REPO/archive/refs/heads/$branch.tar.gz" | tar -xz -C "$DIR" --strip-components=1
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

from_release() {
  local tmp
  tmp="$(mktemp -d)"
  if ! curl -fsSL "$REPO/releases/latest/download/reins-edu.tar.gz" -o "$tmp/reins-edu.tar.gz" ||
     ! curl -fsSL "$REPO/releases/latest/download/reins-edu.tar.gz.sha256" -o "$tmp/reins-edu.tar.gz.sha256"; then
    rm -rf "$tmp"
    return 1
  fi
  if [ "$(sha256_of "$tmp/reins-edu.tar.gz")" != "$(cut -d' ' -f1 "$tmp/reins-edu.tar.gz.sha256")" ]; then
    rm -rf "$tmp"
    echo "The downloaded file doesn't match its fingerprint. Nothing was changed; try again later." >&2
    exit 1
  fi
  echo "==> Installing REINS Edu in $DIR"
  mkdir -p "$DIR"
  # Only the program's files are written: data/ (settings, database, labs) stays.
  tar -xzf "$tmp/reins-edu.tar.gz" -C "$DIR" --strip-components=1
  rm -rf "$tmp"
}

if [ -n "${REINS_BRANCH:-}" ]; then
  from_branch "$REINS_BRANCH"
else
  echo "==> Downloading the latest release of REINS Edu"
  if ! from_release; then
    echo "  (no release to download yet: installing the main branch)"
    from_branch main
  fi
fi
chmod +x "$DIR/start.sh" "$DIR/start.command" 2>/dev/null || true
echo "==> Starting. Next time: $DIR/start.sh  (on a Mac you can double-click start.command)"
exec "$DIR/start.sh" "$@"
