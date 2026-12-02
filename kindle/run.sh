#!/bin/sh
set -eu

app_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
# One line in server.url next to this script, e.g. http://192.168.1.20:18765
base_url=$(head -n 1 "$app_dir/server.url" 2>/dev/null | tr -d '\r') || base_url=
fbink=/mnt/us/libkh/bin/fbink
work=$(mktemp -d /tmp/multivac-kindle.XXXXXX)
owns_display=0
owner_flag=/var/run/multivac-kiosk.display

release_display() {
    if [ "$owns_display" = 1 ]; then
        lipc-set-prop com.lab126.powerd preventScreenSaver 0 || :
        killall -CONT cvm 2>/dev/null || :
        rm -f "$owner_flag"
    fi
    rm -f "$work/incoming" "$work/screen" "$work/previous" "$work/frame.png" "$work/previous.png"
    rmdir "$work"
}
trap release_display EXIT
trap 'exit 0' HUP INT TERM

fetch() {
    if command -v curl >/dev/null 2>&1; then
        curl -fsS --max-time 6 --max-filesize "$3" -o "$2" "$base_url/$1"
    else
        wget -q -T 6 -O "$2" "$base_url/$1"
    fi
}

draw() {
    row=2
    eips -c
    while IFS= read -r line && [ "$row" -le 27 ]; do
        # Bound the text passed to the display, even if the server sends a malformed page.
        printf '%.32s\n' "$line" | {
            IFS= read -r text
            if [ -n "$text" ]; then
                eips 1 "$row" "$text"
            fi
        }
        row=$((row + 1))
    done < "$work/screen"
}

command -v eips >/dev/null
command -v lipc-set-prop >/dev/null
if [ "${1:-}" != --preview ]; then
    touch "$owner_flag"
    owns_display=1
    lipc-set-prop com.lab126.powerd preventScreenSaver 1
    lipc-set-prop com.lab126.cmd wirelessEnable 1 || :
    killall -STOP cvm 2>/dev/null || :
fi

draw_image() {
    [ -x "$fbink" ] || return 1
    fetch kindle.png "$work/frame.png" 262144 || return 1
    if ! cmp -s "$work/frame.png" "$work/previous.png"; then
        "$fbink" -g "file=$work/frame.png,w=-2,h=-2,halign=CENTER,valign=CENTER" || return 1
        mv "$work/frame.png" "$work/previous.png"
    fi
}

draw_text() {
    if fetch kindle.txt "$work/incoming" 4096 && [ "$(head -n 1 "$work/incoming")" = MULTIVAC-KINDLE/1 ]; then
        sed -n '2,27p' "$work/incoming" > "$work/screen"
    else
        printf 'MULTIVAC\n\nTelemetry unavailable\nServer: %s\nRetrying over Wi-Fi\n' "${base_url:-not set, see server.url}" > "$work/screen"
    fi
    if [ -f "$work/previous.png" ] || ! cmp -s "$work/screen" "$work/previous"; then
        draw
        mv "$work/screen" "$work/previous"
    fi
    rm -f "$work/previous.png"
}

while :; do
    draw_image || draw_text
    [ "${1:-}" != --preview ] || exit 0
    [ -f "$app_dir/autostart" ] || exit 0
    sleep 10
done
