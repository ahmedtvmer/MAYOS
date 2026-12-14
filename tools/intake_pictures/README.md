# Intake pictures (#1040)

Generates the 29 intake pictures (style A, male and female) as SVG, from a poseable figure drawn in code.

- `rig.py`: the figure (head, body, limbs as rounded shapes; male and female builds on one skeleton) and the lift, watch and bed scenes.
- `scenes.py`: every intake picture, plus a small rasteriser that writes a PNG check sheet.
- `trace.py`: traced the approved injury-pair outlines; kept for reference, not needed to build.

Run: `python -I tools/intake_pictures/scenes.py <out_dir>` writes `all.json` (one SVG body per picture, viewBox 0 0 240 180) and `all-sheet.png`.

## Into the app (#1040)

The app draws the pictures itself from a compact shape list:

    python -I tools/intake_pictures/scenes.py <out_dir>
    python -I tools/intake_pictures/to_flutter.py <out_dir>/all.json mobile/assets/intake/pictures.json

`mobile/lib/src/features/player/onboarding/intake_picture.dart` paints them and
plays the motion classes (lift, pulse, tw, arc, arc2, wave) three times, never
with reduced motion on.
