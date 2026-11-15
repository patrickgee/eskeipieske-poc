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
        """Play a list of note names (or integers as Hz), e.g. ["C5", "E5"].

        Note names in any octave are supported. Unparseable names are
        announced and skipped instead of silently becoming silence.
        """
        for note in notes:
            if isinstance(note, int):
                freq = note
            else:
                try:
                    freq = note_freq(note)
                except (ValueError, IndexError):
                    print(f"melody: skipping unknown note {note!r}")
                    continue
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
