# HTTP API

Flask, port **5000**, all hosts (`0.0.0.0`) by default; override with `NIXIE_HOST` / `NIXIE_PORT`. No auth. Changes are queued and applied within ~0.1 s.

| Method | Path | Notes |
|--------|------|-------|
| GET | `/` | Version string |
| PUT | `/dutycycle/<red\|green\|blue\|all>/<0-100>` | Backlight brightness. Ignored in `lowpower` mode. Returns `{colour: value}` |
| PUT | `/delay/<on\|off>/<seconds>` | Tube on/off time per frame. `on`: 0.001-0.05, `off`: 0-0.1. Integers and decimals both fine, e.g. `0` or `0.002` |
| PUT | `/mode/<normal\|lowpower>` | `lowpower` turns the backlight off and halves tube on-time |

```sh
curl http://nixieclock.local:5000/
curl -X PUT http://nixieclock.local:5000/dutycycle/red/80
curl -X PUT http://nixieclock.local:5000/delay/off/0.002
curl -X PUT http://nixieclock.local:5000/mode/lowpower
```

Errors: `400` invalid colour, type, mode, duty cycle or delay; `503` command queue full (it holds 10 commands, so retry shortly).

Settings changed through the API are saved to `nixieclock_state.json` and restored on restart (see
[ARCHITECTURE.md](ARCHITECTURE.md#persisted-state)).
