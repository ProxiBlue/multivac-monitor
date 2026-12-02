#!/bin/sh
set -eu

app_dir=/mnt/us/extensions/multivac
job=multivac-kiosk
job_file=/etc/upstart/$job.conf

if [ "$(id -u)" != 0 ] || [ ! -d /etc/upstart ] || ! command -v mntroot >/dev/null; then
    echo "Requires an existing root shell on a Kindle with Upstart and mntroot." >&2
    exit 1
fi

case "${1:-}" in
    enable)
        command -v eips >/dev/null
        command -v lipc-set-prop >/dev/null
        [ -r "$app_dir/run.sh" ]
        [ -r "$app_dir/$job.conf" ]
        # Fail without changing the boot configuration if this firmware uses another UI job.
        initctl status framework >/dev/null
        mntroot rw
        trap 'mntroot ro' EXIT
        cp "$app_dir/$job.conf" "$job_file.new"
        mv "$job_file.new" "$job_file"
        mntroot ro
        trap - EXIT
        initctl reload-configuration
        touch "$app_dir/autostart"
        echo "Native dashboard enabled at boot."
        ;;
    disable)
        rm -f "$app_dir/autostart"
        initctl stop "$job" || :
        lipc-set-prop com.lab126.powerd preventScreenSaver 0 || :
        killall -CONT cvm 2>/dev/null || :
        echo "Native dashboard disabled."
        ;;
    *)
        echo "Usage: $0 enable|disable" >&2
        exit 2
        ;;
esac
