#!/bin/sh
# Open this from the Kindle library to turn the kiosk off and get the normal Kindle screen back.
app_dir=/mnt/us/extensions/multivac
/bin/sh "$app_dir/install.sh" disable > /mnt/us/multivac-kiosk-install.txt 2>&1
