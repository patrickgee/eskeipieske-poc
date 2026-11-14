#!/usr/bin/env python3
"""Probe the ESP32-C3 on /dev/ttyACM0 to see what firmware and files it has.

Tries to interrupt whatever is running, reach a REPL, identify the
interpreter, and (if it is MicroPython/CircuitPython) list the files.
"""

import sys
import time

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyACM0"
BAUD = 115200


def read_until_quiet(ser, quiet_seconds=0.5, max_seconds=3.0):
    """Read from the port until no new data arrives for quiet_seconds."""
    ser.timeout = 0.1
    data = bytearray()
    start = time.time()
    last_data = time.time()
    while time.time() - last_data < quiet_seconds and time.time() - start < max_seconds:
        chunk = ser.read(512)
        if chunk:
            data.extend(chunk)
            last_data = time.time()
    return bytes(data)


def send(ser, data):
    """Write to the port without ever hanging forever.

    If the board never reads the bytes (e.g. it is running a compiled
    sketch that ignores serial input) the OS buffer fills up and a plain
    write() would block indefinitely. A write timeout turns that into
    a diagnostic instead of a hang.
    """
    try:
        ser.write(data)
        return True
    except serial.SerialTimeoutException:
        print("[!] Board did not accept the data (write timed out) -")
        print("    it is probably not reading serial input.")
        return False


def main():
    try:
        ser = serial.Serial(PORT, BAUD, timeout=0.1, write_timeout=1.0)
    except serial.SerialException as exc:
        sys.exit(
            f"Could not open {PORT}: {exc}\n"
            "(Check permissions; on Linux add yourself to the 'dialout' group.)"
        )

    with ser:
        # 1. Capture anything the board prints on connect (boot banner).
        time.sleep(0.5)
        boot = read_until_quiet(ser, quiet_seconds=0.3, max_seconds=1.5)
        print("=== Boot banner ===")
        print(boot.decode(errors="replace") or "(nothing printed on connect)")
        print()

        # 2. Try to reach a REPL: Enter, then Ctrl+C twice.
        send(ser, b"\r\n")
        time.sleep(0.2)
        send(ser, b"\x03\x03")
        banner = read_until_quiet(ser)
        print("=== Output after Ctrl+C ===")
        print(banner.decode(errors="replace") or "(no response)")
        print()

        # 3. Ask whatever is listening to identify itself.
        send(ser, b"import sys; print(sys.implementation); print(sys.platform)\r\n")
        ident = read_until_quiet(ser)
        print("=== Identification ===")
        print(ident.decode(errors="replace") or "(no response)")
        print()

        # 4. If it is MicroPython/CircuitPython, list the files.
        lowered = ident.lower()
        if b"micropython" in lowered or b"circuitpython" in lowered:
            send(ser, b"import os; print(os.listdir())\r\n")
            listing = read_until_quiet(ser)
            print("=== Filesystem ===")
            print(listing.decode(errors="replace"))
        else:
            print("No MicroPython/CircuitPython REPL detected. The board may be")
            print("running a compiled Arduino/ESP-IDF sketch, or CircuitPython")
            print("with the REPL disabled - check for a mounted 'CIRCUITPY' USB drive.")


if __name__ == "__main__":
    main()
