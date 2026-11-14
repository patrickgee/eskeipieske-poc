"""Sound lab for the ESP32-C3 egg: a tiny speaker on one GPIO pin.

Wiring (no series resistor available):
  speaker +  ->  GPIO4 (change SPEAKER_PIN below if you used another pin)
  speaker -  ->  GND

Without a series resistor the GPIO pin drives the speaker directly:
  * A piezo buzzer is fine like this - pass duty=0x8000 for full volume.
  * A magnetic speaker (a coil) draws far more current than a GPIO pin
    can safely source. The low default DUTY keeps the average current
    down. If the board resets, the USB connection drops or the pin gets
    hot, stop and add a ~100 ohm resistor before trying again.

The ESP32-C3 has no DAC, so every sound is a square wave generated with
the LEDC PWM peripheral. That is perfect for beeps, sirens and melodies -
not for playing recorded audio.

Run on the egg (MicroPython):
  import sound_lab
  s = sound_lab.Speaker()
  s.beep()
  s.demo()
"""

import time

from machine import PWM, Pin

SPEAKER_PIN = 4   # the pin the speaker is connected to
DUTY = 0x2000     # 12.5 % duty - gentle on the pin without a series resistor (piezo: 0x8000)

NOTE_FREQS = {
    "C4": 262, "D4": 294, "E4": 330, "F4": 349, "G4": 392, "A4": 440,
    "B4": 494, "C5": 523, "D5": 587, "E5": 659, "F5": 698, "G5": 784,
    "A5": 880, "B5": 988, "C6": 1047, "D6": 1175, "E6": 1319, "G6": 1568,
}


class Speaker:
    """Drive a speaker with a PWM square wave on one pin."""

    def __init__(self, pin=SPEAKER_PIN):
        self.pwm = PWM(Pin(pin))
        self.pwm.duty_u16(0)  # start silent

    def tone(self, freq, ms=300, duty=DUTY):
        """Play one tone for `ms` milliseconds."""
        self.pwm.freq(int(freq))
        self.pwm.duty_u16(duty)
        time.sleep_ms(ms)
        self.pwm.duty_u16(0)

    def beep(self, times=3, freq=880, ms=100, gap=80):
        """A few short beeps."""
        for _ in range(times):
            self.tone(freq, ms)
            time.sleep_ms(gap)

    def sweep(self, start=200, stop=4000, step=20, ms_per_step=8):
        """Slide the pitch up or down - the classic sci-fi sound."""
        step = int(step)
        if stop > start:
            freqs = range(start, stop + 1, step)
        else:
            freqs = range(start, stop - 1, -step)
        for freq in freqs:
            self.pwm.freq(freq)
            self.pwm.duty_u16(DUTY)
            time.sleep_ms(ms_per_step)
        self.pwm.duty_u16(0)

    def siren(self, cycles=3, low=400, high=1800, step=25, ms_per_step=10):
        """Up-and-down sweeps, like a police siren."""
        for _ in range(cycles):
            self.sweep(low, high, step, ms_per_step)
            self.sweep(high, low, step, ms_per_step)

    def melody(self, notes, ms=250, gap=40):
        """Play a list of note names (or frequencies); None is a rest."""
        for note in notes:
            if note is None:
                time.sleep_ms(ms + gap)
                continue
            self.tone(NOTE_FREQS.get(note, note), ms)
            time.sleep_ms(gap)

    def demo(self):
        """A bit of everything, with progress printed to the REPL."""
        print("beep ...")
        self.beep()
        print("sweep ...")
        self.sweep()
        print("siren ...")
        self.siren()
        print("melody ...")
        self.melody(["C4", "E4", "G4", "C5", "E5", "G5", "C6"])
        print("demo done")
