#!/usr/bin/env python3
"""Flash MicroPython onto the ESP32-C3 egg and upload the sound lab.

Automates the firmware steps of the sound-lab plan:

1. downloads the latest ESP32_GENERIC_C3 MicroPython .bin from
   micropython.org (cached in this directory; delete the file to re-download)
2. flashes it with esptool (--erase-all wipes the old Arduino sketch and
   its partitions - the original firmware is backed up in flash_dump.bin)
3. uploads sound_lab.py and main.py with mpremote (main.py plays the
   boot jingle; without it the board stays silent at start-up)
4. runs a short beep as a smoke test

Requirements:
  pipx install esptool     (or: sudo apt install esptool)
  pipx install mpremote    (or: pip install mpremote; the script also tries
                            `python3 -m mpremote` when the command is not on PATH)

Afterwards, open an interactive REPL with:
  mpremote connect /dev/ttyACM0

Restore the original firmware anytime with:
  esptool --port /dev/ttyACM0 write_flash 0 flash_dump.bin
"""

import glob
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DEFAULT_PORT = "/dev/ttyACM0"
FIRMWARE_PAGE = "https://micropython.org/download/ESP32_GENERIC_C3/"
SOUND_LAB = Path("sound_lab.py")
MAIN = Path("main.py")


def find_tool(*names, hint):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    sys.exit(f"{names[0]} not found - install it with:  {hint}")


def find_mpremote():
    """Return the command (as a list) that runs mpremote on this system.

    Prefers the standalone `mpremote` executable; falls back to
    `python3 -m mpremote` for installs where the script directory is
    not on PATH (e.g. `pip install --user mpremote`).
    """
    path = shutil.which("mpremote")
    if path:
        return [path]
    probe = subprocess.run(
        [sys.executable, "-m", "mpremote", "--help"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if probe.returncode == 0:
        return [sys.executable, "-m", "mpremote"]
    sys.exit("mpremote not found - install it with:  pipx install mpremote")


def detect_port(port):
    """Fall back to any connected serial device if the default port is absent."""
    if not port.startswith("/dev/") or Path(port).exists():
        return port
    candidates = sorted(
        device
        for pattern in ("/dev/ttyACM*", "/dev/ttyUSB*")
        for device in glob.glob(pattern)
    )
    if candidates:
        fallback = candidates[-1]  # highest number = most recently plugged in
        print(f"[!] {port} not found - using {fallback} instead")
        return fallback
    return port


def download_firmware():
    """Return the path of the latest ESP32_GENERIC_C3 firmware image."""
    print(f"Looking up the latest firmware on {FIRMWARE_PAGE} ...")
    try:
        with urllib.request.urlopen(FIRMWARE_PAGE, timeout=30) as resp:
            html = resp.read().decode()
    except OSError as exc:
        sys.exit(
            f"Could not reach {FIRMWARE_PAGE}: {exc}\n"
            "Download the .bin manually and place it in this directory."
        )
    links = [link for link in re.findall(r'href="([^"]+\.bin)"', html)
             if "ESP32_GENERIC_C3-" in link]
    if not links:
        sys.exit(
            "No firmware download link found - download the .bin manually "
            f"from {FIRMWARE_PAGE} and place it in this directory."
        )
    url = max(links)  # names start with a date, so the largest is the newest
    if url.startswith("/"):
        url = "https://micropython.org" + url
    path = Path(url.rsplit("/", 1)[-1])
    if path.exists():
        print(f"Reusing cached {path}")
        return path
    print(f"Downloading {url} ...")
    try:
        urllib.request.urlretrieve(url, path)
    except OSError as exc:
        sys.exit(f"Download failed: {exc}")
    print(f"Saved {path} ({path.stat().st_size} bytes)")
    return path


def flash(port, firmware):
    esptool = find_tool("esptool", "esptool.py", hint="pipx install esptool")
    cmd = [
        esptool, "--port", port, "--chip", "esp32c3",
        "write_flash", "--erase-all", "-z", "0", str(firmware),
    ]
    print("$", " ".join(cmd))
    if subprocess.run(cmd).returncode != 0:
        sys.exit(
            "\nFlashing failed. If esptool could not connect:\n"
            "  1. hold the BOOT button\n"
            "  2. tap RESET (or unplug/replug the USB cable) while holding BOOT\n"
            "  3. release BOOT and run this script again"
        )


def mpremote_run(mpremote, port, *args, timeout=60):
    cmd = [*mpremote, "connect", port, *args]
    print("$", " ".join(cmd))
    try:
        result = subprocess.run(cmd, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def upload_file(mpremote, port, path, attempts=5):
    """Copy one file to the board, retrying while the board reboots."""
    for attempt in range(1, attempts + 1):
        if mpremote_run(mpremote, port, "cp", str(path), ":"):
            return True
        print(f"[!] upload attempt {attempt} failed - the board may still be")
        print("    rebooting; retrying in 3 seconds ...")
        time.sleep(3)
    return False


def upload_and_test(port):
    mpremote = find_mpremote()
    if not SOUND_LAB.exists():
        sys.exit(f"{SOUND_LAB} not found in this directory.")

    if Path(port).exists() and not os.access(port, os.R_OK | os.W_OK):
        print(f"[!] {port} is not writable by this user - if mpremote cannot")
        print("    connect, add yourself to the dialout group and log in again:")
        print("    sudo usermod -aG dialout $USER")

    if not upload_file(mpremote, port, SOUND_LAB):
        sys.exit(
            "Could not upload sound_lab.py. If the board is connected but "
            "never answers, the REPL may not be on the USB port - check the "
            "MicroPython ESP32_GENERIC_C3 documentation."
        )

    if MAIN.exists():
        if not upload_file(mpremote, port, MAIN):
            sys.exit("Could not upload main.py.")
        print("main.py uploaded - it plays the boot jingle on the next reset.")
    else:
        print(f"[!] {MAIN} not found - the board will stay silent at boot.")

    for attempt in range(1, 4):
        if mpremote_run(
            mpremote, port, "exec", "import sound_lab; print('sound lab ready')"
        ):
            break
        print(f"[!] import attempt {attempt} failed - retrying in 2 seconds ...")
        time.sleep(2)
    else:
        sys.exit("sound_lab.py was uploaded but could not be imported.")

    print("\nSmoke test - you should hear a beep ...")
    mpremote_run(mpremote, port, "exec", "import sound_lab; sound_lab.Speaker().beep()")


def main():
    port = detect_port(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PORT)
    firmware = download_firmware()
    flash(port, firmware)
    print("\nBoard reset - waiting for MicroPython to boot ...")
    time.sleep(3)
    upload_and_test(port)
    print(f"\nDone. Interactive REPL:  mpremote connect {port}")
    print("main.py plays the boot jingle on every reset; remove it with:")
    print(f"  mpremote connect {port} fs rm :main.py")
    print(f"Restore the original firmware:  esptool --port {port} write_flash 0 flash_dump.bin")


if __name__ == "__main__":
    main()
