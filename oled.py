import ssd1306
from machine import Pin, I2C

class OLED(ssd1306.SSD1306_I2C):
    """
    Driver for the 01Space ESP32-C3 0.42" 72x40 SSD1306 OLED display.
    Applies the required 28-pixel horizontal column offset.
    """
    WIDTH = 72
    HEIGHT = 40
    COL_OFFSET = 28

    def __init__(self, i2c=None, addr=0x3C, sda_pin=5, scl_pin=6):
        if i2c is None:
            i2c = I2C(0, scl=Pin(scl_pin), sda=Pin(sda_pin), freq=400000)
        super().__init__(self.WIDTH, self.HEIGHT, i2c, addr)
        # Internal current reference command for 0.42" panel
        self.write_cmd(0xAD)
        self.write_cmd(0x30)

    def show(self):
        self.write_cmd(0x21)  # SET_COL_ADDR
        self.write_cmd(self.COL_OFFSET)
        self.write_cmd(self.COL_OFFSET + self.WIDTH - 1)
        self.write_cmd(0x22)  # SET_PAGE_ADDR
        self.write_cmd(0)
        self.write_cmd((self.HEIGHT // 8) - 1)
        self.write_data(self.buffer)
