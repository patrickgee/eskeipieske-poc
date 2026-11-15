"""Sound library for the ESP32-C3 egg.

sound_lab.py is only a library: importing it makes no sound. main.py
calls Speaker() at boot for the jingle; run Speaker().demo() from the
REPL to try every effect.

The ESP32-C3 has no DAC, so tones are generated with PWM on SPEAKER_PIN
(driving a passive buzzer, or a speaker through a transistor).

While a tone plays, its waveform is animated on the on-board 0.42"
72x40 SSD1306 OLED (SDA GPIO5, SCL GPIO6 - see NOTES.md). The display
is optional: if the driver or panel is missing the sound still plays
and only a hint is printed.
"""

import math
import time
from machine import I2C, Pin, PWM

SPEAKER_PIN = 4  # GPIO driving the buzzer/speaker - change to match the wiring

# --- OLED display (optional) -----------------------------------------------
# 0.42" 72x40 SSD1306 on I2C, SDA GPIO5 / SCL GPIO6 (confirmed by NOTES.md).
# A missing driver or panel never stops the sound; only a hint is printed.
DISPLAY_I2C_ID = 0
DISPLAY_SDA = 5
DISPLAY_SCL = 6
DISPLAY_ADDR = 0x3C  # usual SSD1306 I2C address (0x3D on some boards)
DISPLAY_WIDTH = 72
DISPLAY_HEIGHT = 40
WAVEFORM_FPS = 20    # target frames per second while a tone plays

# Semitone offsets within an octave, used to compute note frequencies
_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_freq(name):
    """Return the frequency in Hz for a note name like 'C4' or 'A#3'.

    Equal temperament with A4 = 440 Hz, so every octave works. (The old
    lookup table only knew C4..C7 and silently turned anything lower
    into silence, which is why low melodies played only a few tones.)
    """
    letter = name[0].upper()
    if letter not in _SEMITONES:
        raise ValueError(f"unknown note letter in {name!r}")
    semitone = _SEMITONES[letter]
    if name[1] == "#":
        semitone += 1
        octave = int(name[2:])
    else:
        octave = int(name[1:])
    midi = (octave + 1) * 12 + semitone
    return round(440 * 2 ** ((midi - 69) / 12))


class Speaker:
    """Play tones on a passive buzzer via PWM, with an OLED waveform."""

    def __init__(self, pin=SPEAKER_PIN):
        self.pwm = PWM(Pin(pin))
        self.pwm.duty_u16(0)  # silence: 0 % duty cycle
        self.display = self._init_display()

    @staticmethod
    def _init_display():
        """Return an SSD1306 display object, or None if there is none.

        A missing or miswired display must never stop the sound, so
        every failure only prints a hint.
        """
        try:
            import ssd1306
        except ImportError:
            print("[sound_lab] ssd1306 driver not on the board - no waveform display")
            print(
                "           install it with: mpremote connect /dev/ttyACM0 "
                "mip install github:micropython/micropython-lib/"
                "micropython/drivers/display/ssd1306/ssd1306.py"
            )
            return None
        try:
            i2c = I2C(
                DISPLAY_I2C_ID,
                sda=Pin(DISPLAY_SDA),
                scl=Pin(DISPLAY_SCL),
                freq=400000,
            )
            found = i2c.scan()
            if DISPLAY_ADDR not in found:
                print(
                    f"[sound_lab] no OLED at 0x{DISPLAY_ADDR:02x} on SDA "
                    f"{DISPLAY_SDA}/SCL {DISPLAY_SCL} (scan found {found}) "
                    "- check DISPLAY_SDA/DISPLAY_SCL"
                )
                return None
            return ssd1306.SSD1306_I2C(
                DISPLAY_WIDTH, DISPLAY_HEIGHT, i2c, addr=DISPLAY_ADDR
            )
        except OSError as exc:
            print(f"[sound_lab] OLED init failed ({exc}) - continuing without display")
            return None

    def _show_waveform(self, freq, seconds):
        """Animate the tone's waveform on the OLED for `seconds`.

        Without a display this is just a sleep, so the tone duration is
        always accurate. Tones shorter than a single frame (e.g. the
        siren's 20 ms steps) are not displayed, otherwise the sweep
        would slow down to the display's speed.
        """
        disp = self.display
        if disp is None or seconds < 1 / WAVEFORM_FPS:
            time.sleep(seconds)
            return
        frames = max(1, int(seconds * WAVEFORM_FPS))
        frame_s = seconds / frames
        # Higher pitch -> more cycles on screen and faster scrolling,
        # capped so the animation stays readable on the 72x40 panel.
        cycles = min(6, max(1, freq / 150))
        scroll = min(12, max(2, freq / 60))  # visual scroll speed
        mid = (DISPLAY_HEIGHT - 10) // 2
        amp = mid - 2
        step = 2 * math.pi * cycles / DISPLAY_WIDTH
        label = f"{freq}Hz"
        phase = 0.0
        for _ in range(frames):
            t0 = time.ticks_ms()
            disp.fill(0)
            for x in range(DISPLAY_WIDTH):
                disp.pixel(x, int(mid + amp * math.sin(step * x + phase)), 1)
            disp.text(label, 0, DISPLAY_HEIGHT - 10, 1)
            disp.show()
            phase += 2 * math.pi * scroll * frame_s
            rest = int(frame_s * 1000) - time.ticks_diff(time.ticks_ms(), t0)
            if rest > 0:
                time.sleep_ms(rest)

    def tone(self, freq, seconds=0.2, duty=30):
        """Play one continuous tone (freq in Hz) for `seconds`.

        The waveform is animated on the OLED while the tone plays.
        """
        if freq <= 0:
            self.pwm.duty_u16(0)
            time.sleep(seconds)  # silence still lasts the full duration
            return
        self.pwm.freq(int(freq))
        self.pwm.duty_u16(duty * 655)  # duty in %, scaled to 16 bit
        self._show_waveform(int(freq), seconds)
        self.pwm.duty_u16(0)

    def beep(self, seconds=0.2):
        """A single short beep."""
        self.tone(880, seconds)

    def melody(self, notes, note_seconds=0.15, gap=0.02):
        """Play a sequence of notes.

        Each entry in `notes` can be:
          "C5"           note name, played for `note_seconds`
          440            frequency in Hz, played for `note_seconds`
          ("C5", 0.5)    note name with its own duration in seconds
          (440, 0.5)     frequency in Hz with its own duration
          "gap"          silence for `note_seconds`
          ("gap", 0.3)   silence for 0.3 seconds

        A short `gap` pause is inserted after every sounded note.
        Unparseable names are announced and skipped instead of silently
        becoming silence.
        """
        for item in notes:
            if isinstance(item, (tuple, list)) and len(item) == 2:
                name, seconds = item
            else:
                name, seconds = item, note_seconds
            if seconds is None:
                seconds = note_seconds
            if isinstance(name, str) and name.lower() == "gap":
                self.pwm.duty_u16(0)
                time.sleep(seconds)
                continue
            if isinstance(name, (int, float)):
                freq = name
            else:
                try:
                    freq = note_freq(name)
                except (ValueError, IndexError):
                    print(f"melody: skipping unknown note {name!r}")
                    continue
            self.tone(freq, seconds)
            time.sleep(gap)

    def siren(self, cycles=3, bottom=400, top=1200, step_seconds=0.02):
        """Sweep up and down like a police siren.

        The steps are shorter than one display frame, so the sweep is
        not shown on the OLED (it would slow the sound down).
        """
        for _ in range(cycles):
            for freq in range(bottom, top, 50):
                self.tone(freq, step_seconds)
            for freq in range(top, bottom, -50):
                self.tone(freq, step_seconds)

    def demo(self):
        """Play every effect in sequence - handy as a wiring smoke test."""
        print("beep ...")
        self.beep()
        print("jingle ...")
        self.melody(["C5", "E5", "G5", "C6"])
        print("siren ...")
        self.siren()
        print("demo done")
