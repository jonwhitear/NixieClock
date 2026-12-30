# HTTP API

Flask, port **5000**, all hosts (`0.0.0.0`) by default; override with `NIXIE_HOST` / `NIXIE_PORT`. No auth. Changes to settings are queued and applied within ~0.1 s; alerts and the solar figure take effect at once.

| Method | Path | Notes |
|--------|------|-------|
| GET | `/` | Version string |
| GET | `/scenes` | `{"scenes": [...]}`, the available scenes |
| PUT | `/scene/<name>` | Backlight scene, see [SCENES.md](SCENES.md) |
| PUT | `/colour/<value>` | Base colour: `h,s,b` (h 0-360, s and b 0-100) or `RRGGBB`. Leave the `#` off, or send it as `%23` |
| PUT | `/brightness/<value>` | 0-100, `ON` = 100, `OFF` = 0. Scales every scene and alert |
| PUT | `/speed/<value>` | 10-400 %; 100 = as designed |
| PUT | `/hourly_sweep/<on\|off>` | Whether the hourly sweep plays |
| PUT | `/alert/<name>` | Play an alert, or `off` to cancel it |
| PUT | `/solar/surplus/<watts>` | For the `solar` scene. Negative = importing. `1234`, `-250`, `1234%20W`, `1.2%20kW` |
| PUT | `/delay/<on\|off>/<seconds>` | Tube on/off time per frame. `on`: 0.001-0.05, `off`: 0-0.1. Integers and decimals both fine, e.g. `0` or `0.002` |
| PUT | `/mode/<normal\|lowpower>` | `lowpower` turns the backlight off and halves tube on-time. Backlight settings are still accepted and show on return to `normal` |

```sh
curl http://nixieclock.local:5000/scenes
curl -X PUT http://nixieclock.local:5000/scene/ocean
curl -X PUT http://nixieclock.local:5000/colour/ff8000
curl -X PUT http://nixieclock.local:5000/brightness/40
curl -X PUT http://nixieclock.local:5000/alert/doorbell
curl -X PUT http://nixieclock.local:5000/solar/surplus/900
curl -X PUT http://nixieclock.local:5000/mode/lowpower
```

Each `PUT` returns what it set, as JSON. Errors: `400` for bad input (including an unknown scene or alert); `503` command queue full (it holds 10 commands, so retry shortly).

The scene, colour, brightness, speed, hourly sweep setting, mode and delays are saved to `nixieclock_state.json` and
restored on restart (see [ARCHITECTURE.md](ARCHITECTURE.md#persisted-state)). Alerts and the solar figure are not.
