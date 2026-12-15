# Winterfall

A cozy snowy pine forest at night, drawn entirely in coloured text. Includes a crackling fire, a sleeping cat, a cabin with a smoking chimney, fireflies, drifting fog and falling snow.

![Winterfall screenshot](images/screenshot.png)

## Install

Requires Python 3.8+.

```bash
pip install -r requirements.txt
```

## Run

```bash
python winterfall.py
```

Save a single frame as an image instead:

```bash
python winterfall.py --snapshot out.png --time 10 [--help-screen]
```

## Controls

| Key | Action |
| --- | --- |
| Left / Right | wind - / + |
| Up / Down | snow + / - |
| `[` / `]` | fire - / + |
| `,` / `.` | fireflies - / + |
| `-` / `=` | speed - / + |
| G | toggle fire glow |
| M | toggle moon |
| Space | pause |
| R | generate a new forest |
| H | help |
| Esc | quit |
