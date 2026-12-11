import time
from machine import Pin
from machine import SoftI2C
from servo import Servos

i2c = SoftI2C(Pin(15), Pin(14))
x = Servos(i2c)
x.position(0, 0)
time.sleep_ms(1000)
x.position(0, 180)
