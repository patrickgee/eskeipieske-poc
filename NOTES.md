# The ESP32-C3 egg — investigation notes

Everything we learned about the little ESP32-C3 board ("the egg") connected
to `/dev/ttyACM0`, before we started changing anything.

## Hardware

- Chip: ESP32-C3 (QFN32), revision v0.4 — single-core RISC-V, WiFi + BLE
- Flash: 4 MB embedded XMC flash (manufacturer 46, device 4016)
- Crystal: 40 MHz
- MAC: `10:b4:1d:67:2e:ec`
- USB: built-in USB-Serial-JTAG, shows up as `/dev/ttyACM0`; esptool can
  reset it into download mode on its own (no BOOT button presses needed)

## Firmware as found

- A compiled Arduino C++ sketch — not Python. No REPL, prints nothing,
  ignores serial input (`probe_esp32.py`: no banner, no reaction to Ctrl+C,
  writes time out because nothing on the board reads them).
- App description at flash offset 0x10020:
  - project: `arduino-lib-builder` — with arduino-esp32 core 3.x the app
    description is precompiled, so the sketch's own name is not recorded
  - version: `2f061cb` (the core's git commit)
  - ESP-IDF: `v5.3.2-282-gcfea4f7c98-dirty` → arduino-esp32 core **3.1.1**
  - built: Jan 6 2025 12:12:35
- Built on a Windows machine: strings reference
  `C:\Users\Administrator\AppData\Local\Arduino15\packages\esp32\hardware\esp32\3.1.1\...`
- Linked-in core modules hint at RMT (`esp32-hal-rmt.c`) and the built-in
  web server (`ESPHTTPD`) — the sketch may use them, or they may just be
  pulled in by the core.
- No WiFi credentials, URLs, hostnames or other custom strings anywhere in
  the dump — every flagged string is standard Arduino/ESP-IDF boilerplate.
- What the sketch actually *does* is unknown. If we ever need to know, the
  dump can be disassembled (RISC-V), but that is a big job for little gain.

## Flash layout

Used (non-erased) regions — everything else is erased 0xFF:

| Region            | Size  | Content                                  |
|-------------------|-------|------------------------------------------|
| 0x000000–0x005000 | 20 KB | bootloader                               |
| 0x008000–0x009000 | 4 KB  | partition table                          |
| 0x00e000–0x05e000 | 320 KB | app (starts at the standard 0x10000)    |

- Nothing above 0x5e000 was ever written — the egg never had more firmware
  than this.
- The NVS region (0x9000–0xe000) is erased → the sketch never stored
  settings.
- Our first scan reported "no partition table anywhere". That was a bug in
  our scanner: it searched for the entry magic as bytes `50 AA`, but the
  magic 0x50AA is stored little-endian, i.e. `AA 50` on flash. Fixed in
  `identify_firmware.py` — re-run it (it reuses the cached dump) to see
  the actual table.

## Backup

- `flash_dump.bin` is a complete 4 MB image of the original firmware.
- Restore the egg to exactly this state with:
  `esptool --port /dev/ttyACM0 write_flash 0 flash_dump.bin`

## Tooling in this repo

- `probe_esp32.py` — talks to the *running* firmware over serial (REPL
  detection, file listing). Useless while an Arduino sketch runs; useful
  again once MicroPython is on the board.
- `identify_firmware.py` — reads and analyzes the flash via esptool (ROM
  bootloader, always works). Caches the dump in `flash_dump.bin`;
  `--refresh` re-reads it. Keep the dump out of git (4 MB binary, may
  contain secrets once we flag them).

## Next: sound experiments

- Goal: a tiny speaker on one GPIO pin, and we find out what sounds the
  simplest possible setup can make.
- The ESP32-C3 has **no DAC** — every sound is a PWM square wave from the
  LEDC peripheral. Perfect for beeps, sirens and melodies; not for playing
  recorded audio.
- Wiring: speaker between **GPIO4** and **GND** (change `SPEAKER_PIN` in
  `sound_lab.py` if you use another pin). A piezo buzzer can be connected
  directly; a small 8 Ω speaker needs a ~100 Ω resistor in series, because
  a GPIO pin may only source ~20 mA.
- Plan: flash MicroPython (ESP32_GENERIC_C3 build) so we can experiment
  interactively from the REPL. The original firmware is backed up (above).
- `sound_lab.py` runs on the egg and provides `tone`, `beep`, `sweep`,
  `siren` and `melody`.
