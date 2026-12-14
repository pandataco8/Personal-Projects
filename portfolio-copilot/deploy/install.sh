#!/usr/bin/env bash
# Install or remove the Portfolio Copilot systemd user timers on an Ubuntu server.
#
#   ./deploy/install.sh             # install deps, check files, enable timers
#   ./deploy/install.sh --uninstall # disable and remove the timers
#
# Run as your normal user (not root), from anywhere inside the project.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_SRC="$PROJECT_DIR/deploy/systemd"
UNIT_DST="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
TIMERS=(portfolio-snapshot.timer portfolio-login-check.timer portfolio-weekly-memo.timer
        portfolio-monthly-report.timer)
UNITS=(portfolio-snapshot.service portfolio-snapshot.timer
       portfolio-login-check.service portfolio-login-check.timer
       portfolio-weekly-memo.service portfolio-weekly-memo.timer
       portfolio-monthly-report.service portfolio-monthly-report.timer)

say() { printf '\n==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[[ "$(id -u)" -ne 0 ]] || die "run as your normal user, not root"

if [[ "${1:-}" == "--uninstall" ]]; then
  say "Disabling timers"
  systemctl --user disable --now "${TIMERS[@]}" 2>/dev/null || true
  for unit in "${UNITS[@]}"; do rm -f "$UNIT_DST/$unit"; done
  systemctl --user daemon-reload
  echo "Removed. Your .env, private/ data and token were left untouched."
  exit 0
fi

command -v uv >/dev/null || die "uv not found; install it: curl -LsSf https://astral.sh/uv/install.sh | sh"

say "Installing dependencies (runtime only)"
cd "$PROJECT_DIR"
uv sync --frozen --no-dev

say "Checking secrets and private data permissions"
[[ -f .env ]] || die ".env is missing; create it from .env.example (see docs/DEPLOY.md)"
chmod 600 .env
mkdir -p private
chmod 700 private
find private -type f -exec chmod 600 {} +
echo ".env is 600, private/ is 700 and its files are 600"

say "Installing systemd user units into $UNIT_DST"
mkdir -p "$UNIT_DST"
for unit in "${UNITS[@]}"; do
  sed "s|@PROJECT_DIR@|$PROJECT_DIR|g" "$UNIT_SRC/$unit" > "$UNIT_DST/$unit"
done
systemctl --user daemon-reload
systemctl --user enable --now "${TIMERS[@]}"

say "Letting timers run while you are logged out (linger)"
if [[ "$(loginctl show-user "$USER" --property=Linger --value 2>/dev/null)" == "yes" ]]; then
  echo "linger already enabled"
else
  loginctl enable-linger "$USER" 2>/dev/null || sudo loginctl enable-linger "$USER"
fi

say "Scheduled runs"
systemctl --user list-timers "${TIMERS[@]}" --no-pager

cat <<'EOF'

Done. Next:
  1. If you have not logged in to Schwab on this server yet:
       .venv/bin/python src/cli.py login
  2. Check Discord works:     .venv/bin/python src/cli.py discord-test
  3. Try a snapshot now:      systemctl --user start portfolio-snapshot.service
     and read its output:     journalctl --user -u portfolio-snapshot -n 20 --no-pager
EOF
