"""Sound library for the ESP32-C3 egg.

sound_lab.py is only a library: importing it makes no sound. main.py
calls Speaker() at boot for the jingle; run Speaker().demo() from the
REPL to try every effect.

The ESP32-C3 has no DAC, so tones are generated with PWM on SPEAKER_PIN
(driving a passive buzzer, or a speaker through a transistor).

The OLED is NOT used by this library: the display belongs to the keypad
game (keypad_game.py), which draws its own input and feedback screens.
Sound plays silently alongside whatever is on screen.

Speaker.playlist() plays several melodies one after another and/or
loops one melody a number of times.
"""

import time
from machine import Pin, PWM

SPEAKER_PIN = 1  # GPIO driving the buzzer/speaker - change to match the wiring

# --- global settings, changed with duty() ------------------------------------
_duty = 80  # PWM duty cycle in percent (volume)


def duty(percent=None):
    """Set the global PWM duty cycle in percent (volume); returns it.

    Called without an argument it only returns the current value. Every
    tone() that does not pass its own duty=... plays at this setting.
    Above 50 % a coil speaker without a series resistor can brown out
    the board (see NOTES.md).
    """
    global _duty
    if percent is not None:
        if percent < 0 or percent > 100:
            raise ValueError("duty must be 0..100 percent")
        _duty = int(percent)
        if _duty > 50:
            print(
                f"[sound_lab] duty {_duty}% - a coil speaker without a series "
                "resistor can brown out the board at high duty (see NOTES.md)"
            )
    return _duty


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
        self._busy = 0        # > 0 while a tone/gap/melody is in progress

    def tone(self, freq, seconds=0.2, duty=None):
        """Play one continuous tone (freq in Hz) for `seconds`.

        duty=... overrides the global duty cycle (duty()) for this one
        tone; silence (freq 0) still lasts the full duration.
        """
        self._busy += 1
        try:
            if freq <= 0:
                self.pwm.duty_u16(0)
                time.sleep(seconds)  # silence still lasts the full duration
                return
            percent = _duty if duty is None else duty
            self.pwm.freq(int(freq))
            self.pwm.duty_u16(percent * 655)  # duty in %, scaled to 16 bit
            try:
                time.sleep(seconds)
            finally:
                # always silence the buzzer, even if the play was
                # interrupted (e.g. Ctrl-C during a long playlist) -
                # an exception must never leave the PWM running
                self.pwm.duty_u16(0)
        finally:
            self._busy -= 1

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
        self._busy += 1
        try:
            for item in notes:
                if isinstance(item, (tuple, list)) and len(item) == 2:
                    name, seconds = item
                else:
                    name, seconds = item, note_seconds
                if seconds is None:
                    seconds = note_seconds
                if isinstance(name, str) and name.lower() == "gap":
                    self.tone(0, seconds)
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
                self.tone(0, gap)
        finally:
            self._busy -= 1

    def playlist(self, melodies, times=1, between_gap=0.5):
        """Play melodies one after another, optionally looping.

        `melodies` is either a single melody (a list of notes, as in
        melodies.py) or a list of melodies played in order; an entry of
        such a list may also be a (melody, n) tuple, playing that melody
        n times in a row. The whole program runs `times` times.

        A silence of `between_gap` seconds separates the melodies (also
        between two loops); it is not played after the very last melody.
        Pass between_gap=0 to loop a melody seamlessly.

        Examples:
          spk.playlist(melodies.engine_melody, times=4)
          spk.playlist([melodies.mechanical_watch, melodies.upbeat_melody])
          spk.playlist([(melodies.engine_melody, 4), melodies.sonar_ping])
        """
        if times < 1:
            raise ValueError("times must be at least 1")
        if between_gap < 0:
            between_gap = 0
        program = self._as_program(melodies)
        self._busy += 1
        try:
            for loop in range(times):
                for index, entry in enumerate(program):
                    if (
                        isinstance(entry, tuple)
                        and len(entry) == 2
                        and isinstance(entry[0], list)
                    ):
                        melody, repeat = entry
                    else:
                        melody, repeat = entry, 1
                    for repetition in range(repeat):
                        self.melody(melody)
                        last = (
                            loop == times - 1
                            and index == len(program) - 1
                            and repetition == repeat - 1
                        )
                        if not last and between_gap > 0:
                            self.tone(0, between_gap)
        finally:
            self._busy -= 1

    @staticmethod
    def _as_program(melodies):
        """Normalize a playlist() argument into a list of melodies.

        A single melody (its entries are notes: strings, numbers or
        (note, seconds) tuples) becomes a one-entry program; a list of
        melodies (entries are lists, or (melody, n) tuples) is used as
        the program itself. Melodies are lists while note entries are
        strings/numbers/tuples, so the first entry tells the two apart.
        """
        first = melodies[0] if len(melodies) else None
        if isinstance(first, list):
            return list(melodies)
        if isinstance(first, tuple) and len(first) == 2 and isinstance(first[0], list):
            return list(melodies)
        return [melodies]

    def siren(self, cycles=3, bottom=400, top=1200, step_seconds=0.02):
        """Sweep up and down like a police siren."""
        self._busy += 1
        try:
            for _ in range(cycles):
                for freq in range(bottom, top, 50):
                    self.tone(freq, step_seconds)
                for freq in range(top, bottom, -50):
                    self.tone(freq, step_seconds)
        finally:
            self._busy -= 1

    def demo(self):
        """Play every effect in sequence - handy as a wiring smoke test."""
        self._busy += 1
        try:
            print("beep ...")
            self.beep()
            print("jingle ...")
            self.melody(["C5", "E5", "G5", "C6"])
            print("siren ...")
            self.siren()
            print("demo done")
        finally:
            self._busy -= 1
