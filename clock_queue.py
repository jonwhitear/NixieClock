#!/usr/bin/python

# Nixie Clock
#
# For the PCB v2 hardware (Hardware/pcb-v2). The v1 board needs the version at commit a0051be.
#
# The backlight LEDs are driven over SPI. /boot/firmware/config.txt needs
#     dtparam=spi=on
#     dtoverlay=spi0-0cs,no_miso
# so that SPI leaves GPIO 7, 8 and 9 alone: 8 and 9 are inputs of the minutes driver.

import RPi.GPIO as GPIO
import spidev
import time
import datetime
import json
import os
import sys
import subprocess
import random
import threading

# Accomodate both python 2 and 3 queue modules.
try:
   import queue
except ImportError:
   import Queue as queue

from flask import Flask, jsonify, abort

VERSION = "Python Nixie Clock, version 261229.1"

# Commands from the web API are put on this queue and applied by varThread.
# queue.Queue is thread safe, so no extra lock is needed.
CommandQueue = queue.Queue(10)

# Optional MQTT bridge (see nixie_mqtt.py, docs/MQTT.md); None when disabled.
mqtt_bridge = None

# Set to ask all worker threads to stop.
exit_event = threading.Event()

# Runtime settings are saved here after every applied command and reloaded at
# startup, so a reboot or power cut doesn't reset the clock. Override with
# NIXIE_STATE_FILE. The default sits next to this script (git-ignored).
STATE_FILE = os.environ.get('NIXIE_STATE_FILE',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'nixieclock_state.json'))

# Allowed range for the tube timing commands, in seconds. on_delay must be
# > 0 (randomiser divides by on_delay + off_delay and a tube that is never on
# is pointless); off_delay is capped so a typo can't freeze the display.
ON_DELAY_RANGE = (0.001, 0.05)
OFF_DELAY_RANGE = (0.0, 0.1)

# Backlight: six addressable RGB LEDs (APA106 / PL9823) in one chain on GPIO 10 (SPI MOSI).
LED_COUNT = 6
LED_ORDER = ('red', 'green', 'blue')    # order the LEDs take the colour bytes in; some parts want green first
LED_SPI_HZ = 2400000                    # four SPI bits make one LED bit of about 1.7 us
LED_SPI_PAIRS = (0x88, 0x8E, 0xE8, 0xEE)    # two LED bits (00, 01, 10, 11) as one SPI byte
LED_RESET = [0] * 100                   # line held low for more than 300 us latches the colours

# High voltage module enable: high = HV on. A pull-down on the board keeps it off while this pin is not driven.
HvOnPin = 19

red_dutycycle = 50
blue_dutycycle = 50
green_dutycycle = 50

start = datetime.datetime.now()
t_now = datetime.datetime.now()

hours = 0
tenshours = 0
minutes = 0
tensminutes = 0
seconds = 0
tensseconds = 0
microseconds = 0
on_delay = 0.01
off_delay = 0

mode = 'normal'
saved_dutycycles = (50, 50, 50)   # restored when leaving lowpower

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

class Backlight:
    #The chain of addressable LEDs, all showing the same colour

    def __init__(self):
        self.spi = spidev.SpiDev()
        self.spi.open(0, 0)
        self.spi.max_speed_hz = LED_SPI_HZ
        self.spi.mode = 0

    def show(self, red, green, blue):
        #Set every LED. Each value is a brightness from 0 to 100
        percent = {'red': red, 'green': green, 'blue': blue}
        data = []
        for colour in LED_ORDER:
            level = (percent[colour] * 255 + 50) // 100
            for shift in (6, 4, 2, 0):
                data.append(LED_SPI_PAIRS[(level >> shift) & 3])
        self.spi.writebytes(LED_RESET + data * LED_COUNT + LED_RESET)

def displayDigits(d1, d2, d3, d4, d5, d6, on_delay, off_delay):
    #Display the six digits passed
    MyDriver[0].setDigit(d6)            #Set Seconds
    MyDriver[1].setDigit(d4)            #Set Minutes
    MyDriver[2].setDigit(d2)            #Set Hours
    GPIO.output(MyAnodePin[0], 1)       # switch tube on
    time.sleep(on_delay)
    GPIO.output(MyAnodePin[0], 0)       # switch tube off
    time.sleep(off_delay)
    
    MyDriver[0].setDigit(d5)            #Set Tens Seconds
    MyDriver[1].setDigit(d3)            #Set Tens Minutes
    MyDriver[2].setDigit(d1)            #Set Tens Hours
    GPIO.output(MyAnodePin[1], 1)       # switch tube on
    time.sleep(on_delay)
    GPIO.output(MyAnodePin[1], 0)       # switch tube off
    time.sleep(off_delay)

def randomiser(duration,on_delay,off_delay):
    #display random digits for "duration" seconds, each digit displayed for 0.2 seconds

    outerloops = int(duration / 0.1)
    innerloops = int((0.1 / (on_delay + off_delay))/2)

    for x in range (0, outerloops):
        d1 = random.randint(0,9)
        d2 = random.randint(0,9)
        d3 = random.randint(0,9)
        d4 = random.randint(0,9)
        d5 = random.randint(0,9)
        d6 = random.randint(0,9)
        for y in range (0, innerloops):
            displayDigits(d1,d2,d3,d4,d5,d6,on_delay,off_delay)

def getState():
    #Snapshot of the persisted settings. In lowpower the live backlight is 0,
    #so the colours to remember are the ones saved on entering it.
    if mode == 'lowpower':
        r, g, b = saved_dutycycles
    else:
        r, g, b = red_dutycycle, green_dutycycle, blue_dutycycle
    return {'mode': mode, 'red': r, 'green': g, 'blue': b,
            'on_delay': on_delay, 'off_delay': off_delay}

def saveState(path=None):
    #Write settings atomically (temp file + rename) so a power cut mid-write
    #can't leave a corrupt file. Never raises: a failed save must not stop the clock.
    path = path or STATE_FILE
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w') as f:
            json.dump(getState(), f)
            f.flush()
            os.fsync(f.fileno())
        os.rename(tmp, path)   # atomic on POSIX
    except (IOError, OSError) as e:
        print("Could not save state to", path, ":", e)

def loadState(path=None):
    #Restore saved settings. Anything missing or invalid is skipped, so a
    #damaged or hand-edited file just falls back to the defaults.
    global red_dutycycle, green_dutycycle, blue_dutycycle
    global on_delay, off_delay, mode, saved_dutycycles
    path = path or STATE_FILE
    try:
        with open(path) as f:
            state = json.load(f)
        if not isinstance(state, dict):
            raise ValueError("not a JSON object")
    except IOError:
        print("No saved state at", path, "- using defaults")
        return False
    except ValueError as e:
        print("Ignoring unreadable state file", path, ":", e)
        return False

    def number(key, low, high):
        v = state.get(key)
        # bool is an int subclass; nan fails the range test
        if isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high:
            return v
        return None

    colours = [number(k, 0, 100) for k in ('red', 'green', 'blue')]
    if None not in colours:
        saved_dutycycles = tuple(colours)
        red_dutycycle, green_dutycycle, blue_dutycycle = colours
    on = number('on_delay', *ON_DELAY_RANGE)
    off = number('off_delay', *OFF_DELAY_RANGE)
    if on is not None:
        on_delay = on
    if off is not None:
        off_delay = off
    if state.get('mode') == 'lowpower':
        mode = 'lowpower'
        red_dutycycle = green_dutycycle = blue_dutycycle = 0
    print("Restored state from", path, ":", getState())
    return True

def applyCommand(cmd):
    #Apply one (type, key, value) command taken from CommandQueue.
    global red_dutycycle, blue_dutycycle, green_dutycycle
    global on_delay, off_delay, mode, saved_dutycycles

    type, key, value = cmd

    if type == 'mode':
        print("Setting mode to ", key)
        if key == 'lowpower' and mode != 'lowpower':
            mode = key
            saved_dutycycles = (red_dutycycle, green_dutycycle, blue_dutycycle)
            red_dutycycle = 0
            blue_dutycycle = 0
            green_dutycycle = 0
            off_delay = 0.005
            on_delay = 0.005
        elif key == 'normal' and mode != 'normal':
            mode = key
            red_dutycycle, green_dutycycle, blue_dutycycle = saved_dutycycles
            off_delay = 0
            on_delay = 0.01

    elif type == 'dutycycle' and mode == 'lowpower':
        print("Ignoring dutycycle setting, as mode is lowpower")

    elif type == 'dutycycle':
        print("Setting", key, "duty cycle/s to ", value)
        if key == 'red':
            red_dutycycle = value
        elif key == 'blue':
            blue_dutycycle = value
        elif key == 'green':
            green_dutycycle = value
        else: #all
            red_dutycycle = value
            blue_dutycycle = value
            green_dutycycle = value

    elif type == 'delay':
        print("Setting", key, "delay to ", value)
        if key == 'on':
            on_delay = value
        else: #off
            off_delay = value

    else: # something strange
        print("Unrecognised command")

class varThread (threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)
    def run(self):
        print("VAR thread: run")
        global t_now
        global hours
        global tenshours
        global minutes
        global tensminutes
        global seconds
        global tensseconds
        global microseconds

        # Repeatedly get the current local time of day and set vars
        # (set the Pi's timezone with raspi-config).
        while not exit_event.is_set():
            t_now = datetime.datetime.now()
            #set vars (integer maths, so the digits are ints not floats)
            hours = t_now.hour % 10
            tenshours = t_now.hour // 10
            minutes = t_now.minute % 10
            tensminutes = t_now.minute // 10
            seconds = t_now.second % 10
            tensseconds = t_now.second // 10
            microseconds = t_now.microsecond

            try:
                cmd = CommandQueue.get_nowait()
            except queue.Empty:
                cmd = None
            if cmd is not None:
                print("Got command from queue: ", cmd)
                applyCommand(cmd)
                saveState()
                publishState()

            exit_event.wait(0.1)

class backlightThread (threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)
    def run(self):
        print("BACKLIGHT thread: run")

        global red_dutycycle
        global blue_dutycycle
        global green_dutycycle
        
        while not exit_event.is_set():
            MyBacklight.show(red_dutycycle, green_dutycycle, blue_dutycycle)
            exit_event.wait(1)

        # the LEDs hold their last colour, so switch them off
        MyBacklight.show(0, 0, 0)

class displayThread (threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)
    def run(self):
        print("DISPLAY thread: run")
        last_random_minute = None
        while not exit_event.is_set():
            #at 30 seconds past each minute, run the 1 second randomiser once
            now = t_now
            if now.second == 30 and last_random_minute != now.minute:
                last_random_minute = now.minute
                randomiser(1,on_delay,off_delay)
            # display the time
            displayDigits(tenshours,hours,tensminutes,minutes,tensseconds,seconds,on_delay,off_delay)

def parseDutycycle(colour, raw):
    #Return a validated ('dutycycle', colour, 0-100 int) command, or raise ValueError.
    if colour not in ('red', 'green', 'blue', 'all'):
        raise ValueError("Invalid Colour")
    try:
        value = float(raw)
        value = int(round(value))
    except (ValueError, OverflowError):    # junk, nan or inf
        raise ValueError("Invalid Duty Cycle")
    if not (0 <= value <= 100):
        raise ValueError("Invalid Duty Cycle")
    return ('dutycycle', colour, value)

def parseDelay(type, raw):
    #Return a validated ('delay', type, seconds) command, or raise ValueError.
    if type not in ('on', 'off'):
        raise ValueError("Invalid Type")
    try:
        value = float(raw)
    except ValueError:
        raise ValueError("Invalid Delay")
    low, high = ON_DELAY_RANGE if type == 'on' else OFF_DELAY_RANGE
    # Written as "not in range" so that nan is rejected too.
    if not (low <= value <= high):
        raise ValueError("Delay must be between %s and %s seconds" % (low, high))
    return ('delay', type, value)

def parseMode(mode):
    if mode not in ('lowpower', 'normal'):
        raise ValueError("Invalid Mode")
    return ('mode', mode, 0)

def parseCommand(type, key, raw):
    #Dispatch used by the MQTT bridge.
    if type == 'dutycycle':
        return parseDutycycle(key, raw)
    if type == 'delay':
        return parseDelay(key, raw)
    if type == 'mode':
        return parseMode(key)
    raise ValueError("Unknown command")

def tryEnqueue(command):
    #Put a command on the queue without blocking. False if the queue is full.
    try:
        CommandQueue.put_nowait(command)
        return True
    except queue.Full:
        print("Command queue full... failing")
        return False

def enqueue(command):
    #For the web API: 503 if the queue is full.
    if not tryEnqueue(command):
        abort(503, "Command Queue Full")

def submitCommand(type, key, raw):
    #For the MQTT bridge: validate and queue, raising ValueError if it can't.
    command = parseCommand(type, key, raw)
    if not tryEnqueue(command):
        raise ValueError("Command queue full")

def publishState():
    if mqtt_bridge is not None:
        mqtt_bridge.publish_state()

def create_app():
    app = Flask(__name__)

    @app.route('/')
    def hello_world():
        print("Returning version info")
        return VERSION

    def checked(parse, *args):
        try:
            return parse(*args)
        except ValueError as e:
            abort(400, str(e))

    @app.route('/dutycycle/<string:colour>/<int:dutycycle>', methods=['PUT'])
    def putdutycycle(colour, dutycycle):
        enqueue(checked(parseDutycycle, colour, dutycycle))
        return jsonify({colour: dutycycle})

    @app.route('/delay/<string:type>/<string:delay>', methods=['PUT'])
    def putdelay(type, delay):
        command = checked(parseDelay, type, delay)
        enqueue(command)
        return jsonify({type: command[2]})

    @app.route('/mode/<string:mode>', methods=['PUT'])
    def putmode(mode):
        enqueue(checked(parseMode, mode))
        return jsonify({'mode': mode})

    return app

def startMqtt():
    #Start the MQTT bridge if NIXIE_MQTT_HOST is set. Any problem is logged
    #and the clock carries on without it.
    global mqtt_bridge
    try:
        import nixie_mqtt
        config = nixie_mqtt.config_from_env()
        if config is None:
            print("MQTT disabled (NIXIE_MQTT_HOST not set)")
            return
        mqtt_bridge = nixie_mqtt.MqttBridge(config, submitCommand, getState)
        mqtt_bridge.start()
    except Exception as e:     # e.g. paho-mqtt not installed
        mqtt_bridge = None
        print("MQTT unavailable:", e)

def main():
    threads = []
    try:
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)

        print("Raspberry Pi Board Revision: ", GPIO.RPI_INFO['P1_REVISION'])
        print("GPIO Library Version: ", GPIO.VERSION)

        global MyDriver
        MyDriver=[0 for j in range(3)]
        MyDriver[2] = Driver(4,2,3,15)
        MyDriver[1] = Driver(25,24,9,8)
        MyDriver[0] = Driver(20,16,26,21)

        global MyAnodePin
        MyAnodePin=[0 for j in range(2)]
        MyAnodePin[0]=23        # units tubes
        MyAnodePin[1]=18        # tens tubes

        GPIO.setup(MyAnodePin[0], GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(MyAnodePin[1], GPIO.OUT, initial=GPIO.LOW)

        global MyBacklight
        MyBacklight = Backlight()
        MyBacklight.show(0, 0, 0)

        print("Driver pin assignments:")
        print("Driver 0: ", MyDriver[0].displayDriver())
        print("Driver 1; ", MyDriver[1].displayDriver())
        print("Driver 2; ", MyDriver[2].displayDriver())

        # both anode groups are off and the drivers are set, so the high voltage can come on
        GPIO.setup(HvOnPin, GPIO.OUT, initial=GPIO.LOW)
        GPIO.output(HvOnPin, 1)

        loadState()
        startMqtt()

        #Startup display loop - cycle through digits, displaying each for delay 0.5s
        loops = int((0.5 / (on_delay + off_delay))/2)
        for x in range (0, 10):
            print("Displaying digit: ", x)
            for y in range (0, loops):
                displayDigits(x,x,x,x,x,x,on_delay,off_delay)

        #Done with init, spin up threads
        threads = [varThread(), backlightThread(), displayThread()]
        for t in threads:
            t.start()

        #start the web api (in the main thread). Returns on Ctrl-C.
        # NIXIE_HOST / NIXIE_PORT override the defaults, e.g. NIXIE_HOST=127.0.0.1
        # to stop the (unauthenticated) API being reachable from the network.
        print("MAIN thread:")
        app = create_app()
        app.run(debug=False,
                host=os.environ.get('NIXIE_HOST', '0.0.0.0'),
                port=int(os.environ.get('NIXIE_PORT', '5000')))

    except KeyboardInterrupt:
        print('Interrupted')

    finally:
        # Stop and wait for the worker threads, then cleanup GPIO on exit.
        # Otherwise, you'll get a warning next time you configure the pins.
        exit_event.set()
        if mqtt_bridge is not None:
            mqtt_bridge.stop()
        for t in threads:
            t.join()
        print("Exiting Main Thread")
        # This also releases the HV enable pin, which switches the high voltage off.
        GPIO.cleanup()

if __name__ == "__main__":
    print("NixieClock is being run directly")
    main()
else:
    print("NixieClock is being imported into another module")

