#!/usr/bin/env python3
"""Identify the firmware stored on the ESP32-C3 using esptool.

esptool talks to the ROM bootloader (it can reset the chip into download
mode automatically over the built-in USB-Serial-JTAG port, even when the
running firmware ignores serial input). The script:

1. reads the chip and flash info (flash_id)
2. dumps the whole flash to flash_dump.bin (reused on later runs unless
   --refresh is passed)
3. prints the partition table (at 0x8000, or wherever one is found)
4. decodes every ESP-IDF app description found (project name, version,
   IDF version) - this names the exact firmware, e.g. "micropython"
   or the Arduino sketch name
5. maps the used (non-erased) flash regions
6. extracts printable strings and flags interesting ones (URLs, SSIDs,
   sketch names, ...)
7. scans for well-known firmware signatures as a cross-check
"""

import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

DEFAULT_PORT = "/dev/ttyACM0"
# The dump lives next to this script (in tools/), no matter where it is
# run from - run the script from the project root so relative paths in
# the other tools keep working.
DUMP_FILE = Path(__file__).resolve().parent / "flash_dump.bin"

APP_DESC_MAGIC = struct.pack("<I", 0xABCD5432)  # esp_app_desc_t.magic_word
PARTITION_TABLE_OFFSET = 0x8000
PARTITION_ENTRY_MAGIC = b"\xaa\x50"  # little-endian on flash of 0x50AA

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

KEYWORDS = (
    "ssid", "wifi", "password", "passwd", "mqtt", "http", "token", "api",
    "server", "broker", "topic", "sketch", "platformio", "arduino",
    "firmware", "version", "update", "ota", "bluetooth", "config",
    "hostname", "secret", "url", "host",
)


def parse_args(argv):
    """Return (port, refresh) from command line arguments."""
    refresh = "--refresh" in argv
    ports = [arg for arg in argv if arg != "--refresh"]
    return (ports[0] if ports else DEFAULT_PORT), refresh


def find_esptool():
    for name in ("esptool", "esptool.py"):
        path = shutil.which(name)
        if path:
            return path
    sys.exit("esptool not found - install it with:  pipx install esptool")


def run_esptool(esptool, *args, port=DEFAULT_PORT, check=True):
    cmd = [esptool, "--port", port, *args]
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


def parse_partition_table(dump, offset=PARTITION_TABLE_OFFSET):
    rows = []
    while True:
        entry = dump[offset : offset + 32]
        if len(entry) < 32 or entry[:2] != PARTITION_ENTRY_MAGIC:
            break
        p_type, p_subtype = entry[2], entry[3]
        part_offset, part_size = struct.unpack_from("<II", entry, 4)
        # Entry layout: magic(2) type(1) subtype(1) offset(4) size(4)
        # -> the 16-byte label starts at byte offset 12, not 16.
        label = cstr(entry[12:28])
        if p_type > 1 or not label or part_size == 0 or part_offset >= len(dump):
            break
        if p_type == 0:
            kind = APP_SUBTYPES.get(p_subtype, f"app/0x{p_subtype:02x}")
        else:
            kind = f"data/0x{p_subtype:02x}"
        rows.append((label, kind, part_offset, part_size))
        offset += 32
    return rows


def find_partition_tables(dump):
    """Scan the whole dump for valid-looking partition tables."""
    tables = []
    start = 0
    while True:
        index = dump.find(PARTITION_ENTRY_MAGIC, start)
        if index == -1:
            break
        start = index + 1
        if index == PARTITION_TABLE_OFFSET:
            continue
        rows = parse_partition_table(dump, index)
        if rows:
            tables.append((index, rows))
    return tables


def print_partition_rows(rows):
    for label, kind, part_offset, part_size in rows:
        print(f"  {label:<10} {kind:<16} 0x{part_offset:06x}  {part_size // 1024} KB")


def used_regions(dump, block=4096):
    """Return (start, end) ranges of flash that is not erased (0xFF)."""
    erased = b"\xff" * block
    regions = []
    current = None
    for i in range(0, len(dump), block):
        chunk = dump[i : i + block]
        empty = chunk == erased[: len(chunk)]
        if not empty and current is None:
            current = i
        elif empty and current is not None:
            regions.append((current, i))
            current = None
    if current is not None:
        regions.append((current, len(dump)))
    return regions


def extract_strings(dump, min_len=8):
    return re.findall(rb"[\x20-\x7e]{%d,}" % min_len, dump)


def flag_interesting(strings, limit=60):
    flagged = []
    seen = set()
    for raw in strings:
        text = raw.decode("ascii", errors="replace")
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        if any(word in key for word in KEYWORDS):
            flagged.append(text)
    return flagged[:limit], len(flagged)


def main():
    port, refresh = parse_args(sys.argv[1:])

    if DUMP_FILE.exists() and not refresh:
        dump = DUMP_FILE.read_bytes()
        print(f"Reusing existing {DUMP_FILE} ({len(dump)} bytes).")
        print("Delete it or pass --refresh to read the flash again.\n")
    else:
        esptool = find_esptool()

        # 1. Connect to the ROM bootloader and read chip/flash info.
        result = run_esptool(esptool, "flash_id", port=port)
        size = parse_flash_size(result.stdout + result.stderr) or 4 * 1024 * 1024

        # 2. Dump the whole flash (fall back to the first 1 MB on failure).
        print(f"\nReading {size // 1024} KB of flash ...")
        result = run_esptool(
            esptool, "read_flash", "0", str(size), str(DUMP_FILE),
            port=port, check=False,
        )
        if result.returncode != 0:
            print("\nFull read failed - retrying with just the first 1 MB ...")
            result = run_esptool(
                esptool, "read_flash", "0", str(1024 * 1024), str(DUMP_FILE),
                port=port, check=False,
            )
            if result.returncode != 0:
                sys.exit("Could not read the flash.")
        dump = DUMP_FILE.read_bytes()
        print(f"\nSaved {len(dump)} bytes to {DUMP_FILE}\n")

    # 3. Partition table (at 0x8000, or wherever one is found).
    print("=== Partition table ===")
    rows = parse_partition_table(dump)
    if rows:
        print_partition_rows(rows)
    else:
        print(f"  (no partition table found at 0x{PARTITION_TABLE_OFFSET:x})")
        tables = find_partition_tables(dump)
        if tables:
            print(f"  {len(tables)} candidate table(s) found elsewhere:")
            for offset, candidate_rows in tables[:5]:
                print(f"  --- candidate at 0x{offset:06x} ---")
                print_partition_rows(candidate_rows)
        else:
            print("  (no valid partition table anywhere in the dump)")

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

    # 5. Used (non-erased) flash regions.
    print("\n=== Used (non-erased) flash regions ===")
    regions = used_regions(dump)
    for start, end in regions:
        print(f"  0x{start:06x}-0x{end:06x}  ({(end - start) // 1024} KB)")
    if not regions:
        print("  (flash is completely erased)")

    # 6. Interesting strings.
    print("\n=== Interesting strings ===")
    strings = extract_strings(dump)
    flagged, total = flag_interesting(strings)
    print(f"  ({len(strings)} strings, {total} flagged)")
    for text in flagged:
        print(f"  {text}")
    if not flagged:
        print("  (none found)")

    # 7. Signature scan as a cross-check.
    print("\n=== Known firmware signatures ===")
    lowered = dump.lower()
    found = [name for name, sig in SIGNATURES.items() if sig in lowered]
    print("  " + (", ".join(found) if found else "(none found)"))


if __name__ == "__main__":
    main()
