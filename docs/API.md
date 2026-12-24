# HTTP API

Flask, port **5000**, all hosts (`0.0.0.0`). No auth. Changes are queued and applied within ~0.1 s.

| Method | Path | Notes |
|--------|------|-------|
| GET | `/` | Version string |
| PUT | `/dutycycle/<red\|green\|blue\|all>/<0-100>` | Backlight brightness. Ignored in `lowpower` mode. Returns `{colour: value}` |
| PUT | `/delay/<on\|off>/<float>` | Tube on/off time per frame in seconds. Must contain a decimal point, e.g. `0.01` |
| PUT | `/mode/<normal\|lowpower>` | `lowpower` turns the backlight off and halves tube on-time |

```sh
curl http://nixieclock.local:5000/
curl -X PUT http://nixieclock.local:5000/dutycycle/red/80
curl -X PUT http://nixieclock.local:5000/delay/off/0.002
curl -X PUT http://nixieclock.local:5000/mode/lowpower
```

Errors: `400` invalid duty cycle; `404` invalid colour/type/mode, or queue full (queue holds 10 commands).
