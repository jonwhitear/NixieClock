# Backlight scenes

A **scene** is what the six LEDs show all the time. An **alert** plays over it for a set time. Both are named
entries in a JSON file, each using one of the effects below.

Every scene and alert is also scaled by the **brightness** setting, and in `lowpower` mode the LEDs are off.

## Trying them without the clock

```sh
python3 tools/preview_backlight.py --list
python3 tools/preview_backlight.py --scene ocean
python3 tools/preview_backlight.py --scene gradient --colour 30,100,100 --brightness 100 --speed 200
python3 tools/preview_backlight.py --scene solar --surplus -900
python3 tools/preview_backlight.py --scene daylight --at 06:30
python3 tools/preview_backlight.py --scene sunset --alert hourly_sweep
```

It needs a terminal with truecolour (24-bit) support, and no Python packages. LEDs will not look exactly like a screen.

## Adding a scene

Put your own in `nixieclock_scenes.json` next to `clock_queue.py` (git-ignored; `NIXIE_SCENES_FILE` changes the path).
They are added to the shipped ones in `scenes.json`, and replace any with the same name.

```json
{
  "scenes": {
    "forest": {"effect": "wash", "colours": ["#004010", "#40c000", "base"], "period": 30}
  },
  "alerts": {
    "washing": {"effect": "flash", "colours": ["#00ffff"], "period": 1, "duration": 8}
  }
}
```

The clock re-reads the file when a scene or alert command arrives and the file has changed, so there is no need to
restart it. To check a file, run the preview tool with `--list`: entries with mistakes are reported and skipped.
If the whole file can't be read at a reload, the clock keeps the last good version.

- Names use letters, digits, `-` and `_`. `off` is reserved.
- A colour is `"#rrggbb"`, or `"base"` for the colour set over MQTT or HTTP. Only scenes that name `"base"` follow it.
- A setting left out takes its default. An unknown setting is an error.
- The scene `solid` is built in, so there is always one that works.

## Alerts

An alert takes the settings of its effect, plus:

| Setting | Default | Meaning |
|---------|---------|---------|
| `duration` | required | Seconds, 0.1-3600. Not changed by `speed` |
| `in_lowpower` | `false` | Show it even in `lowpower` mode |

A new alert replaces the one playing; `off` cancels it. Shipped: `doorbell`, `warning` and `hourly_sweep`.

The clock plays `hourly_sweep` itself when the hour changes, unless the `hourly_sweep` setting is off or another
alert is playing. Change its look by defining an alert of that name. You can play it at any time.

## Effects

"Speed" marks the effects that the `speed` setting changes. Times are in seconds at speed 100.

| Effect | What it does | Colours (default) | Settings (default) | Speed |
|--------|--------------|-------------------|--------------------|-------|
| `solid` | One colour | 1 (`base`) | | |
| `pairs` | Hours, minutes, seconds | 3 (`base`, white, `base`) | | |
| `gradient` | Blend from left to right | 2-6 (`base`, pink) | | |
| `rainbow` | Drifting hues | none | `period` (30) for a full turn, `spread` (1) of the colour wheel across the tubes, `saturation` (100) | yes |
| `breathe` | Slow fade up and down | 1 (`base`) | `period` (6), `low` (0.15) level at the bottom, 0-1 | yes |
| `candle` | Each tube flickers | 1-6, shared along the tubes (warm orange) | `period` (0.12) between flickers, `depth` (0.5) 0-1 | yes |
| `wash` | Colours travelling along the tubes | 2-8 (`base`, blue) | `period` (20), `spread` (0.5) of the list visible at once | yes |
| `twinkle` | Tubes brighten and fade | 1-8: background, then what twinkles (`base`, white) | `period` (2) per twinkle, `rate` (1.5) per second, `background` (0.2) level | yes |
| `sweep` | A glow crosses once a minute, with the seconds | 1-2: glow, background (`base`) | `width` (1.5) tubes, `background` (0.15) level if only one colour | |
| `digits` | Each tube coloured by its digit | 10, for 0 to 9 | | |
| `pulse` | A tube brightens when its digit changes | 1 (`base`) | `decay` (0.8), `rest` (0.3) level | |
| `daylight` | Colour follows the time of day | in `times` | `times`: a list of `["HH:MM", colour]` | |
| `solar` | Solar surplus, below | 4: surplus, enough, importing, no data | below | |
| `flash` | On and off; each flash takes the next colour | 1-8 (red) | `period` (0.5), `duty` (0.5) share of it lit | yes |
| `sweep_once` | A glow crosses once, over the scene. Alerts only | 1 (white) | `width` (1.5) tubes | |

## The solar scene

It shows the figure sent to `solar/surplus` (watts, negative = importing):

- **Surplus below `full`:** an amber bar grows from the left, `full` / 6 per tube.
- **`full` or more:** all tubes green ("put the dishwasher on"), until it falls below `full` - `hysteresis`.
- **Importing:** a red bar grows from the left, full at `import_full`.
- **No reading for `stale_after` seconds, or none yet:** dim blue.

| Setting | Default | Meaning |
|---------|---------|---------|
| `full` | 1500 | W |
| `hysteresis` | 100 | W |
| `import_full` | 3000 | W |
| `stale_after` | 600 | seconds |
| `glow` | 0.04 | Unlit tubes' share of the LED's output, in the bar's colour |
| `fade` | 2 | Seconds to move to a new reading |
