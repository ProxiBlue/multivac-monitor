# Setting up the Kindle

This is how mine is set up: a Kindle Paperwhite (758x1024 screen) on firmware 5.12.2.2. Other models and firmware can differ. If a step does not match yours, ask your coding agent to adapt the scripts in `kindle/`.

Jailbreaking is your call and your risk. It is your hardware, but a bad step can leave a Kindle that needs a factory reset (or worse). Read the guide properly first.

## 1. Jailbreak

Follow the Kindle Modding Wiki: https://kindlemodding.org/jailbreaking/

After the jailbreak, any `.sh` file you put in the Kindle's `documents` folder shows up in the library as a book. Opening it runs the script. That is how the kiosk gets installed.

## 2. FBInk

`run.sh` draws the frame with FBInk and expects it at `/mnt/us/libkh/bin/fbink` (where it is on mine). If yours is somewhere else, change the `fbink=` line in `kindle/run.sh`.

Without FBInk it still works, it just falls back to a plain text version (from `/kindle.txt`) drawn with the Kindle's own `eips`.

## 3. Copy the files

Plug the Kindle into the PC over USB, so it shows up as a drive.

1. Copy the `kindle` folder of this repo to the Kindle as `extensions/multivac`. (So `run.sh` ends up at `extensions/multivac/run.sh`.)
2. In that folder, create a file called `server.url` with one line, the dashboard's address. For example: `http://192.168.1.20:18765`
3. Copy `Check Multivac Kiosk.sh`, `Enable Multivac Kiosk.sh` and `Disable Multivac Kiosk.sh` into the Kindle's `documents` folder.
4. Eject the Kindle.

## 4. Check, then enable

1. Make sure the Kindle is on the same Wi-Fi as the PC.
2. Open **Check Multivac Kiosk** from the library. It writes `multivac-kiosk-check.txt` to the root of the Kindle drive. Plug in over USB and read it. It should end with "prerequisites are available".
3. Open **Enable Multivac Kiosk**. It adds a boot job (it briefly remounts the system partition read-write to do so) and writes its result to `multivac-kiosk-install.txt`.
4. Restart the Kindle. About 45 seconds after the home screen comes up, the dashboard takes over the screen.

From then on it fetches a new frame every 10 seconds and only redraws when the picture changed. It keeps the screen and Wi-Fi awake, so leave it on its charger.

If the PC or Wi-Fi is down it shows "Telemetry unavailable" with the server address it is trying.

## Turning it off

The kiosk owns the screen, so you can't reach the library while it runs.

1. Plug the Kindle in over USB and delete `extensions/multivac/autostart`.
2. Eject it, then restart the Kindle. Without `autostart` the boot job stops itself, so you get the normal Kindle screen.

To start it again, open **Enable Multivac Kiosk** again. To stop it from the library (when you can get there), open **Disable Multivac Kiosk**.

## Copying files while it runs

The kiosk checks for `autostart` every 10 seconds and lets go of the screen when it can't see it, which should also happen while the drive is shared over USB. If the dashboard does not come back after you eject, restart the Kindle.
