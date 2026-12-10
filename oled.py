import time
import ssd1306
from machine import Pin, I2C

class OLED(ssd1306.SSD1306_I2C):
    """
    Driver for the 01Space ESP32-C3 0.42" 72x40 SSD1306 OLED display.
    Applies the required 28-pixel horizontal column offset.

    show() is hardened against transient I2C failures (OSError ENODEV):
    a keypad key held across the shared SDA/SCL lines (GPIO5/GPIO6) can
    corrupt a transaction and hang the bus. On failure we run the classic
    I2C bus-clear sequence, re-init the display and retry once. If that
    also fails, the frame is skipped instead of crashing the caller — the
    next show() call tries again.
    """
    WIDTH = 72
    HEIGHT = 40
    COL_OFFSET = 28

    def __init__(self, i2c=None, addr=0x3C, sda_pin=5, scl_pin=6):
        self.addr = addr
        self.sda_pin = sda_pin
        self.scl_pin = scl_pin
        if i2c is None:
            i2c = I2C(0, scl=Pin(scl_pin), sda=Pin(sda_pin), freq=400000)
        self.i2c = i2c
        super().__init__(self.WIDTH, self.HEIGHT, i2c, addr)
        # Internal current reference command for 0.42" panel
        self.write_cmd(0xAD)
        self.write_cmd(0x30)

    def _recover_bus(self):
        # I2C bus-clear: if the slave is stuck holding SDA low after a
        # corrupted transaction, toggle SCL up to 9 times until SDA is
        # released, then emit a STOP condition to reset the slave's
        # transaction state.
        scl = Pin(self.scl_pin, Pin.OPEN_DRAIN)
        sda = Pin(self.sda_pin, Pin.OPEN_DRAIN)
        sda.value(1)  # release SDA
        for _ in range(9):
            if sda.value() == 1:
                break
            scl.value(0)
            time.sleep_us(5)
            scl.value(1)
            time.sleep_us(5)
        # Manual STOP: SDA low -> SCL high -> SDA high
        sda.value(0)
        time.sleep_us(5)
        scl.value(1)
        time.sleep_us(5)
        sda.value(1)
        time.sleep_us(5)

    def _send_frame(self):
        self.write_cmd(0x21)  # SET_COL_ADDR
        self.write_cmd(self.COL_OFFSET)
        self.write_cmd(self.COL_OFFSET + self.WIDTH - 1)
        self.write_cmd(0x22)  # SET_PAGE_ADDR
        self.write_cmd(0)
        self.write_cmd((self.HEIGHT // 8) - 1)
        self.write_data(self.buffer)

    def show(self):
        try:
            self._send_frame()
        except OSError:
            try:
                self._recover_bus()
                # Pin setup above steals the pads from the I2C peripheral;
                # re-init the bus and the display, then retry the frame.
                self.i2c.init(scl=Pin(self.scl_pin),
                              sda=Pin(self.sda_pin), freq=400000)
                self.init_display()
                self.write_cmd(0xAD)  # re-apply panel current reference
                self.write_cmd(0x30)
                self._send_frame()
            except OSError:
                # Display unreachable this frame. Keep running; a later
                # show() will attempt recovery again.
                pass
