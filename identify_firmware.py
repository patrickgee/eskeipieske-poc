#!/usr/bin/env python3
"""Identify the firmware stored on the ESP32-C3 using esptool.

esptool talks to the ROM bootloader (it can reset the chip into download
mode automatically over the built-in USB-Serial-JTAG port, even when the
running firmware ignores serial input). The script:

1. reads the chip and flash info (flash_id)
2. dumps the whole flash to flash_dump.bin
3. prints the partition table
4. decodes every ESP-IDF app description found (project name, version,
   IDF version) - this names the exact firmware, e.g. "micropython"
   or the Arduino sketch name
5. scans for well-known firmware signatures as a cross-check
"""

import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyACM0"
DUMP_FILE = Path("flash_dump.bin")

APP_DESC_MAGIC = struct.pack("<I", 0xABCD5432)  # esp_app_desc_t.magic_word
PARTITION_TABLE_OFFSET = 0x8000
PARTITION_ENTRY_MAGIC = b"\x50\xaa"

APP_SUBTYPES = {0x00: "factory", 0x20: "test"}
APP_SUBTYPES.update({0x10 + i: f"ota_{i}" for i in range(16)})

SIGNATURES = {
    "MicroPython": b"micropython",
    "CircuitPython": b"circuitpython",
    "Arduino": b"arduino",
    "ESP-IDF": b"esp-idf",
    "Tasmota": b"tasmota",
    "ESPHome": b"esphome",
    "WLED": b"wled",
    "NodeMCU": b"nodemcu",
}


def find_esptool():
    for name in ("esptool", "esptool.py"):
        path = shutil.which(name)
        if path:
            return path
    sys.exit("esptool not found - install it with:  pipx install esptool")


def run_esptool(esptool, *args, check=True):
    cmd = [esptool, "--port", PORT, *args]
    print(f"$ {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    print(output if output else "(no output)")
    if check and result.returncode != 0:
        sys.exit(
            "\nesptool could not talk to the chip. If it failed to connect:\n"
            "  1. hold the BOOT button\n"
            "  2. tap RESET (or unplug/replug the USB cable) while holding BOOT\n"
            "  3. release BOOT and run this script again"
        )
    return result


def parse_flash_size(output):
    match = re.search(r"[Ff]lash [Ss]ize:\s*([\d.]+)\s*(KB|MB)", output)
    if not match:
        return None
    value = float(match.group(1))
    return int(value * (1024 * 1024 if match.group(2) == "MB" else 1024))


def cstr(raw):
    """Decode a NUL-terminated ASCII field; '' if it is not valid text."""
    raw = raw.split(b"\x00", 1)[0]
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        return ""
    return text if text.isprintable() else ""


def parse_app_descriptions(dump):
    """Find esp_app_desc_t structs (magic 0xABCD5432) and decode them."""
    apps = []
    start = 0
    while True:
        index = dump.find(APP_DESC_MAGIC, start)
        if index == -1:
            break
        start = index + 4
        fields = dump[index : index + 256]
        version, project, time_str, date_str, idf_ver = struct.unpack_from(
            "<32s32s16s16s32s", fields, 16
        )
        app = {
            "offset": index,
            "project": cstr(project),
            "version": cstr(version),
            "built": " ".join(filter(None, (cstr(date_str), cstr(time_str)))),
            "idf": cstr(idf_ver),
        }
        if app["project"]:
            apps.append(app)
    return apps


def parse_partition_table(dump):
    rows = []
    offset = PARTITION_TABLE_OFFSET
    while True:
        entry = dump[offset : offset + 32]
        if len(entry) < 32 or entry[:2] != PARTITION_ENTRY_MAGIC:
            break
        p_type, p_subtype = entry[2], entry[3]
        part_offset, part_size = struct.unpack_from("<II", entry, 4)
        label = cstr(entry[16:32])
        if p_type == 0:
            kind = APP_SUBTYPES.get(p_subtype, f"app/0x{p_subtype:02x}")
        elif p_type == 1:
            kind = f"data/0x{p_subtype:02x}"
        else:
            kind = f"type{p_type}/0x{p_subtype:02x}"
        rows.append((label, kind, part_offset, part_size))
        offset += 32
    return rows


def main():
    esptool = find_esptool()

    # 1. Connect to the ROM bootloader and read chip/flash info.
    result = run_esptool(esptool, "flash_id")
    size = parse_flash_size(result.stdout + result.stderr) or 4 * 1024 * 1024

    # 2. Dump the whole flash (fall back to the first 1 MB on failure).
    print(f"\nReading {size // 1024} KB of flash ...")
    result = run_esptool(
        esptool, "read_flash", "0", str(size), str(DUMP_FILE), check=False
    )
    if result.returncode != 0:
        print("\nFull read failed - retrying with just the first 1 MB ...")
        result = run_esptool(
            esptool, "read_flash", "0", str(1024 * 1024), str(DUMP_FILE), check=False
        )
        if result.returncode != 0:
            sys.exit("Could not read the flash.")
    dump = DUMP_FILE.read_bytes()
    print(f"\nSaved {len(dump)} bytes to {DUMP_FILE}\n")

    # 3. Partition table.
    print("=== Partition table ===")
    rows = parse_partition_table(dump)
    if rows:
        for label, kind, part_offset, part_size in rows:
            print(
                f"  {label:<10} {kind:<16} 0x{part_offset:06x}  {part_size // 1024} KB"
            )
    else:
        print("  (no partition table found at 0x8000)")

    # 4. App images.
    print("\n=== App images (ESP-IDF app descriptions) ===")
    apps = parse_app_descriptions(dump)
    if apps:
        for app in apps:
            print(
                f"  @0x{app['offset']:06x}: project={app['project']!r} "
                f"version={app['version']!r} idf={app['idf']!r} built={app['built']!r}"
            )
    else:
        print("  (none found)")

    # 5. Signature scan as a cross-check.
    print("\n=== Known firmware signatures ===")
    lowered = dump.lower()
    found = [name for name, sig in SIGNATURES.items() if sig in lowered]
    print("  " + (", ".join(found) if found else "(none found)"))


if __name__ == "__main__":
    main()
