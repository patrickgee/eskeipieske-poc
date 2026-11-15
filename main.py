"""Boot script for the egg - MicroPython runs this file automatically
after every reset (boot order: firmware -> boot.py -> main.py -> REPL).

sound_lab.py is only a library: importing it makes no sound. This file
is what calls the Speaker at start-up, which is why the egg gets noisy
as soon as it powers on.

Change BOOT_SOUND to pick the start-up sound, or delete this file from
the board to boot silently:
  mpremote connect /dev/ttyACM0 fs rm :main.py
"""

import sound_lab

BOOT_SOUND = "jingle"  # "jingle", "beep", "siren" or None for silence

speaker = sound_lab.Speaker()

if BOOT_SOUND == "jingle":
    speaker.melody(["C5", "E5", "G5", "C6"])
elif BOOT_SOUND == "beep":
    speaker.beep()
elif BOOT_SOUND == "siren":
    speaker.siren()

print("boot sound done - REPL is free, e.g.: sound_lab.Speaker().demo()")
