#!/bin/sh
# Install the dashboard as a systemd user service.
# Usage: ./install-dashboard.sh --bind <this PC's LAN address> [--port 18765] [--ups multivac-ups@localhost]
set -eu
cd "$(dirname "$0")"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$config_dir"
sed -e "s|@DIR@|$(pwd)|" -e "s|@ARGS@|$*|" multivac-monitor.service > "$config_dir/multivac-monitor.service"
systemctl --user daemon-reload
systemctl --user enable multivac-monitor.service
systemctl --user restart multivac-monitor.service
systemctl --user is-active multivac-monitor.service
