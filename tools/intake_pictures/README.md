# Intake pictures (#1040)

Generates the 29 intake pictures (style A, male and female) as SVG, from a poseable figure drawn in code.

- `rig.py`: the figure (head, body, limbs as rounded shapes; male and female builds on one skeleton) and the lift, watch and bed scenes.
- `scenes.py`: every intake picture, plus a small rasteriser that writes a PNG check sheet.
- `trace.py`: traced the approved injury-pair outlines; kept for reference, not needed to build.

Run: `python -I tools/intake_pictures/scenes.py <out_dir>` writes `all.json` (one SVG body per picture, viewBox 0 0 240 180) and `all-sheet.png`.
