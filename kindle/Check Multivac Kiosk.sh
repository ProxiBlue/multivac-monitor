#!/bin/sh

{
    id
    if [ "$(id -u)" -eq 0 ] && [ -d /etc/upstart ] &&
        command -v mntroot >/dev/null && initctl status framework; then
        echo "Multivac kiosk startup prerequisites are available."
    else
        echo "Multivac kiosk startup prerequisites are incomplete."
    fi
} > /mnt/us/multivac-kiosk-check.txt 2>&1
