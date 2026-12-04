#!/bin/sh
# agentscan installer.
#
#   curl -fsSL https://raw.githubusercontent.com/detkin/agentscan/main/install.sh | sh
#   sh install.sh [--dir PATH] [--ref REF] [--from PATH] [--dry-run] [--no-path] [--add-to-path] [--agents a,b]
#
# What it does, and nothing else:
#   1. checks for git and Python 3.9 or newer, and says how to install age (encryption) and a recent
#      OpenSSH (key signatures) when they are missing; collecting and analysing work without them;
#   2. clones the repository into one fixed app directory (or fast-forwards the copy already there);
#   3. runs `agentscan.py install` from that directory, which links the skill for the coding agents
#      on this machine and puts an `agentscan` command in ~/.local/bin.
#
# It never uses sudo, never edits a shell profile unless you pass --add-to-path, and never touches
# your data (~/.agentscan). Running it again is safe. docs/install.md has the details.
#
# POSIX sh: no bashisms. The whole script is one function called on the last line, so a download
# that stops halfway runs nothing.

set -eu

REPO_URL_DEFAULT="https://github.com/detkin/agentscan.git"

say() { printf '%s\n' "$*"; }
die() { printf 'agentscan install: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
usage: sh install.sh [options]

  --dir PATH      where the code goes (default: $AGENTSCAN_APP, else
                  ${XDG_DATA_HOME:-~/.local/share}/agentscan/app)
  --ref REF       branch or tag to install (default: main)
  --from PATH     install from a local checkout instead of GitHub (contributors, tests);
                  uncommitted files of that checkout are copied too
  --dry-run       say what would happen and change nothing
  --no-path       do not install the `agentscan` launcher
  --add-to-path   append one marked line to your shell profile so ~/.local/bin is on PATH
  --agents a,b    only these coding agents (default: every one found)
  --copy          copy the skill instead of linking it
  -h, --help      this text
EOF
}

absolute() {
  # A literal leading "~" is matched on purpose: it arrives unexpanded when quoted on the command line.
  # shellcheck disable=SC2088
  case $1 in
    /*) printf '%s\n' "$1" ;;
    "~") printf '%s\n' "$HOME" ;;
    "~/"*) printf '%s/%s\n' "$HOME" "${1#\~/}" ;;
    *) printf '%s/%s\n' "$(pwd)" "$1" ;;
  esac
}

find_python() {
  for candidate in "${AGENTSCAN_PYTHON:-}" python3 python; do
    [ -n "$candidate" ] || continue
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

# The command that installs age on this machine, or "" when none is known. Never run: this script does
# not use sudo, so it only tells you.
age_install_hint() {
  if command -v brew >/dev/null 2>&1; then printf 'brew install age'
  elif command -v apt-get >/dev/null 2>&1; then printf 'a release from https://github.com/FiloSottile/age/releases (Debian and Ubuntu ship an age older than 1.3)'
  elif command -v dnf >/dev/null 2>&1; then printf 'sudo dnf install age'
  elif command -v pacman >/dev/null 2>&1; then printf 'sudo pacman -S age'
  elif command -v apk >/dev/null 2>&1; then printf 'sudo apk add age'
  elif command -v port >/dev/null 2>&1; then printf 'sudo port install age'
  elif command -v winget >/dev/null 2>&1; then printf 'winget install --id FiloSottile.age'
  fi
}

# age encrypts everything shared; ssh-keygen 8.1 or newer (-Y) checks that a new key is signed by the
# one before it. Without them, collect and analyze work and publishing or reading a vault does not.
# age 1.3 added the post-quantum keys (age1pq1...) that current age makes; an older age cannot open them.
age_too_old() {
  v=$(age --version 2>/dev/null | sed -n 's/^v\{0,1\}\([0-9][0-9]*\)\.\([0-9][0-9]*\).*/\1.\2/p' | head -n 1)
  [ -n "$v" ] || return 1
  major=${v%%.*}
  minor=${v#*.}
  [ "$major" -lt 1 ] || { [ "$major" -eq 1 ] && [ "$minor" -lt 3 ]; }
}

check_tools() {
  if command -v age >/dev/null 2>&1 && command -v age-keygen >/dev/null 2>&1 && age_too_old; then
    say "  age:           $(command -v age) is version $(age --version 2>/dev/null), too old: agentscan needs"
    say "                 age 1.3 or newer to open a vault's post-quantum keys. Linux distributions often ship"
    say "                 an older one. Install a current release from https://github.com/FiloSottile/age/releases"
    if command -v brew >/dev/null 2>&1; then
      say "                 (or: brew install age)"
    fi
  elif command -v age >/dev/null 2>&1 && command -v age-keygen >/dev/null 2>&1; then
    say "  age:           $(command -v age)"
  else
    hint=$(age_install_hint)
    say "  age:           not found. It encrypts what you share and is needed to publish or read a vault."
    if [ -n "$hint" ]; then
      say "                 Install it with: $hint"
    else
      say "                 Install it from https://github.com/FiloSottile/age#installation"
    fi
  fi
  if command -v ssh-keygen >/dev/null 2>&1 && ssh-keygen -Y 2>&1 | grep -q -- '-Y sign'; then
    say "  ssh-keygen:    $(command -v ssh-keygen)"
  else
    say "  ssh-keygen:    missing or older than OpenSSH 8.1. It checks that a vault's new keys are signed"
    say "                 by the old ones; install a current OpenSSH before joining a vault."
  fi
}

is_checkout() {
  [ -d "$1/.git" ] && [ -f "$1/scripts/agentscan.py" ]
}

tracked_changes() {
  git -C "$1" status --porcelain --untracked-files=no 2>/dev/null
}

# In --from mode the files of the source checkout that are not committed are laid over the clone,
# and listed in .git/agentscan-overlay so the next run can take them out again before updating.
undo_overlay() {
  list="$1/.git/agentscan-overlay"
  [ -f "$list" ] || return 0
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    if git -C "$1" ls-files --error-unmatch -- "$name" >/dev/null 2>&1; then
      git -C "$1" checkout -q -- "$name" 2>/dev/null || true
    else
      rm -f "$1/$name"
    fi
  done < "$list"
  rm -f "$list"
}

overlay() {
  src=$1
  dst=$2
  list="$dst/.git/agentscan-overlay"
  count=0
  : > "$list.tmp"
  git -C "$src" ls-files -m -o --exclude-standard > "$list.names"
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    if [ ! -e "$src/$name" ] && [ ! -L "$src/$name" ]; then
      rm -f "$dst/$name"                      # deleted in the source checkout
    else
      mkdir -p "$(dirname "$dst/$name")"
      rm -f "$dst/$name"
      cp -P -p "$src/$name" "$dst/$name"
    fi
    printf '%s\n' "$name" >> "$list.tmp"
    count=$((count + 1))
  done < "$list.names"
  rm -f "$list.names"
  if [ "$count" -gt 0 ]; then
    mv "$list.tmp" "$list"
    say "  copied $count uncommitted file(s) from $src; \`update apply\` refuses while they differ from the commit"
  else
    rm -f "$list.tmp"
  fi
}

main() {
  APP=${AGENTSCAN_APP:-}
  REF=
  FROM=
  DRY=0

  # Options this script uses are taken out; everything else goes to `agentscan.py install` as it is.
  remaining=$#
  while [ "$remaining" -gt 0 ]; do
    arg=$1
    shift
    remaining=$((remaining - 1))
    case $arg in
      --dir|--ref|--from)
        [ "$remaining" -gt 0 ] || die "$arg needs a value"
        value=$1
        shift
        remaining=$((remaining - 1))
        case $arg in
          --dir) APP=$value ;;
          --ref) REF=$value ;;
          --from) FROM=$value ;;
        esac ;;
      --dir=*) APP=${arg#--dir=} ;;
      --ref=*) REF=${arg#--ref=} ;;
      --from=*) FROM=${arg#--from=} ;;
      --dry-run) DRY=1; set -- "$@" "$arg" ;;
      -h|--help) usage; exit 0 ;;
      *) set -- "$@" "$arg" ;;
    esac
  done

  [ -n "${HOME:-}" ] || die "HOME is not set"
  if [ "$(id -u 2>/dev/null || echo 1)" = "0" ] && [ -n "${SUDO_USER:-}" ]; then
    die "do not run this with sudo: it installs into your own home folder only"
  fi

  command -v git >/dev/null 2>&1 || die "git is not installed. Install git, then run this again."
  PYTHON=$(find_python) || die "Python 3.9 or newer is needed and was not found (looked for python3 and python). Install it, or set AGENTSCAN_PYTHON to one, then run this again."

  if [ -z "$APP" ]; then
    case ${XDG_DATA_HOME:-} in
      /*) APP="$XDG_DATA_HOME/agentscan/app" ;;
      *) APP="$HOME/.local/share/agentscan/app" ;;
    esac
  fi
  APP=$(absolute "$APP")
  APP=${APP%/}
  DATA=$(absolute "${AGENTSCAN_HOME:-$HOME/.agentscan}")
  DATA=${DATA%/}
  case $APP in
    ""|/|"$HOME") die "refusing to install into '$APP'" ;;
  esac
  case "$APP/" in
    "$DATA"/*) die "the app directory $APP is inside the data root $DATA; choose another with --dir" ;;
  esac
  case "$DATA/" in
    "$APP"/*) die "the data root $DATA is inside the app directory $APP; choose another with --dir" ;;
  esac

  if [ -n "$FROM" ]; then
    FROM=$(absolute "$FROM")
    FROM=${FROM%/}
    is_checkout "$FROM" || die "--from $FROM is not an agentscan git checkout"
    [ "$FROM" != "$APP" ] || die "--from and the app directory are the same folder"
    SOURCE=$FROM
    if [ -z "$REF" ]; then
      REF=$(git -C "$FROM" symbolic-ref --quiet --short HEAD 2>/dev/null || true)
    fi
  else
    SOURCE=${AGENTSCAN_REPO_URL:-$REPO_URL_DEFAULT}
  fi
  [ -n "$REF" ] || REF=main

  say "agentscan installer"
  say "  app directory: $APP"
  say "  source:        $SOURCE ($REF)"
  say "  python:        $PYTHON"
  check_tools

  if [ -e "$APP" ] && ! is_checkout "$APP"; then
    if [ -d "$APP" ] && [ -z "$(ls -A "$APP" 2>/dev/null)" ]; then
      :                                       # an empty folder is fine to clone into
    else
      die "$APP exists and is not an agentscan checkout. Move it away or choose another place with --dir."
    fi
  fi

  if [ "$DRY" = 1 ]; then
    if is_checkout "$APP"; then
      say "Dry run: would fetch $REF from $SOURCE and fast-forward $APP. Nothing was changed."
      say "The link plan, from the copy that is there now:"
      exec "$PYTHON" "$APP/scripts/agentscan.py" install --here --ref "$REF" "$@"
    fi
    say "Dry run: would clone $SOURCE ($REF) into $APP, then run"
    say "  $PYTHON $APP/scripts/agentscan.py install $*"
    say "which links the skill for the coding agents found on this machine and writes ~/.local/bin/agentscan."
    say "Nothing was changed."
    exit 0
  fi

  GIT_TERMINAL_PROMPT=0
  export GIT_TERMINAL_PROMPT
  if is_checkout "$APP"; then
    undo_overlay "$APP"
    if [ -n "$(tracked_changes "$APP")" ]; then
      die "$APP has local changes, so it was not updated. Commit, stash or discard them there, then run this again."
    fi
    if [ -n "$FROM" ]; then
      git -C "$APP" remote set-url origin "$FROM"
    fi
    git -C "$APP" fetch --quiet --tags origin || die "could not fetch from $SOURCE"
    before=$(git -C "$APP" rev-parse HEAD)
    if git -C "$APP" rev-parse --verify --quiet "refs/remotes/origin/$REF" >/dev/null; then
      git -C "$APP" checkout --quiet "$REF" 2>/dev/null ||
        git -C "$APP" checkout --quiet -b "$REF" --track "origin/$REF" ||
        die "could not switch $APP to $REF"
      git -C "$APP" merge --quiet --ff-only "origin/$REF" ||
        die "$APP cannot be fast-forwarded to origin/$REF. Resolve it with git in that folder."
    else
      git -C "$APP" checkout --quiet --detach "$REF" 2>/dev/null ||
        die "$REF is not a branch or tag of $SOURCE"
    fi
    after=$(git -C "$APP" rev-parse HEAD)
    if [ "$before" = "$after" ]; then
      say "  already at $(git -C "$APP" rev-parse --short HEAD); nothing to pull"
    else
      say "  updated $(git -C "$APP" rev-parse --short "$before") to $(git -C "$APP" rev-parse --short HEAD)"
    fi
  else
    mkdir -p "$(dirname "$APP")"
    git clone --quiet --branch "$REF" "$SOURCE" "$APP" 2>/dev/null ||
      git clone --quiet "$SOURCE" "$APP" ||
      die "could not clone $SOURCE into $APP"
    if [ "$(git -C "$APP" symbolic-ref --quiet --short HEAD 2>/dev/null || true)" != "$REF" ]; then
      git -C "$APP" checkout --quiet "$REF" 2>/dev/null ||
        git -C "$APP" checkout --quiet --detach "$REF" 2>/dev/null ||
        die "$REF is not a branch or tag of $SOURCE"
    fi
    say "  cloned at $(git -C "$APP" rev-parse --short HEAD)"
  fi
  if [ -n "$FROM" ] && [ "$(git -C "$FROM" rev-parse HEAD)" = "$(git -C "$APP" rev-parse HEAD)" ]; then
    overlay "$FROM" "$APP"
  fi

  [ -f "$APP/scripts/commands/install.py" ] ||
    die "the copy at $APP ($REF) is older than the installer and has no install command. Use --ref with a newer branch or tag."

  say ""
  exec "$PYTHON" "$APP/scripts/agentscan.py" install --here --ref "$REF" "$@"
}

main "$@"
