#! /usr/bin/env python
#
import RPi.GPIO as GPIO
import time

# GPIO Setup.
GPIO.setmode(GPIO.BCM)

for pin in range (0,27):
  GPIO.setup(pin, GPIO.OUT)
  GPIO.output(pin, 0)

GPIO.output(2, 1)
GPIO.output(3, 1)


for loop in range (0,100):
  for seconds in range (0,10):
  #   print seconds
      if seconds == 0:
           A, B, C, D = 0, 0, 0, 0
      elif seconds == 1:
           A, B, C, D = 0, 0, 0, 1
      elif seconds == 2:
           A, B, C, D = 0, 0, 1, 0
      elif seconds == 3:
           A, B, C, D = 0, 0, 1, 1
      elif seconds == 4:
           A, B, C, D = 0, 1, 0, 0
      elif seconds == 5:
           A, B, C, D = 0, 1, 0, 1
      elif seconds == 6:
           A, B, C, D = 0, 1, 1, 0
      elif seconds == 7:
           A, B, C, D = 0, 1, 1, 1
      elif seconds == 8:
           A, B, C, D = 1, 0, 0, 0
      elif seconds == 9:
           A, B, C, D = 1, 0, 0, 1
      else:
           #set ABCD to turn off nixie
           A, B, C, D = 1, 1, 1, 1

      #Set the GPIO pins to the BCD output
      GPIO.output(6, A)
      GPIO.output(13, B)
      GPIO.output(19, C)
      GPIO.output(26, D)

      time.sleep(1)
#  time.sleep(1)

GPIO.cleanup()

