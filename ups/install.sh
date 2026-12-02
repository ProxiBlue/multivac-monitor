#!/bin/bash
set -euo pipefail
if (( EUID != 0 )); then
    echo "Run this installer with sudo." >&2
    exit 1
fi
cd -- "$(dirname -- "$0")"
# A UPS you already set up in NUT: sudo UPS_NAME=<its [section] name> ups/install.sh
ups_name="${UPS_NAME:-multivac-ups}"
apt-get install -y nut-server nut-client
if ! grep -qx "\[$ups_name\]" /etc/nut/ups.conf; then
    if grep -Eq '^[[:space:]]*\[' /etc/nut/ups.conf; then
        echo "/etc/nut/ups.conf already has a UPS. Run again with UPS_NAME=<its section name>." >&2
        exit 1
    fi
    if [[ "$ups_name" != multivac-ups ]]; then
        echo "No [$ups_name] section in /etc/nut/ups.conf. Set that UPS up in NUT first." >&2
        exit 1
    fi
    # The default entry suits the common Voltronic-type USB units (0665:5161).
    cat >> /etc/nut/ups.conf <<'NUT'

[multivac-ups]
    driver = nutdrv_qx
    port = auto
    vendorid = 0665
    productid = 5161
    pollinterval = 1
NUT
fi
# Enable the local driver and server without running the shutdown monitor.
sed -i -E 's/^MODE=none$/MODE=netserver/' /etc/nut/nut.conf
if ! grep -qx 'MODE=netserver' /etc/nut/nut.conf; then
    echo "Existing NUT mode needs review." >&2
    exit 1
fi
udevadm trigger --action=add --subsystem-match=usb --attr-match=idVendor=0665 --attr-match=idProduct=5161
udevadm settle
systemctl enable --now nut-driver-enumerator.path
systemctl restart nut-driver-enumerator.service
systemctl enable nut-server.service
systemctl restart nut-server.service
install -D -m 0644 record.py /usr/local/lib/multivac-ups/record.py
install -m 0644 multivac-ups-log.service /etc/systemd/system/multivac-ups-log.service
if [[ "$ups_name" != multivac-ups ]]; then
    sed -i "s|^#Environment=UPS_NAME=.*|Environment=UPS_NAME=$ups_name|" /etc/systemd/system/multivac-ups-log.service
fi
systemctl daemon-reload
systemctl enable multivac-ups-log.service
systemctl restart multivac-ups-log.service
for ((attempt=0; attempt<15; attempt++)); do
    if upsc "$ups_name@localhost" ups.status 2>/dev/null; then
        exit 0
    fi
    sleep 1
done
echo "Logger enabled, but live UPS status is unavailable. Check nut-driver logs." >&2
exit 1
