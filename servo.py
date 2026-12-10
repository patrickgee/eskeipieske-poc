"""Servo choreography library for the ESP32-C3 0.42" OLED board.

Drives an SG90 microservo on GPIO 0 (Scotch yoke mechanism) alongside
sound_lab.Speaker() on GPIO 1. Because the ESP32-C3 shares LEDC PWM
timers across channels, servo PWM is briefly deinitialized during each
speaker phrase so audio frequency changes never corrupt the 50 Hz servo
pulse width.

REPL quick test:
  import servo
  servo.demo()
"""

import gc
import time
from machine import Pin, PWM

SERVO_PIN = 0

ANGLE_MIN = -10
ANGLE_MAX = 190
SERVO_MIN = 1250   # ~0.38 ms at 50 Hz (16-bit scale)
SERVO_MAX = 8450   # ~2.58 ms at 50 Hz (16-bit scale)

last_duty = 4850   # ~1.48 ms neutral midpoint


def make_servo(pin=SERVO_PIN):
    """Return a 50 Hz PWM instance on GPIO 0 without jerking on init."""
    return PWM(Pin(pin), freq=50, duty_u16=0)


def release(servo):
    """Stop PWM pulses so the SG90 doesn't hum or fight Scotch yoke slot friction."""
    servo.duty_u16(0)


def set_angle(servo, angle, settle_ms=40):
    """Move servo to `angle` (clamped to ANGLE_MIN..ANGLE_MAX) and remember duty."""
    global last_duty
    angle = max(ANGLE_MIN, min(ANGLE_MAX, angle))
    span = ANGLE_MAX - ANGLE_MIN
    last_duty = int(SERVO_MIN + ((angle - ANGLE_MIN) / span) * (SERVO_MAX - SERVO_MIN))
    servo.duty_u16(last_duty)
    if settle_ms > 0:
        time.sleep_ms(settle_ms)


def sweep(servo, start, end, step=2, delay_ms=25, release_after=True):
    """Quiet smooth sweep between two angles (handy for homing or closing)."""
    if start == end:
        set_angle(servo, end, delay_ms)
    else:
        step = abs(step) if end > start else -abs(step)
        for a in range(start, end, step):
            set_angle(servo, a, delay_ms)
        set_angle(servo, end, delay_ms * 2)
    if release_after:
        time.sleep_ms(150)
        release(servo)


def most_dramatic_sweep(servo=None, player=None, release_after=True):
    """ Struggling, slipping mechanical door sequence synced with sound_lab."""
    own_servo = servo is None
    if own_servo:
        servo = make_servo()
    if player is None:
        import sound_lab
        player = sound_lab.Speaker()

    clunk = [(145, 0.025), (85, 0.035), (45, 0.09)]
    heavy_clunk = [(165, 0.03), (95, 0.04), (52, 0.08), (38, 0.12)]

    def play(seq, gap=0.005):
        servo.deinit()
        gc.collect()
        player.melody(seq, gap=gap)
        servo.init(freq=50, duty_u16=last_duty)

    def move(start, end, step, mode):
        stop = end + (1 if step > 0 else -1)
        for i, a in enumerate(range(start, stop, step)):
            set_angle(servo, a)
            if mode == "groan":
                f = 55 + (i % 6) * 8 + max(0, a) // 3
                play([(f, 0.05), (42, 0.02)], 0.005)
            elif mode == "slip":
                f = max(45, 190 - i * 14)
                play([(f, 0.025)], 0.002)
            elif mode == "tension":
                hi = 110 + max(0, a) * 3
                lo = 55 + (i % 4) * 10
                play([(lo, 0.035), (hi, 0.025)], 0.004)
            else:  # "strain"
                hi = 750 + (a - 140) * 18
                play([(50, 0.04), (hi, 0.03), ("gap", 0.025)], 0.004)

    try:
        set_angle(servo, -10)
        play(heavy_clunk + [("gap", 0.45)], 0.005)

        move(-10, 6, 2, "groan")
        play(clunk + [("gap", 0.15)], 0.004)
        move(6, -10, -4, "slip")
        play(heavy_clunk + [("gap", 0.55)], 0.005)

        move(-10, 58, 2, "groan")
        play(clunk + [("gap", 0.10)], 0.004)
        move(58, 38, -4, "slip")
        play(heavy_clunk + [("gap", 0.45)], 0.005)

        play([(55, 0.09), (75, 0.09), (105, 0.12)], 0.005)
        move(38, 126, 2, "tension")
        play(clunk + [("gap", 0.12)], 0.004)
        move(126, 108, -3, "slip")
        play(heavy_clunk + [("gap", 0.60)], 0.005)

        move(108, 176, 2, "tension")
        move(176, 170, -2, "slip")
        play(clunk + [("gap", 0.30)], 0.004)

        move(170, 184, 2, "strain")
        move(184, 178, -2, "slip")
        play(heavy_clunk + [("gap", 0.35)], 0.004)

        move(178, 190, 1, "strain")
        play(
            [("gap", 0.12)] + heavy_clunk + [("gap", 0.10)] + heavy_clunk + [("gap", 0.35)],
            0.005,
        )
        play(
            [(55, 0.22), (82, 0.22), ("A2", 0.25), ("C3", 0.25), ("B2", 0.20), ("E3", 0.30), (55, 0.65)],
            0.01,
        )
    finally:
        if release_after:
            time.sleep_ms(200)
            if own_servo:
                servo.deinit()
            else:
                release(servo)


def demo():
    """Run the full dramatic sweep using the active sound_lab speaker if present."""
    import sound_lab
    spk = sound_lab._speaker if sound_lab._speaker is not None else sound_lab.Speaker()
    s = make_servo()
    try:
        most_dramatic_sweep(s, spk, release_after=True)
    finally:
        s.deinit()
