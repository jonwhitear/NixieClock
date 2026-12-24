#!/usr/bin/python

# Nixie Clock
#
#
#

import RPi.GPIO as GPIO
import time
import datetime
import sys
import subprocess
import random

class Driver:
   #Common base class for driver chips
 
   def __init__(self, PinA, PinB, PinC, PinD):
      self.PinA = PinA
      self.PinB = PinB
      self.PinC = PinC
      self.PinD = PinD

      GPIO.setup(self.PinA, GPIO.OUT)
      GPIO.setup(self.PinB, GPIO.OUT) 
      GPIO.setup(self.PinC, GPIO.OUT)
      GPIO.setup(self.PinD, GPIO.OUT)

      GPIO.output(self.PinA, 0) #Turn off the pin
      GPIO.output(self.PinB, 0)
      GPIO.output(self.PinC, 0)
      GPIO.output(self.PinD, 0)
      
   def displayDriver(self):
      return 'Pins A : ', self.PinA,  ', B: ', self.PinB, 'C : ', self.PinC,  ', D: ', self.PinD

   def setDigit(self, digit):
      self.digit = digit

      if self.digit == 0:
           A, B, C, D = 0, 0, 0, 0
      elif self.digit == 1:
           A, B, C, D = 0, 0, 0, 1
      elif self.digit == 2:
           A, B, C, D = 0, 0, 1, 0
      elif self.digit == 3:
           A, B, C, D = 0, 0, 1, 1
      elif self.digit == 4:
           A, B, C, D = 0, 1, 0, 0
      elif self.digit == 5:
           A, B, C, D = 0, 1, 0, 1
      elif self.digit == 6:
           A, B, C, D = 0, 1, 1, 0
      elif self.digit == 7:
           A, B, C, D = 0, 1, 1, 1
      elif self.digit == 8:
           A, B, C, D = 1, 0, 0, 0
      elif self.digit == 9:
           A, B, C, D = 1, 0, 0, 1
      else:
           #set ABCD to turn off nixie
           A, B, C, D = 1, 1, 1, 1
          
      #Set the GPIO pins to the BCD output
      GPIO.output(self.PinA, A)
      GPIO.output(self.PinB, B)
      GPIO.output(self.PinC, C)
      GPIO.output(self.PinD, D) 

def displayDigits(d1, d2, d3, d4, d5, d6, delay):
    #Display the six digits passed
    MyDriver[0].setDigit(d6)            #Set Seconds
    MyDriver[1].setDigit(d4)            #Set Minutes
    MyDriver[2].setDigit(d2)            #Set Hours
    GPIO.output(MyAnodePin[0], 1)       # switch tube on
    time.sleep(delay)
    GPIO.output(MyAnodePin[0], 0)       # switch tube off

    MyDriver[0].setDigit(d5)            #Set Tens Seconds
    MyDriver[1].setDigit(d3)            #Set Tens Minutes
    MyDriver[2].setDigit(d1)            #Set Tens Hours
    GPIO.output(MyAnodePin[1], 1)       # switch tube on
    time.sleep(delay)
    GPIO.output(MyAnodePin[1], 0)       # switch tube off           

def randomiser(duration,delay):
    #display random digits for "duration" seconds, each digit displayed for 0.2 seconds

    outerloops = int(duration / 0.1)
    innerloops = int((0.1 / delay)/2)

    for x in range (0, outerloops):
	d1 = random.randint(0,9)	
	d2 = random.randint(0,9)
	d3 = random.randint(0,9)
	d4 = random.randint(0,9)
	d5 = random.randint(0,9)
	d6 = random.randint(0,9)
    	for y in range (0, innerloops):
               displayDigits(d1,d2,d3,d4,d5,d6,delay)

def main():
    try:
        GPIO.setmode(GPIO.BCM)

        print "Raspberry Pi Board Revision: ", GPIO.RPI_INFO['P1_REVISION']
        print "GPIO Library Version: ", GPIO.VERSION

        global MyDriver
        MyDriver=[0 for j in range(3)]
        MyDriver[2] = Driver(19,6,13,26)
        MyDriver[1] = Driver(20,12,16,21)
        MyDriver[0] = Driver(8,24,25,7)

        global MyAnodePin
        MyAnodePin=[0 for j in range(2)]
        MyAnodePin[0]=2
        MyAnodePin[1]=3

        GPIO.setup(MyAnodePin[0], GPIO.OUT)
        GPIO.setup(MyAnodePin[1], GPIO.OUT)

        print "Driver pin assignments:"
        print "Driver 0: ", MyDriver[0].displayDriver()
        print "Driver 1; ", MyDriver[1].displayDriver()
        print "Driver 2; ", MyDriver[2].displayDriver()

        LED_Red_Pin = 27
        LED_Blue_Pin = 22
        LED_Green_Pin = 17

        GPIO.setup(LED_Red_Pin, GPIO.OUT)
        GPIO.setup(LED_Blue_Pin, GPIO.OUT)
        GPIO.setup(LED_Green_Pin, GPIO.OUT)
        
        print "Green LED"
        GPIO.output(LED_Red_Pin, 1)
        GPIO.output(LED_Blue_Pin, 1)
        GPIO.output(LED_Green_Pin, 0)
        time.sleep(2)

        print "Blue LED"
        GPIO.output(LED_Red_Pin, 1)
        GPIO.output(LED_Blue_Pin, 0)
        GPIO.output(LED_Green_Pin, 1)
        time.sleep(2)

        print "Red LED"
        GPIO.output(LED_Red_Pin, 0)
        GPIO.output(LED_Blue_Pin, 1)
        GPIO.output(LED_Green_Pin, 1)
        time.sleep(2)

        print "LED off"
        GPIO.output(LED_Red_Pin, 1)
        GPIO.output(LED_Blue_Pin, 1)
        GPIO.output(LED_Green_Pin, 1)
        time.sleep(2)

      #Startup display loop - cycle through digits, displaying each for delay 0.2s

	delay = 0.01
	loops = int((0.5 / delay)/2)

        for x in range (0, 10):
	     print "Displaying digit: ", x
             for y in range (0, loops):
                displayDigits(x,x,x,x,x,x,delay)
        
        # Define Nixie tubes
         
        # Main function
        # display time on the six tubes
        #
        # Tube Anode Driver Description
        #  1     0     0    Tens Hours
        #  2     1     0    Hours
        #  3     2     0    Tens Minutes
        #  4     0     1    Minutes
        #  5     1     1    Tens Seconds
        #  6     2     1    Seconds
        
        # Repeatedly get the current time of day and display it on the tubes.
        # (the time retrieved will be in UTC; you'll want to adjust for your
        # time zone)

        start = datetime.datetime.now()
        
        while True:
            t_now = datetime.datetime.now()

            hours = t_now.hour % 10
            tenshours = (t_now.hour - hours) / 10
            minutes = t_now.minute % 10
            tensminutes = (t_now.minute - minutes ) /10
            seconds = t_now.second % 10
            tensseconds = (t_now.second - seconds ) /10
            microseconds = t_now.microsecond

	    #if we're at 30 seconds past the minute, call a 2 second randomiser
	    if t_now.second == 30:
		randomiser(1,delay) 

	    # display the time
            displayDigits(tenshours,hours,tensminutes,minutes,tensseconds,seconds,delay)
       
    except KeyboardInterrupt:
        print 'Interrupted'
        
    finally:
        # Cleanup GPIO on exit. Otherwise, you'll get a warning next time toy
        # configure the pins.
        GPIO.cleanup()

if __name__ == "__main__":
    main()




