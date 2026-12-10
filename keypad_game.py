"""Keypad code game for the egg - ported from the keypad/ project.

A 4x4 matrix keypad drives a code-breaking game: guess the secret
3-digit code; feedback tells how many digits are correct and how many
sit in the right place. Two difficulty modes (6 or 8 digit pool),
hints and a hidden admin mode are kept from the original.

Changes from keypad/main.py:
- Sound: every event sounds through sound_lab + melodies (key ticks,
  error buzz, hint chime, game-over melody, victory fanfare).
- Win: guessing the code plays victory_fanfare and then runs the
  servo's most_dramatic_sweep() - the Scotch-yoke door struggles open
  from -10 to 190 degrees with its own synced soundtrack.
- The sound lab's own display output is switched off
  (sound_lab.visualization("none")) so the game owns the OLED.

Wiring (4x4 matrix keypad):
  rows GPIO 3, 4, 5, 6   (input, pull-up)
  cols GPIO 7, 8, 9, 10  (open-drain)
Rows 5/6 SHARE the OLED's I2C bus (SDA GPIO5, SCL GPIO6), exactly as in
the original keypad project. Because of this the columns MUST be
open-drain: value(1) releases the line instead of driving it high, so a
held key can never back-drive SDA/SCL against the I2C peripheral. The
repo's oled.py is the hardened driver from keypad/oled.py: show()
recovers the bus and retries when a held key corrupts a transaction.

Full pin map: servo PWM GPIO 0, buzzer GPIO 1, keypad rows 3-6,
keypad cols 7-10, OLED I2C SDA 5 / SCL 6 (shared with rows 5/6).

Run it from the REPL:  import keypad_game; keypad_game.run()
or push it to the board as main.py to start at boot.

NOTE: All strings displayed on the OLED must be pure ASCII.
MicroPython's built-in 8x8 font only has glyphs for chars 32-126, so
Norwegian letters (ae, oe, aa) render as garbage. Use o/a/a on screen.
"""

import random
import time
from machine import Pin

import melodies
import servo
import sound_lab
from oled import OLED

# --- Keypad wiring -----------------------------------------------------------
# 4x4 matrix keypad. Rows are inputs with pull-ups, columns are open-drain
# (a column only ever pulls low or releases - it never drives high). The
# open-drain columns are what make sharing GPIO5/6 with the I2C bus safe.
KEYPAD_ROWS = (3, 4, 5, 6)
KEYPAD_COLS = (7, 8, 9, 10)

ROWS = [Pin(p, Pin.IN, Pin.PULL_UP) for p in KEYPAD_ROWS]
COLS = [Pin(p, Pin.OPEN_DRAIN) for p in KEYPAD_COLS]

KEYS = [
    ['D', 'C', 'B', 'A'],
    ['#', '9', '6', '3'],
    ['0', '8', '5', '2'],
    ['*', '7', '4', '1'],
]

# --- Display and sound -------------------------------------------------------
# The OLED import must happen INSIDE the try block. If it is at the top of
# the file and oled.py/ssd1306.py is missing from the board, the ImportError
# kills the script before anything runs: screen black, keypad dead, no error
# visible unless a REPL is attached.
try:
    oled = OLED()
    has_oled = True
except Exception as e:
    print("OLED init failed:", e)
    has_oled = False

spk = sound_lab.Speaker()
# The game owns the display: stop the sound lab's waterfall/waveform timer
# so it can never draw over the game's screens. Tones still play normally.
sound_lab.visualization("none")

# --- Global state ------------------------------------------------------------
mode = 1
digits = []
secret_code = ""
attempts = 0
max_attempts = 4
hints = []
used_hints = []
admin_stage = 0
code_buffer = ""
last_blink = time.ticks_ms()
cursor_on = True


def shuffle(lst):
    # MicroPython's random module has no shuffle(); implement Fisher-Yates
    # using random.randint(), which it does support.
    for i in range(len(lst) - 1, 0, -1):
        j = random.randint(0, i)
        lst[i], lst[j] = lst[j], lst[i]


def generate_game():
    global digits, secret_code, attempts, max_attempts, hints, used_hints
    num_digits = 6 if mode == 1 else 8
    max_attempts = 4 if mode == 1 else 5

    # Generate unique digits
    all_nums = list("0123456789")
    shuffle(all_nums)
    digits = all_nums[:num_digits]

    # Code is ABC
    secret_code = "".join(digits[:3])
    attempts = 0
    used_hints = []

    if mode == 1:
        # A=0, B=1, C=2, D=3, E=4, F=5
        # Hints: DBE, CFA, EDF
        hints = [
            "Prov " + digits[3] + digits[1] + digits[4],
            "Prov " + digits[2] + digits[5] + digits[0],
            "Prov " + digits[4] + digits[3] + digits[5],
        ]
    else:
        # Mode 2: A..H, hints DBE, FGH, CFG, BDA
        hints = [
            "Prov " + digits[3] + digits[1] + digits[4],
            "Prov " + digits[5] + digits[6] + digits[7],
            "Prov " + digits[2] + digits[5] + digits[6],
            "Prov " + digits[1] + digits[3] + digits[0],
        ]


def draw_scaled_text(text, x_offset, y_offset, scale=2):
    import framebuf
    fb = framebuf.FrameBuffer(bytearray(8), 8, 8, framebuf.MONO_VLSB)
    for i, char in enumerate(text):
        fb.fill(0)
        fb.text(char, 0, 0, 1)
        for y in range(8):
            for x in range(8):
                if fb.pixel(x, y):
                    oled.fill_rect(
                        x_offset + (i * 8 * scale) + x * scale,
                        y_offset + y * scale,
                        scale,
                        scale,
                        1,
                    )


def scan_keypad():
    for i, col in enumerate(COLS):
        col.value(0)
        for j, row in enumerate(ROWS):
            if row.value() == 0:
                while row.value() == 0:
                    time.sleep_ms(10)
                col.value(1)
                # Short key click through the buzzer (lower duty so a
                # rapid key repeat does not dominate the sound)
                spk.tone(1200, 0.03, duty=50)
                return KEYS[j][i]
        col.value(1)
    return None


def check_logic(inp, target):
    r_pos, f_pos = 0, 0
    s_list, i_list = list(target), list(inp)
    for i in range(3):
        if i_list[i] == s_list[i]:
            r_pos += 1
            s_list[i] = i_list[i] = None
    for i in range(3):
        if i_list[i] and i_list[i] in s_list:
            f_pos += 1
            s_list[s_list.index(i_list[i])] = None
    return r_pos, f_pos


def show_feedback(lines, duration_ms, large_num=None, bar=True):
    if not has_oled:
        return
    start = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < duration_ms:
        oled.fill(0)
        y_start = 0
        if large_num:
            draw_scaled_text(large_num, 28, 0, scale=2)
            y_start = 18
        for i, line in enumerate(lines):
            x = max(0, (72 - (len(line) * 8)) // 2)
            oled.text(line, x, y_start + (i * 10), 1)
        if bar:
            bar_w = int(72 * (1 - time.ticks_diff(time.ticks_ms(), start) / duration_ms))
            oled.hline(0, 39, bar_w, 1)
        oled.show()
        time.sleep_ms(50)


def flash_screen(seconds):
    if not has_oled:
        return
    start = time.ticks_add(time.ticks_ms(), seconds * 600)
    end = time.ticks_add(time.ticks_ms(), seconds * 1000)
    # Each white flash is shorter than the last, while the black gap between
    # flashes gets longer. Starts at 200ms white / 200ms black; white shrinks
    # per blink (min 30ms), black grows per blink (max 900ms).
    white_ms = 200
    black_ms = 200
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        oled.fill(1)
        oled.show()
        time.sleep_ms(white_ms)
        oled.fill(0)
        oled.show()
        remaining = time.ticks_diff(end, time.ticks_ms())
        time.sleep_ms(min(black_ms, max(0, remaining)))
        if time.ticks_diff(start, time.ticks_ms()) > 0:
            white_ms = max(30, int(white_ms * 0.9))
            black_ms = min(900, int(black_ms * 1.33))
    time.sleep_ms(2500)


def win_screen():
    if not has_oled:
        return
    # Shorter than the original (which blinked for ~16 s): the servo sweep
    # with its own soundtrack follows immediately, so a few blinks are enough.
    for _ in range(4):
        oled.fill(0)
        draw_scaled_text("RETT", 12, 4, 2)
        draw_scaled_text("KODE!", 16, 22, 2)
        oled.show()
        time.sleep_ms(400)
        oled.fill(0)
        oled.show()
        time.sleep_ms(400)


def show_hint():
    global used_hints
    spk.melody(melodies.notification_chime)
    if not has_oled:
        return
    available = [h for h in hints if h not in used_hints]
    if not available:
        used_hints = []  # Reset if all used
        available = hints
    h = random.choice(available)
    used_hints.append(h)

    start = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < 5000:
        oled.fill(0)
        oled.text("HINT:", 16, 5, 1)
        oled.text(h, 4, 22, 1)
        oled.show()
        time.sleep_ms(100)


def win_sequence():
    """Correct code: fanfare, then the servo door opens dramatically.

    most_dramatic_sweep() creates its own servo on GPIO 0 and deinit/reinit
    the PWM around every sound phrase, so the buzzer's frequency changes
    never corrupt the 50 Hz servo pulse. Until this point the servo is not
    initialized at all, so game sounds play without any PWM conflicts.
    """
    win_screen()
    spk.melody(melodies.victory_fanfare)
    servo.most_dramatic_sweep(player=spk)


def check_game():
    global attempts
    global code_buffer
    global secret_code
    attempts += 1
    r_pos, f_pos = check_logic(code_buffer, secret_code)

    if r_pos == 3:
        win_sequence()
        generate_game()
    else:
        # Wrong code: low double-buzz, then the written feedback
        spk.melody(melodies.error_buzz)
        if r_pos == 0 and f_pos == 0:
            show_feedback(["3 TALL", "FEIL"], 7000)
        else:
            label = "RETT" if r_pos == 1 else "RETTE"
            show_feedback(["{} {}".format(r_pos, label), "tall pa", "RETT sted"], 7000)
            label = "RETT" if f_pos == 1 else "RETTE"
            show_feedback(["{} {}".format(f_pos, label), "tall pa", "FEIL sted"], 7000)

        remaining = max_attempts - attempts
        if remaining > 0:
            show_feedback(["FORS0K", "IGJEN"], 7000, large_num=str(remaining), bar=False)
        else:
            # Out of attempts: game-over melody, strobing screen, hint prompt
            spk.melody(melodies.game_over)
            show_feedback(["INGEN", "FLERE", "FORS0K"], 7000, bar=False)
            flash_screen(15)
            if has_oled:
                oled.fill(0)
                oled.text("Trykk", 16, 5, 1)
                oled.text("C", 32, 16, 1)
                oled.text("for hint", 8, 27, 1)
                oled.show()
            time.sleep(3)
            generate_game()
    code_buffer = ""


def run():
    """Main game loop. Runs until the board is reset or Ctrl-C is pressed."""
    global mode, admin_stage, code_buffer
    global last_blink, cursor_on

    for col in COLS:
        col.value(1)

    while True:
        if mode == 3:
            if has_oled:
                oled.fill(0)
                oled.text("ADMIN", 0, 0, 1)
                oled.text("1: Mode1", 0, 12, 1)
                oled.text("2: Mode2", 0, 22, 1)
                oled.text("9: Open", 0, 32, 1)
                oled.show()
            key = scan_keypad()
            if key == '1':
                mode = 1
                generate_game()
            elif key == '2':
                mode = 2
                generate_game()
            elif key == '9':
                # "Open": run the dramatic servo door sequence on demand
                servo.most_dramatic_sweep(player=spk)
            time.sleep_ms(100)
            continue

        key = scan_keypad()
        if key:
            if key == 'C':
                show_hint()
            elif key == '*':
                code_buffer = ""
            elif key in "0123456789#" and len(code_buffer) < 3:
                code_buffer += key

        if len(code_buffer) == 3:
            # Admin check: 1-9-8 first, then 9-2-#
            if admin_stage == 0 and code_buffer == "198":
                admin_stage = 1
                check_game()
            elif admin_stage == 1 and code_buffer == "92#":
                mode = 3
                admin_stage = 0
                code_buffer = ""
                continue
            else:
                admin_stage = 0  # Reset if sequence broken

                # Normal game check
                check_game()

        # Normal entry screen
        if time.ticks_diff(time.ticks_ms(), last_blink) > 400:
            cursor_on = not cursor_on
            last_blink = time.ticks_ms()

        if has_oled:
            oled.fill(0)
            for i, char in enumerate(code_buffer):
                # Scale digit 3x
                draw_scaled_text(char, i * 24, 8, scale=3)
            if len(code_buffer) < 3 and cursor_on:
                oled.fill_rect(len(code_buffer) * 24 + 2, 8, 20, 24, 1)
            oled.show()
        time.sleep_ms(30)


# Module-level init: release all columns and deal the first code, so the
# game is ready right after import (run() only starts the loop).
for col in COLS:
    col.value(1)
generate_game()

if __name__ == "__main__":
    run()
