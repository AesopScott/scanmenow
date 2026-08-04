#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this installer with sudo." >&2
  exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_ROOT="/opt/scanmenow"
CONFIG_ROOT="/etc/scanmenow"
STATE_ROOT="/var/lib/scanmenow"
SYSTEMD_ROOT="/etc/systemd/system"
APPLICATIONS_ROOT="/usr/local/share/applications"

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required." >&2
  exit 1
fi

if ! getent group scanmenow >/dev/null; then
  groupadd --system scanmenow
fi

if ! id scanmenow >/dev/null 2>&1; then
  useradd --system --gid scanmenow --home-dir "${STATE_ROOT}" --shell /usr/sbin/nologin scanmenow
fi

mkdir -p "${APP_ROOT}" "${CONFIG_ROOT}" "${STATE_ROOT}" "${APPLICATIONS_ROOT}"
if command -v rsync >/dev/null 2>&1; then
  rsync -a --delete \
    --exclude .git \
    --exclude .venv \
    --exclude build \
    --exclude dist \
    "${REPO_ROOT}/" "${APP_ROOT}/"
else
  find "${APP_ROOT}" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
  cp -a "${REPO_ROOT}/." "${APP_ROOT}/"
  rm -rf "${APP_ROOT}/.git" "${APP_ROOT}/.venv" "${APP_ROOT}/build" "${APP_ROOT}/dist"
fi

python3 -m venv "${APP_ROOT}/.venv"
"${APP_ROOT}/.venv/bin/python" -m pip install --upgrade pip
"${APP_ROOT}/.venv/bin/python" -m pip install "${APP_ROOT}"

install -m 0644 "${REPO_ROOT}/packaging/linux/server.env" "${CONFIG_ROOT}/server.env"
install -m 0644 "${REPO_ROOT}/packaging/linux/agent.env" "${CONFIG_ROOT}/agent.env"
install -m 0644 "${REPO_ROOT}/packaging/linux/scanmenow-server.service" "${SYSTEMD_ROOT}/scanmenow-server.service"
install -m 0644 "${REPO_ROOT}/packaging/linux/scanmenow-agent.service" "${SYSTEMD_ROOT}/scanmenow-agent.service"
install -m 0644 "${REPO_ROOT}/packaging/linux/scanmenow-server.desktop" "${APPLICATIONS_ROOT}/scanmenow-server.desktop"

chown -R root:root "${APP_ROOT}"
chown -R scanmenow:scanmenow "${STATE_ROOT}"
chmod 0755 "${APP_ROOT}"
chmod 0750 "${STATE_ROOT}"

systemctl daemon-reload
systemctl enable scanmenow-server.service

echo "ScanMeNow Linux install complete."
echo "Edit ${CONFIG_ROOT}/server.env and ${CONFIG_ROOT}/agent.env before enabling remote agents."
echo "Start the server with: sudo systemctl start scanmenow-server"
echo "Start the endpoint agent with: sudo systemctl enable --now scanmenow-agent"
echo "Open the browser UI at: http://127.0.0.1:8765"
