# The ESP32-C3 egg — investigation notes

Everything we learned about the little ESP32-C3 board ("the egg") connected
to `/dev/ttyACM0`, before we started changing anything.

## Hardware

- Board: 01Space ESP32-C3 with a 0.42" 72x40 SSD1306 OLED on I2C
  (SDA GPIO5, SCL GPIO6) — see `oled.py`
- Chip: ESP32-C3 (QFN32), revision v0.4 — single-core RISC-V, WiFi + BLE
- Flash: 4 MB embedded XMC flash (manufacturer 46, device 4016)
- Crystal: 40 MHz
- MAC: `10:b4:1d:67:2e:ec`
- USB: built-in USB-Serial-JTAG, shows up as `/dev/ttyACM0`; esptool can
  reset it into download mode on its own (no BOOT button presses needed)

## Current pin map

| GPIO | Use                                        |
|------|--------------------------------------------|
| 0    | Servo PWM (SG90, 50 Hz)                    |
| 1    | Buzzer/speaker (PWM square wave)           |
| 3–6  | Keypad rows (input, pull-up)               |
| 7–10 | Keypad columns (open-drain)                |
| 5/6  | *shared* with the OLED I2C bus (SDA/SCL)   |

Rows 5/6 sharing the I2C bus is safe because the keypad rows are inputs
with pull-ups and the columns are open-drain (they release instead of
driving high). `oled.py` recovers the bus when a held key corrupts a
transaction. Keypad columns sit on GPIO 8/9 (strapping pins) — works,
since the open-drain lines are released at boot.

## Display ownership

The OLED is used only by the keypad game (`keypad_game.py`): code entry,
feedback, hints and the win screen. `sound_lab.py` no longer contains any
display code — the earlier waveform/waterfall visualizations were removed,
so sound never draws on the screen.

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
| 0x00e000–0x05e000 | 320 KB | otadata (0xe000) + app (0x10000)         |

- Nothing above 0x5e000 was ever written — the egg never had more firmware
  than this.
- The NVS region (0x9000–0xe000) is erased → the sketch never stored
  settings.
- Our first scans reported "no partition table anywhere". Two scanner bugs:
  the entry magic was searched as `50 AA` (wrong endianness — fixed), and
  the 16-byte label was read at byte offset 16 instead of 12 (magic 2 +
  type 1 + subtype 1 + offset 4 + size 4 = 12), so short labels looked
  empty and parsing aborted. The garbled "candidates" from the buggy run
  were label tails: `ata` = otadata, `fs` = spiffs, `dump` = coredump.
- Inferred table (the fixed script confirms it on re-run):
  nvs @0x9000, otadata @0xe000 (8 KB), app @0x10000, `fs` (SPIFFS)
  @0x290000 (1408 KB), `dump` (coredump) @0x3f0000 (64 KB).
- otadata (0xe000–0x10000) is written → the bootloader boots the app via
  OTA data.

## Backup

- `tools/flash_dump.bin` is a complete 4 MB image of the original firmware.
- Restore the egg to exactly this state with:
  `esptool --port /dev/ttyACM0 write_flash 0 tools/flash_dump.bin`

## Tooling in this repo

- `tools/probe_esp32.py` — talks to the *running* firmware over serial
  (REPL detection, file listing). Useless while an Arduino sketch runs;
  useful again once MicroPython is on the board.
- `tools/identify_firmware.py` — reads and analyzes the flash via esptool
  (ROM bootloader, always works). Caches the dump in `tools/flash_dump.bin`;
  `--refresh` re-reads it. Keep the dump out of git (4 MB binary, may
  contain secrets once we flag them).
- `tools/flash_micropython.py` — downloads the latest ESP32_GENERIC_C3
  MicroPython image, flashes it (`--erase-all`), uploads `sound_lab.py`
  with mpremote and runs a beep smoke test.

## Troubleshooting

- **mpremote REPL: keys not echoed, no response.** Usually a stale session
  (the board reset while connected), a second terminal holding the port
  (the readers split the bytes, so the echo vanishes), or the board
  brownout-resetting. In order: press Enter, then Ctrl+C twice, then
  Ctrl+D (soft reset — prints the banner and `>>>`); exit with Ctrl+]
  and start `mpremote` again; make sure only one terminal uses
  `/dev/ttyACM0`; check the port with `pyserial-ports`; unplug/replug
  the USB cable to power-cycle (the egg boots fine with the speaker
  attached — the pin is silent until PWM starts).
- **Board dies when the speaker plays at full duty.** Brownout from
  driving a coil speaker without a series resistor. Unplug the speaker,
  power-cycle, lower the duty in `sound_lab.py` (e.g. `duty(40)`),
  re-upload with `mpremote connect /dev/ttyACM0 cp sound_lab.py :`,
  reconnect the speaker.
- **Sanity check without the REPL:** `mpremote exec "print('alive')"`.
- **Worst case:** restore the original firmware with
  `esptool --port /dev/ttyACM0 write_flash 0 tools/flash_dump.bin`.

## Sound experiments

- Goal: a tiny speaker on one GPIO pin, and we find out what sounds the
  simplest possible setup can make.
- The ESP32-C3 has **no DAC** — every sound is a PWM square wave from the
  LEDC peripheral. Perfect for beeps, sirens and melodies; not for playing
  recorded audio.
- Wiring: speaker between **GPIO1** and **GND**. No series resistor is
  available. `sound_lab.py` defaults to 80 % duty for volume — the first
  tests at 12.5 % were too quiet. If the board resets or the pin gets hot,
  lower the duty (e.g. `sound_lab.duty(40)`); a coil speaker at full duty
  without a resistor is on the edge.
- `tools/flash_micropython.py` flashes MicroPython (ESP32_GENERIC_C3) and
  uploads the sound lab. The original firmware is backed up (above).
- `sound_lab.py` provides `tone`, `beep`, `siren`, `melody` and `playlist`.
- `oled.py` (0.42" SSD1306) drives the display for the keypad game; it
  needs the `ssd1306` module, which we can install with mpremote once
  MicroPython is on the board.
