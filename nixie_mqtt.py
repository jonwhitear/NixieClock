"""MQTT bridge for the Nixie Clock (e.g. for OpenHAB via Mosquitto).

Commands arrive on  <base>/.../set  topics and are handed to the clock through
the `submit` callback; the clock's settings are published (retained) on the
matching state topics. See docs/MQTT.md.

This module knows nothing about GPIO or Flask, so it can be tested anywhere.
It never raises into the clock: a missing library, an unreachable broker or a
bad message is logged and the clock carries on.
"""
from __future__ import print_function

import os

DEFAULT_BASE = 'nixieclock'
# Saved settings, each with a state topic <base>/<name> and a command topic <base>/<name>/set.
SETTINGS = ('scene', 'colour', 'brightness', 'speed', 'hourly_sweep')


def config_from_env(env=None):
    """Build the bridge settings from NIXIE_MQTT_* variables.

    Returns None when NIXIE_MQTT_HOST is unset, which means MQTT is disabled.
    """
    env = os.environ if env is None else env
    host = env.get('NIXIE_MQTT_HOST')
    if not host:
        return None
    try:
        port = int(env.get('NIXIE_MQTT_PORT', '1883'))
    except ValueError:
        print("MQTT disabled: NIXIE_MQTT_PORT is not a number")
        return None
    return {
        'host': host,
        'port': port,
        'username': env.get('NIXIE_MQTT_USER') or None,
        'password': env.get('NIXIE_MQTT_PASSWORD') or None,
        'base': env.get('NIXIE_MQTT_BASE', DEFAULT_BASE).strip('/') or DEFAULT_BASE,
        'client_id': env.get('NIXIE_MQTT_CLIENT_ID', DEFAULT_BASE),
    }


def state_messages(base, state):
    """Map the clock's settings dict to a list of (topic, payload) pairs."""
    msgs = [(base + '/' + name, str(state[name])) for name in SETTINGS]
    msgs.append((base + '/delay/on', str(state['on_delay'])))
    msgs.append((base + '/delay/off', str(state['off_delay'])))
    msgs.append((base + '/mode', state['mode']))
    msgs.append((base + '/scenes', state['scenes']))
    return msgs


def parse_command(base, topic, payload):
    """Turn an incoming message into (type, key, raw_value), or None if the
    topic is not one of ours. Validation is left to the caller.

    <base>/scene/set                            scene name
    <base>/colour/set                           h,s,b or RRGGBB
    <base>/brightness/set                       0-100, or ON (=100) / OFF (=0)
    <base>/speed/set                            percent, 10-400
    <base>/hourly_sweep/set                     ON | OFF
    <base>/alert/set                            alert name, or off
    <base>/solar/surplus/set                    watts, negative = importing
    <base>/delay/<on|off>/set                   seconds
    <base>/mode/set                             normal | lowpower
    """
    prefix = base + '/'
    if not topic.startswith(prefix) or not topic.endswith('/set'):
        return None
    parts = topic[len(prefix):-len('/set')].split('/')
    payload = payload.strip()
    if len(parts) == 1 and parts[0] in SETTINGS + ('alert',):
        return (parts[0], None, payload)
    if parts == ['solar', 'surplus']:
        return ('surplus', None, payload)
    if len(parts) == 2 and parts[0] == 'delay':
        return ('delay', parts[1], payload)
    if parts == ['mode']:
        return ('mode', payload.lower(), payload.lower())
    return None


class MqttBridge(object):
    """Connects to the broker in the background and keeps state in sync.

    submit(type, key, raw_value) -> None; raises ValueError for invalid input
        (and queue.Full style errors are the caller's to translate into
        ValueError too). It must be thread safe: paho calls it from its own thread.
    get_state() -> dict of the clock's current persisted settings.
    client: a paho Client, injectable for tests.
    """

    def __init__(self, config, submit, get_state, client=None):
        self.config = config
        self.base = config['base']
        self.submit = submit
        self.get_state = get_state
        self.status_topic = self.base + '/status'
        self.client = client if client is not None else self._make_client()

        if config.get('username'):
            self.client.username_pw_set(config['username'], config.get('password'))
        # If we vanish without saying goodbye the broker publishes this for us.
        self.client.will_set(self.status_topic, 'offline', qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        try:
            self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        except Exception:
            pass

    def _make_client(self):
        import paho.mqtt.client as mqtt
        cid = self.config['client_id']
        try:
            # paho-mqtt 2.x requires the callback API version to be named.
            return mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=cid)
        except AttributeError:
            return mqtt.Client(client_id=cid)  # paho-mqtt 1.x

    # -- lifecycle ---------------------------------------------------------

    def start(self):
        """Begin connecting. Never blocks: connect_async + a background
        thread that keeps retrying if the broker is down."""
        try:
            self.client.connect_async(self.config['host'], self.config['port'])
            self.client.loop_start()
            print("MQTT: connecting to %s:%s as %s, topics under '%s/'" % (
                self.config['host'], self.config['port'],
                self.config['client_id'], self.base))
        except Exception as e:
            print("MQTT: could not start:", e)

    def stop(self):
        try:
            self.client.publish(self.status_topic, 'offline', qos=1, retain=True)
            self.client.disconnect()
            self.client.loop_stop()
        except Exception as e:
            print("MQTT: error while stopping:", e)

    # -- publishing --------------------------------------------------------

    def publish_state(self):
        try:
            for topic, payload in state_messages(self.base, self.get_state()):
                self.client.publish(topic, payload, qos=1, retain=True)
        except Exception as e:
            print("MQTT: could not publish state:", e)

    # -- paho callbacks (run on paho's thread) -----------------------------

    def _on_connect(self, client, userdata, flags, rc):
        # Same signature in paho 1.x and in 2.x's VERSION1 callback API.
        if rc != 0:
            print("MQTT: broker refused connection, code", rc)
            return
        print("MQTT: connected")
        client.subscribe([(self.base + '/+/set', 1),
                          (self.base + '/delay/+/set', 1),
                          (self.base + '/solar/surplus/set', 1)])
        client.publish(self.status_topic, 'online', qos=1, retain=True)
        self.publish_state()

    def _on_disconnect(self, client, userdata, *args):
        print("MQTT: disconnected (will keep retrying)")

    def _on_message(self, client, userdata, msg):
        if getattr(msg, 'retain', False):
            # A retained command is a stale one replayed at connect time.
            print("MQTT: ignoring retained command on", msg.topic)
            return
        try:
            payload = msg.payload.decode('utf-8')
        except (UnicodeDecodeError, AttributeError):
            print("MQTT: ignoring non-text payload on", msg.topic)
            return
        parsed = parse_command(self.base, msg.topic, payload)
        if parsed is None:
            return
        try:
            self.submit(*parsed)
        except ValueError as e:
            print("MQTT: rejected %s = %r: %s" % (msg.topic, payload, e))
            # Re-publish the real values so a UI that optimistically showed
            # the rejected value snaps back.
            self.publish_state()
        except Exception as e:
            print("MQTT: error handling", msg.topic, ":", e)
