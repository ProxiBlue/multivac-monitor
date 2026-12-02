#!/bin/sh
set -eu

app_dir=/mnt/us/extensions/multivac
/bin/sh "$app_dir/install.sh" enable > /mnt/us/multivac-kiosk-install.txt 2>&1
