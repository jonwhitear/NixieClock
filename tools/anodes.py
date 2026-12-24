#! /usr/bin/env python
#
import RPi.GPIO as GPIO
import time

# GPIO Setup.
GPIO.setmode(GPIO.BCM)

for pin in range (0,27):
  GPIO.setup(pin, GPIO.OUT)
  GPIO.output(pin, 0)

for loop in range (0,100):

      #Set the GPIO pins to the BCD output
      GPIO.output(2, 1)
      GPIO.output(3, 0)
      time.sleep(1)

      GPIO.output(2, 0)
      GPIO.output(3, 1)
      time.sleep(1)

#  time.sleep(1)

GPIO.cleanup()

