"""Tests for nixie_mqtt.py and its wiring into clock_queue.py (no broker needed).

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import test_clock_queue  # noqa: E402  (installs the fake RPi.GPIO)
import backlight
import clock_queue as c
import nixie_mqtt as m

STATE = {'mode': 'normal', 'scene': 'ocean', 'colour': '30,100,100', 'brightness': 50,
         'speed': 100, 'hourly_sweep': 'ON', 'on_delay': 0.01, 'off_delay': 0,
         'scenes': 'ocean,solid'}


class FakeClient(object):
    def __init__(self):
        self.published = []
        self.subscribed = []
        self.will = None
        self.auth = None
        self.started = None
        self.stopped = False
        self.fail_publish = False

    def username_pw_set(self, u, p): self.auth = (u, p)
    def will_set(self, topic, payload, qos=0, retain=False): self.will = (topic, payload, retain)
    def reconnect_delay_set(self, **kw): pass
    def connect_async(self, host, port): self.started = (host, port)
    def loop_start(self): pass
    def loop_stop(self): self.stopped = True
    def disconnect(self): pass
    def subscribe(self, topics): self.subscribed.extend(t for t, _ in topics)

    def publish(self, topic, payload, qos=0, retain=False):
        if self.fail_publish:
            raise IOError("boom")
        self.published.append((topic, payload, retain))


class Msg(object):
    def __init__(self, topic, payload, retain=False):
        self.topic, self.payload, self.retain = topic, payload.encode(), retain


def make(submit=None, state=None):
    client = FakeClient()
    calls = []
    bridge = m.MqttBridge(
        {'host': 'h', 'port': 1883, 'base': 'nixieclock', 'client_id': 'x',
         'username': 'u', 'password': 'p'},
        submit or (lambda *a: calls.append(a)),
        lambda: dict(state or STATE), client=client)
    return bridge, client, calls


class ConfigTests(unittest.TestCase):
    def test_disabled_without_host(self):
        self.assertIsNone(m.config_from_env({}))

    def test_defaults_and_overrides(self):
        cfg = m.config_from_env({'NIXIE_MQTT_HOST': 'b'})
        self.assertEqual((cfg['port'], cfg['base'], cfg['username']), (1883, 'nixieclock', None))
        cfg = m.config_from_env({'NIXIE_MQTT_HOST': 'b', 'NIXIE_MQTT_PORT': '8883',
                                 'NIXIE_MQTT_USER': 'u', 'NIXIE_MQTT_PASSWORD': 'p',
                                 'NIXIE_MQTT_BASE': '/home/clock/'})
        self.assertEqual((cfg['port'], cfg['username'], cfg['password'], cfg['base']),
                         (8883, 'u', 'p', 'home/clock'))

    def test_bad_port_disables(self):
        self.assertIsNone(m.config_from_env({'NIXIE_MQTT_HOST': 'b', 'NIXIE_MQTT_PORT': 'x'}))


class ParseTests(unittest.TestCase):
    def p(self, topic, payload):
        return m.parse_command('nixieclock', topic, payload)

    def test_commands(self):
        for name, payload in (('scene', 'ocean'), ('colour', '#ff0000'), ('brightness', 'ON'),
                              ('speed', '200'), ('hourly_sweep', 'OFF'), ('alert', 'doorbell')):
            self.assertEqual(self.p('nixieclock/%s/set' % name, ' %s ' % payload), (name, None, payload))
        self.assertEqual(self.p('nixieclock/solar/surplus/set', '1.2 kW'), ('surplus', None, '1.2 kW'))
        self.assertEqual(self.p('nixieclock/delay/off/set', ' 0.002 '), ('delay', 'off', '0.002'))
        self.assertEqual(self.p('nixieclock/mode/set', 'LowPower'), ('mode', 'lowpower', 'lowpower'))

    def test_other_topics_ignored(self):
        for t in ('nixieclock/scene', 'other/mode/set', 'nixieclock/bogus/set',
                  'nixieclock/dutycycle/red/set', 'nixieclock/solar/set', 'nixieclock/scenes/set',
                  'nixieclock/surplus/set', 'nixieclock/status'):
            self.assertIsNone(self.p(t, '1'), t)


class BridgeTests(unittest.TestCase):
    def test_setup(self):
        b, client, _ = make()
        self.assertEqual(client.auth, ('u', 'p'))
        self.assertEqual(client.will, ('nixieclock/status', 'offline', True))
        b.start()
        self.assertEqual(client.started, ('h', 1883))

    def test_connect_subscribes_and_publishes_retained_state(self):
        b, client, _ = make()
        b._on_connect(client, None, {}, 0)
        self.assertEqual(sorted(client.subscribed), [
            'nixieclock/+/set', 'nixieclock/delay/+/set', 'nixieclock/solar/surplus/set'])
        pub = dict((t, (p, r)) for t, p, r in client.published)
        self.assertEqual(pub['nixieclock/status'], ('online', True))
        for name in ('scene', 'colour', 'brightness', 'speed', 'hourly_sweep', 'scenes'):
            self.assertEqual(pub['nixieclock/' + name], (str(STATE[name]), True))
        self.assertNotIn('nixieclock/alert', pub)
        self.assertNotIn('nixieclock/solar/surplus', pub)
        self.assertEqual(pub['nixieclock/delay/on'], ('0.01', True))
        self.assertEqual(pub['nixieclock/mode'], ('normal', True))

    def test_refused_connection_does_nothing(self):
        b, client, _ = make()
        b._on_connect(client, None, {}, 5)
        self.assertEqual((client.subscribed, client.published), ([], []))

    def test_message_is_submitted(self):
        b, client, calls = make()
        b._on_message(client, None, Msg('nixieclock/brightness/set', '80'))
        self.assertEqual(calls, [('brightness', None, '80')])

    def test_retained_commands_ignored(self):
        b, client, calls = make()
        b._on_message(client, None, Msg('nixieclock/mode/set', 'lowpower', retain=True))
        b._on_message(client, None, Msg('nixieclock/solar/surplus/set', '900', retain=True))
        self.assertEqual(calls, [])

    def test_rejected_command_resyncs_state(self):
        def reject(*a): raise ValueError("nope")
        b, client, _ = make(submit=reject)
        b._on_message(client, None, Msg('nixieclock/brightness/set', '999'))
        self.assertIn(('nixieclock/brightness', '50', True), client.published)

    def test_unexpected_errors_and_bad_payload_do_not_raise(self):
        def explode(*a): raise RuntimeError("bug")
        b, client, _ = make(submit=explode)
        b._on_message(client, None, Msg('nixieclock/mode/set', 'normal'))
        bad = Msg('nixieclock/mode/set', 'x'); bad.payload = b'\xff\xfe'
        b._on_message(client, None, bad)

    def test_publish_failure_does_not_raise(self):
        b, client, _ = make()
        client.fail_publish = True
        b.publish_state()

    def test_stop_says_offline(self):
        b, client, _ = make()
        b.stop()
        self.assertIn(('nixieclock/status', 'offline', True), client.published)
        self.assertTrue(client.stopped)


class WiringTests(unittest.TestCase):
    """The bridge's submit callback is clock_queue.submitCommand."""

    def setUp(self):
        test_clock_queue.drain()
        test_clock_queue.fresh_lights()

    def test_valid_command_is_queued_validated(self):
        c.submitCommand('brightness', None, '80.4')
        self.assertEqual(c.CommandQueue.get_nowait(), ('brightness', None, 80))
        c.submitCommand('delay', 'off', '0.002')
        self.assertEqual(c.CommandQueue.get_nowait(), ('delay', 'off', 0.002))
        c.submitCommand('mode', 'lowpower', 'lowpower')
        self.assertEqual(c.CommandQueue.get_nowait(), ('mode', 'lowpower', 0))

    def test_invalid_commands_raise_and_queue_nothing(self):
        for args in (('brightness', None, '101'), ('brightness', None, 'nan'),
                     ('speed', None, 'inf'), ('colour', None, 'pink'), ('scene', None, 'nope'),
                     ('alert', None, 'nope'), ('surplus', None, 'nan'),
                     ('hourly_sweep', None, '1'), ('dutycycle', 'red', '5'),
                     ('delay', 'on', '0'), ('delay', 'off', 'x'), ('mode', 'turbo', 'turbo'),
                     ('bogus', 'a', 'b')):
            with self.assertRaises(ValueError, msg=args):
                c.submitCommand(*args)
        self.assertTrue(c.CommandQueue.empty())

    def test_edited_scene_file_is_picked_up_and_published(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = os.path.join(folder, 'mine.json')
        c.lights = backlight.Engine(user_path=path)
        b, client, _ = make()
        b.get_state = c.publishedState
        old, c.mqtt_bridge = c.mqtt_bridge, b
        try:
            with open(path, 'w') as f:
                f.write('{"scenes": {"mine": {"effect": "solid"}}}')
            c.submitCommand('scene', None, 'mine')
        finally:
            c.mqtt_bridge = old
        published = dict((t, p) for t, p, _ in client.published)
        self.assertIn('mine', published['nixieclock/scenes'].split(','))

    def test_full_queue_raises(self):
        for _ in range(10):
            c.submitCommand('mode', 'normal', 'normal')
        with self.assertRaises(ValueError):
            c.submitCommand('mode', 'normal', 'normal')

    def test_end_to_end_with_fake_client(self):
        b, client, _ = make()
        b.submit, b.get_state = c.submitCommand, c.publishedState
        old, c.mqtt_bridge = c.mqtt_bridge, b
        try:
            b._on_message(client, None, Msg('nixieclock/brightness/set', '42'))
            c.applyCommand(c.CommandQueue.get_nowait())
            c.publishState()
        finally:
            c.mqtt_bridge = old
        self.assertIn(('nixieclock/brightness', '42', True), client.published)

    def test_start_without_host_is_disabled(self):
        os.environ.pop('NIXIE_MQTT_HOST', None)
        c.mqtt_bridge = None
        c.startMqtt()
        self.assertIsNone(c.mqtt_bridge)


if __name__ == '__main__':
    unittest.main()
