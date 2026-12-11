import time
from machine import Pin
from machine import SoftI2C
from servo import Servos

i2c = SoftI2C(Pin(15), Pin(14))
x = Servos(i2c)

#while True:
x.position(4, 0)
#time.sleep_ms(2000)
#x.position(4, 25)
#time.sleep_ms(2000)
