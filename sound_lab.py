"""Sound library for the ESP32-C3 egg.

sound_lab.py is only a library: importing it makes no sound. main.py
calls Speaker() at boot for the jingle; run Speaker().demo() from the
REPL to try every effect.

The ESP32-C3 has no DAC, so tones are generated with PWM on SPEAKER_PIN
(driving a passive buzzer, or a speaker through a transistor).
"""

from machine import Pin, PWM
import time

SPEAKER_PIN = 4  # GPIO driving the buzzer/speaker - change to match the wiring

# Note name -> frequency in Hz (covers the octaves used by the effects)
NOTES = {
    "C4": 262, "D4": 294, "E4": 330, "F4": 349,
    "G4": 392, "A4": 440, "B4": 494,
    "C5": 523, "D5": 587, "E5": 659, "F5": 698,
    "G5": 784, "A5": 880, "B5": 988,
    "C6": 1047, "D6": 1175, "E6": 1319, "G6": 1568, "C7": 2093,
}


class Speaker:
    """Play tones on a passive buzzer via PWM."""

    def __init__(self, pin=SPEAKER_PIN):
        self.pwm = PWM(Pin(pin))
        self.pwm.duty_u16(0)  # silence: 0 % duty cycle

    def tone(self, freq, seconds=0.2, duty=30):
        """Play one continuous tone (freq in Hz) for `seconds`."""
        if freq <= 0:
            self.pwm.duty_u16(0)
            return
        self.pwm.freq(int(freq))
        self.pwm.duty_u16(duty * 655)  # duty in %, scaled to 16 bit
        time.sleep(seconds)
        self.pwm.duty_u16(0)

    def beep(self, seconds=0.2):
        """A single short beep."""
        self.tone(880, seconds)

    def melody(self, notes, note_seconds=0.15, gap=0.02):
        """Play a list of note names (or integers as Hz), e.g. ["C5", "E5"]."""
        for note in notes:
            freq = note if isinstance(note, int) else NOTES.get(note, 0)
            self.tone(freq, note_seconds)
            time.sleep(gap)

    def siren(self, cycles=3, bottom=400, top=1200, step_seconds=0.02):
        """Sweep up and down like a police siren."""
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
