#! /usr/bin/env python
#
# Fade an LED (or one color of an RGB LED) using GPIO's PWM capabilities.
#
# Usage:
#   sudo python colors.py 255 255 255
#
# @author Jeff Geerling, 2015

import time
import RPi.GPIO as GPIO
import gaugette.rotary_encoder
import gaugette.switch

#Note WiringPi pin numbering for rotary encoder class

A_PIN  = 26
B_PIN  = 27
SW_PIN = 25

encoder = gaugette.rotary_encoder.RotaryEncoder(A_PIN, B_PIN)
switch = gaugette.switch.Switch(SW_PIN)
last_state = None

# LED pin mapping. PGIO pin numbering here
red = 19
#green = 13
#blue = 19

# GPIO setup.
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)

GPIO.setup(red, GPIO.OUT)
#GPIO.setup(green, GPIO.OUT)
#GPIO.setup(blue, GPIO.OUT)

# Set up colors using PWM so we can control individual brightness.
RED = GPIO.PWM(red, 100)
#GREEN = GPIO.PWM(green, 100)
#BLUE = GPIO.PWM(blue, 100)
RED.start(0)
#GREEN.start(0)
#BLUE.start(0)

#RED.ChangeDutyCycle(rgb[0])
#GREEN.ChangeDutyCycle(rgb[1])
#BLUE.ChangeDutyCycle(rgb[2])

brightness = 100

while True:
    delta = encoder.get_delta()
    if delta!=0:
	print delta
        brightness += delta

	if brightness > 100:
		brightness = 100
	if brightness < 0:
		brightness = 0

	print brightness
	RED.ChangeDutyCycle(brightness)

    sw_state = switch.get_state()
    if sw_state != last_state:
        print "switch %d" % sw_state
        last_state = sw_state

GPIO.cleanup()
