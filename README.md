# eskeipieske-poc

Experiments with a tiny ESP32-C3 board ("the egg"): a 01Space module with a
built-in 0.42" 72x40 SSD1306 OLED, reflashed with MicroPython and turned into
a sound lab — PWM tones, melodies and visualizations — plus an SG90 servo on
a Scotch yoke for synchronized mechanical motion.

## Hardware

- Board: 01Space ESP32-C3 (single-core RISC-V, WiFi + BLE, 4 MB flash)
- Display: 0.42" 72x40 SSD1306 on I2C (SDA GPIO5, SCL GPIO6)
- Speaker/buzzer: passive buzzer on GPIO4 (the ESP32-C3 has no DAC, so all
  sound is a PWM square wave from the LEDC peripheral)
- Servo: SG90 microservo on GPIO3 (50 Hz PWM)

## Repository layout

| Path           | Purpose                                                    |
|----------------|------------------------------------------------------------|
| `main.py`      | Boot script: plays the start-up sound on the board          |
| `sound_lab.py` | Sound library: tones, melodies, playlists, OLED visuals     |
| `melodies.py`  | Melody library (mechanical effects, jingles, sonar, ...)    |
| `servo.py`     | SG90 servo choreography synced with the speaker             |
| `oled.py`      | 72x40 SSD1306 driver (applies the panel's column offset)    |
| `ssd1306.py`   | Generic SSD1306 driver (fallback)                           |
| `diagram.json` | Wokwi simulation wiring (OLED, buzzer, servo)               |
| `wokwi.toml`   | Wokwi project configuration                                 |
| `NOTES.md`     | Hardware/firmware investigation notes and troubleshooting   |

## Helper scripts (not committed)

The `tools/` directory holds the local flashing/probing tooling and binary
artifacts. It is deliberately gitignored (binaries, machine-specific paths):

| File                   | Purpose                                              |
|------------------------|------------------------------------------------------|
| `tools/flash_micropython.py` | Flashes MicroPython and uploads the sound lab  |
| `tools/identify_firmware.py` | Dumps and identifies the firmware on the flash |
| `tools/probe_esp32.py`       | Serial REPL/file probing tool                  |
| `tools/flash_dump.bin`       | Backup of the original factory firmware        |

Run them from the project root, e.g. `python tools/flash_micropython.py`.

## Getting started

1. Install [esptool](https://github.com/espressif/esptool) and
   [mpremote](https://docs.micropython.org/en/latest/reference/mpremote.html):
   `pip install esptool mpremote`
2. Flash MicroPython and upload the sound lab:
   `python tools/flash_micropython.py`
3. The egg plays a jingle at boot. Open the REPL with `mpremote` and try:

       import sound_lab, melodies
       spk = sound_lab.Speaker()
       spk.demo()
       spk.playlist(melodies.engine_melody, times=4)

## Wokwi simulation

The repository root contains `diagram.json` and `wokwi.toml` alongside the
firmware files, so the project can be simulated in a browser at
[wokwi.com](https://wokwi.com) without any hardware.

## Safety notes

- Driving a coil speaker at high PWM duty without a series resistor can
  brown out the board — see `NOTES.md` and `sound_lab.duty()`.
- The original factory firmware is backed up as `tools/flash_dump.bin`
  (intentionally not committed). Restore it with:
  `esptool --port /dev/ttyACM0 write_flash 0 tools/flash_dump.bin`

See `NOTES.md` for the full investigation log and troubleshooting guide.
