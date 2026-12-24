import gaugette.rotary_encoder
import gaugette.switch

#Note WiringPi pin numbering for rotary encoder class
 
A_PIN  = 26
B_PIN  = 27
SW_PIN = 25
 
encoder = gaugette.rotary_encoder.RotaryEncoder(A_PIN, B_PIN)
switch = gaugette.switch.Switch(SW_PIN)
last_state = None
 
while True:
    delta = encoder.get_delta()
    if delta!=0:
        print "rotate %d" % delta
 
    sw_state = switch.get_state()
    if sw_state != last_state:
        print "switch %d" % sw_state
        last_state = sw_state
