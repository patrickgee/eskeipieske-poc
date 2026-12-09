"""Sound library for the ESP32-C3 egg.

sound_lab.py is only a library: importing it makes no sound. main.py
calls Speaker() at boot for the jingle; run Speaker().demo() from the
REPL to try every effect.

The ESP32-C3 has no DAC, so tones are generated with PWM on SPEAKER_PIN
(driving a passive buzzer, or a speaker through a transistor).

While a tone plays, the on-board 0.42" 72x40 SSD1306 OLED (SDA GPIO5,
SCL GPIO6 - see NOTES.md) shows either the tone's waveform or a
waterfall: a history of the last tones as bars on a time axis that
scrolls right to left, bar height = pitch, silence/gaps left blank.
Pick with visualization("waveform" | "waterfall" | "none"); the volume
is the global PWM duty cycle, set with duty(percent).
Speaker.playlist() plays several melodies one after another and/or
loops one melody a number of times.

The display also keeps updating while nothing plays, so the waterfall
history slides out and the screen is blank a few seconds after the
last tone. A small timer does this only while something is on screen
to move and stops itself once the screen is blank; in "none" mode it
never runs at all. The display is optional: if the driver or panel is
missing the sound still plays and only a hint is printed.
"""

import math
import time
from machine import I2C, SoftI2C, Pin, PWM, Timer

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
IDLE_FRAME_MS = 100  # idle refresh period: the screen keeps updating after
                     # the last tone until it is blank, then the timer stops

# --- waterfall visualization -------------------------------------------------
WATERFALL_PPS = 24        # scroll speed: pixels per second (72 px = 3 s)
WATERFALL_F_MIN = 50.0    # pitch scale bottom (Hz): 1 px bar
WATERFALL_F_MAX = 4000.0  # pitch scale top (Hz): full-height bar

# --- global settings, changed with duty() and visualization() ----------------
_duty = 80                # PWM duty cycle in percent (volume)
_visualization = "waterfall"  # "waveform", "waterfall" or "none"
_speaker = None           # the most recent Speaker (owns display and timer)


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


def visualization(mode=None):
    """Set what the OLED shows while a tone plays; returns the setting.

    "waveform"  the playing tone's wave (default)
    "waterfall" history of the last tones: bars on a time axis that
                scrolls right to left, height = pitch, silence/gaps blank
    "none"      nothing - the display is blanked once and then not
                touched again (no timer, no load at all)

    The display also keeps updating after the last tone, so the
    waterfall slides out and the screen goes blank. Called without an
    argument it only returns the current value.
    """
    global _visualization
    if mode is not None:
        mode = str(mode).lower()
        if mode not in ("waveform", "waterfall", "none"):
            raise ValueError('visualization must be "waveform", "waterfall" or "none"')
        _visualization = mode
        if _speaker is not None:
            _speaker._on_mode_change()
    return _visualization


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
    """Play tones on a passive buzzer via PWM, with an OLED visualization."""

    def __init__(self, pin=SPEAKER_PIN):
        self.pwm = PWM(Pin(pin))
        self.pwm.duty_u16(0)  # silence: 0 % duty cycle
        self._history = []    # finished tones and gaps for the waterfall
        self._busy = 0        # > 0 while a tone/gap/melody is in progress
        self._idle_t0 = 0     # ticks of the last recorded tone/gap
        self._timer = None    # idle refresh timer, started only when needed
        self.display = self._init_display()
        global _speaker
        _speaker = self
        self._ensure_idle_timer()

    @staticmethod
    def _init_display():
        """Return a display object for the 0.42" panel, or None if there is none.

        Prefers the repo's oled.py driver (it applies the 28-pixel column
        offset this panel needs); falls back to plain ssd1306, and gives
        up with a hint if no driver is available. A missing or miswired
        display must never stop the sound.
        """
        try:
            i2c = I2C(
                DISPLAY_I2C_ID,
                sda=Pin(DISPLAY_SDA),
                scl=Pin(DISPLAY_SCL),
                freq=400000,
            )
            found = i2c.scan()
        except OSError as exc:
            print(f"[sound_lab] OLED init failed ({exc}) - continuing without display")
            return None
        if DISPLAY_ADDR not in found:
            print(
                f"[sound_lab] no OLED at 0x{DISPLAY_ADDR:02x} on SDA "
                f"{DISPLAY_SDA}/SCL {DISPLAY_SCL} (scan found {found}) "
                "- check DISPLAY_SDA/DISPLAY_SCL"
            )
            return None
        try:
            try:
                import oled  # repo driver: applies the panel's column offset
                return oled.OLED(i2c, addr=DISPLAY_ADDR)
            except ImportError:
                pass
            try:
                import ssd1306
            except ImportError:
                print("[sound_lab] no display driver on the board - no waveform/waterfall")
                print(
                    "           install the ssd1306 module once, e.g.: mpremote "
                    "connect /dev/ttyACM0 mip install github:micropython/"
                    "micropython-lib/micropython/drivers/display/ssd1306/ssd1306.py"
                    " (needs WiFi on the board), or copy ssd1306.py over with mpremote cp"
                )
                return None
            print(
                "[sound_lab] oled.py not on the board - using plain ssd1306; "
                "the 0.42 inch panel needs oled.py's column offset, so the "
                "image may be shifted"
            )
            return ssd1306.SSD1306_I2C(
                DISPLAY_WIDTH, DISPLAY_HEIGHT, i2c, addr=DISPLAY_ADDR
            )
        except OSError as exc:
            print(f"[sound_lab] OLED init failed ({exc}) - continuing without display")
            return None

    # --- idle display refresh -------------------------------------------------

    def _stop_idle_timer(self):
        """Stop the idle refresh timer (safe to call more than once)."""
        if self._timer is not None:
            try:
                self._timer.deinit()
            except ValueError:
                pass  # already stopped
            self._timer = None

    def _ensure_idle_timer(self):
        """Start the idle refresh timer if the current mode needs one.

        The timer only exists while the display has something to do:
        "none" never starts it (no load at all), and the timer stops
        itself once the screen is blank (see _idle_tick).
        """
        if self.display is None or _visualization == "none":
            return
        if self._timer is None:
            try:
                self._timer = Timer(-1)
            except ValueError:
                self._timer = Timer(0)   # Fallback for older firmware (Wokwi)
            self._timer.init(
                period=IDLE_FRAME_MS, mode=Timer.PERIODIC, callback=self._idle_tick
            )

    def _on_mode_change(self):
        """Apply a visualization() change to the display immediately."""
        if self.display is None:
            return
        if _visualization == "none":
            # one blank frame, then the display is not touched again
            del self._history[:]
            self.display.fill(0)
            self.display.show()
            self._stop_idle_timer()
        else:
            self._idle_t0 = time.ticks_ms()  # idle scroll starts from now
            self._ensure_idle_timer()

    def _idle_tick(self, _timer):
        """Timer callback: keep the OLED updating while nothing plays.

        Waterfall: slides the history further left every IDLE_FRAME_MS
        until everything has left the screen, then blanks it once and
        stops the timer. Waveform: blanks the frozen last frame once
        and stops the timer. While a tone, gap or melody is in progress
        (_busy) it returns immediately, so it never draws over a live
        frame or blanks the screen between two notes.
        """
        if self._busy or self.display is None:
            return
        if _visualization == "waterfall":
            shift = time.ticks_diff(time.ticks_ms(), self._idle_t0) / 1000
            if not self._history or shift * WATERFALL_PPS >= DISPLAY_WIDTH:
                # everything has slid off the left edge: blank, then rest
                self.display.fill(0)
                self.display.show()
                self._stop_idle_timer()
                return
            total = 0.0
            for _, d in self._history:
                total += d
            self._draw_waterfall(self._history, total, shift, None)
        else:
            # waveform: the frozen last frame is stale - blank it once
            self.display.fill(0)
            self.display.show()
            self._stop_idle_timer()

    def _record(self, freq, seconds):
        """Add a finished tone (freq 0 = silence) to the waterfall history."""
        self._idle_t0 = time.ticks_ms()  # idle scrolling measures from here
        if self.display is None:
            return
        self._history.append((freq, seconds))
        # Keep a little more than one screen of history; anything older
        # is off-screen anyway and is skipped while drawing.
        max_seconds = 1.5 * DISPLAY_WIDTH / WATERFALL_PPS
        total = 0.0
        for i in range(len(self._history) - 1, -1, -1):
            total += self._history[i][1]
            if total > max_seconds:
                cut = min(i + 1, len(self._history) - 1)  # never drop the newest
                del self._history[:cut]
                break
        self._ensure_idle_timer()

    def _gap(self, seconds):
        """Stay silent for `seconds`, recorded as a gap in the history."""
        self._busy += 1
        try:
            self.pwm.duty_u16(0)
            time.sleep(seconds)
            self._record(0, seconds)
        finally:
            self._busy -= 1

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

    def _draw_waterfall(self, entries, total, shift, label):
        """Draw one waterfall frame: bars for (freq, duration) entries.

        The newest entry ends `shift` seconds left of the right edge:
        during playback shift is 0, so the current tone grows at the
        edge; while idle, shift grows and everything slides left. Bar
        height is the pitch (log scale), gaps have height 0 and are
        left blank. label=None leaves the bottom line empty, so the
        screen can become completely blank while idle.
        """
        disp = self.display
        pps = WATERFALL_PPS
        baseline = DISPLAY_HEIGHT - 11  # bottom pixel of the bar area
        max_h = baseline + 1            # a bar can reach the top of the area
        log_span = math.log(WATERFALL_F_MAX / WATERFALL_F_MIN)
        disp.fill(0)
        t_start = 0.0
        for f, d in entries:
            t_end = t_start + d
            x_right = DISPLAY_WIDTH - 1 - (total - t_end + shift) * pps
            x_left = DISPLAY_WIDTH - 1 - (total - t_start + shift) * pps
            if f > 0:
                frac = math.log(f / WATERFALL_F_MIN) / log_span
                if frac < 0.0:
                    frac = 0.0
                elif frac > 1.0:
                    frac = 1.0
                h = 1 + int(frac * (max_h - 1))
                x0 = int(x_left)
                x1 = int(x_right)
                if x0 < 0:
                    x0 = 0
                if x1 > DISPLAY_WIDTH - 1:
                    x1 = DISPLAY_WIDTH - 1
                if x1 >= x0:
                    disp.fill_rect(x0, baseline - h + 1, x1 - x0 + 1, h, 1)
            t_start = t_end
        if label is not None:
            disp.text(label, 0, DISPLAY_HEIGHT - 10, 1)
        disp.show()

    def _show_waterfall(self, freq, seconds):
        """Animate the tone as a bar on a scrolling time axis.

        The x axis is time and scrolls right to left: finished tones
        and gaps slide left while the current tone grows as a bar at
        the right edge. Bar height is the pitch (log scale), since all
        tones are equally loud by default; gaps have height 0 and are
        left blank. Without a display this is just a sleep, so the tone
        duration is always accurate.
        """
        disp = self.display
        if disp is None or seconds < 1 / WAVEFORM_FPS:
            time.sleep(seconds)
            return
        frames = max(1, int(seconds * WAVEFORM_FPS))
        frame_s = seconds / frames
        label = f"{freq}Hz"
        for frame in range(frames):
            t0 = time.ticks_ms()
            elapsed = (frame + 1) * frame_s
            entries = self._history + [(freq, elapsed)]
            total = 0.0
            for _, d in entries:
                total += d
            self._draw_waterfall(entries, total, 0.0, label)
            rest = int(frame_s * 1000) - time.ticks_diff(time.ticks_ms(), t0)
            if rest > 0:
                time.sleep_ms(rest)

    def tone(self, freq, seconds=0.2, duty=None):
        """Play one continuous tone (freq in Hz) for `seconds`.

        The OLED shows whatever visualization() is set to while the
        tone plays. duty=... overrides the global duty cycle (duty())
        for this one tone; silence (freq 0) still lasts the full
        duration and shows as a gap in the waterfall.
        """
        self._busy += 1
        try:
            if freq <= 0:
                self.pwm.duty_u16(0)
                time.sleep(seconds)  # silence still lasts the full duration
                self._record(0, seconds)
                return
            percent = _duty if duty is None else duty
            self.pwm.freq(int(freq))
            self.pwm.duty_u16(percent * 655)  # duty in %, scaled to 16 bit
            try:
                if _visualization == "waveform":
                    self._show_waveform(int(freq), seconds)
                elif _visualization == "waterfall":
                    self._show_waterfall(int(freq), seconds)
                else:
                    time.sleep(seconds)
            finally:
                # always silence the buzzer, even if the play was
                # interrupted (e.g. Ctrl-C during a long playlist) -
                # an exception must never leave the PWM running
                self.pwm.duty_u16(0)
            self._record(int(freq), seconds)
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

        A short `gap` pause is inserted after every sounded note; gaps
        show up as blank columns in the waterfall. Unparseable names
        are announced and skipped instead of silently becoming silence.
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
                    self._gap(seconds)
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
                self._gap(gap)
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
                            self._gap(between_gap)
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
        """Sweep up and down like a police siren.

        The steps are shorter than one display frame, so nothing is
        animated while the sweep runs - the sweep does show up in the
        waterfall history afterwards and scrolls out once it ends.
        """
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
            print("jingle (waveform) ...")
            self.melody(["C5", "E5", "G5", "C6"])
            print("jingle (waterfall) ...")
            visualization("waterfall")
            self.melody(["C5", "E5", "G5", "C6"])
            visualization("waveform")
            print("siren ...")
            self.siren()
            print("demo done")
        finally:
            self._busy -= 1
