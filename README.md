# Nanaimo grid mapper

A game-world mapper for a dark, surreal point-and-click adventure set in Nanaimo, in the vein of Dark Fall or Cosmology of Kyoto.

The mapper is an early tool. It places rooms on a local orthophoto map, records original location photos and facing directions, and later exports an engine-neutral JSON world. Game logic is written in the engine.

The basemap is the City of Nanaimo 2026 orthophotos: six sheets covering Bowen Park, the waterfront, Saysutshun (Newcastle Island), downtown and south downtown. The imagery stays on your machine. The app works offline.

The approved design is in [docs/design.md](docs/design.md).

## Requirements

- Python 3.10 or later
- [Pillow](https://python-pillow.org/)
- tkinter (included with the official Windows Python installer; on Debian/Ubuntu install `python3-tk`)
- tkinterdnd2 and pillow-heif (needed from milestone 2, for drag-and-drop and HEIC)

```
pip install -r requirements.txt
```

No GDAL, pyproj, or hosted map tiles.

## Build the tile pyramid

The tiler reads a folder of orthophoto sheets and writes a native UTM tile pyramid. Pass the orthophoto folder as an argument; the path is not hardcoded.

```
python tiler/build_tiles.py "D:\NANAIMO ORTHOPHOTO DATA" --out "D:\NANAIMO MAPPER\tiles"
```

The default build writes 16 cm/px tiles for the whole area, plus coarser overview levels. The tiler runs below normal priority and decodes one source image at a time. `--workers 2` overlaps the next decode, at the cost of more memory.

After you draw focus-area rectangles in the viewer, check the estimate first. Overlapping rectangles are counted once.

```
python tiler/build_tiles.py "D:\NANAIMO ORTHOPHOTO DATA" --out "D:\NANAIMO MAPPER\tiles" --focus-json "D:\NANAIMO MAPPER\tiles\focus-areas.json" --dry-run
```

Then run the real 8 cm/px focus build:

```
python tiler/build_tiles.py "D:\NANAIMO ORTHOPHOTO DATA" --out "D:\NANAIMO MAPPER\tiles" --focus-json "D:\NANAIMO MAPPER\tiles\focus-areas.json"
```

Full 4 cm/px tiles are optional:

```
python tiler/build_tiles.py "D:\NANAIMO ORTHOPHOTO DATA" --out "D:\NANAIMO MAPPER\tiles" --finest-cm 4
```

The tiler skips tiles that already exist, so an interrupted build can be run again.

## Open the viewer

```
python app/mapper.py "D:\NANAIMO MAPPER\tiles"
```

Drag to pan. The mouse wheel zooms around the cursor. `+` and `-` zoom around the centre. The status bar shows UTM metres and latitude/longitude. The hex grid is 100 m (328 ft) by default and can be changed. Squares are optional.

Tick **Draw focus area** and drag a rectangle. Click a rectangle, or pick it in the Focus areas list, then press Delete or **Delete selected**. **Clear all** asks for confirmation. Ctrl+Z undoes the last add, delete or clear. The list shows each rectangle's size and area. Rectangles are saved in `focus-areas.json`; the previous file is kept as `focus-areas.json.bak`.

On Linux the same commands work with local paths.

## Repository layout

```
LICENSE.txt
README.md
requirements.txt
docs/design.md
tiler/build_tiles.py
app/mapper.py
app/geo.py
app/grid.py
app/project.py
app/export.py
love-loader/
tests/
```

Original orthophotos, generated tiles, location photos and working projects stay outside this repository.

## Tests

```
python -m unittest discover -s tests -v
```

The tests build a small synthetic orthophoto set, run the tiler, and check tile placement, coordinates, the hex grid, focus-rectangle save and undo, overlapping focus areas, and `--dry-run`. The viewer test needs a display. On Linux without a desktop, run it under Xvfb:

```
xvfb-run -a python -m unittest discover -s tests -v
```

## License

MIT. Copyright (c) 2026 Jason Donnelly (leastfraction). See [LICENSE.txt](LICENSE.txt).
