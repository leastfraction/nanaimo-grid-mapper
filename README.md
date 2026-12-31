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

## Build the contour cache

Contour shapefiles stay in the orthophoto folders. Build a cache once; the viewer reads the cache, not the shapefiles.

```
python tiler/build_contours.py "D:\NANAIMO ORTHOPHOTO DATA" --out "D:\NANAIMO MAPPER\contours"
```

The script reads every `<sheet>SHP` folder that is present. It does not modify the source shapefiles.

## Open the viewer

```
python app/mapper.py "D:\NANAIMO MAPPER\tiles"
```

Drag to pan. The mouse wheel zooms around the cursor. `+` and `-` zoom around the centre. The status bar shows UTM metres and latitude/longitude. The hex grid is 100 m (328 ft) by default and can be changed. Squares are optional.

## Rooms and photos

Create a project folder, then open the viewer on the tile pyramid and the project:

```
python app/mapper.py "D:\NANAIMO MAPPER\tiles" --project "D:\NANAIMO MAPPER\world\world.project.json" --contours "D:\NANAIMO MAPPER\contours"
```

Or use **File → New project** and choose `D:\NANAIMO MAPPER\world`.

Import JPEG or HEIC photos with **File → Import photos**, or drop files and folders onto the map. By default the app copies photos into `media/originals` and leaves the originals where they are. It never moves, renames or deletes the source files.

Photos with GPS appear as markers. Photos without GPS stay in **Unassigned**. Choose **Assign photo**, select a photo, then click a room or click the map to create a room there. A click on the map also records a position for a photo that had no GPS.

**Place room** creates an empty room. **Convert cell** turns a filler cell into a room, or a room back into filler. The inspector edits the room name, area, fast-travel mode and the selected view heading. View IDs stay the same when headings change.

Photo markers are large circles with a halo. Blue means unassigned, orange means assigned, and the selected photo has a yellow outline. A wedge shows the compass heading. Hover a marker to see the filename and a thumbnail. Click a marker to select that photo. Tick **Photo filename labels** to show names beside the markers.

Select a map room and click **Set as starting room**. Only one room is the start, and it cannot be fast-travel only. Moving the start to another room asks for confirmation. The start room is marked START on the map. The game treats that room as unlocked for fast travel from the beginning.

## Paths

The left panel scrolls when the window is short. Choose **Draw path**. Click a starting room, or click empty map to start at a free point. Click the map to add bends. Click a destination room to finish there, click the origin to close a loop, or press Enter or double-click to leave an open end. The path may cross filler cells. Tick **Two-way path** for a path that can be walked in both directions, or clear it for a one-way path. Set the type to trail, street, bridge, stairs, ferry or a custom name. **Chain paths** starts the next path from the destination room.

While a path is being drawn, Ctrl+Z and Backspace remove the last placed node. Esc cancels the unfinished path. After the path is finished, adding, moving or deleting a bend can be undone and redone.

Click a path line, or pick it in the path list, to select it. The inspector edits the type, direction and exit labels. **Apply** saves those changes. **Reverse path** swaps the ends. **Detach start** and **Detach end** turn an attached end into a free point. Drag a loose end onto a room to attach it. Drag a bend to move it. Double-click a path to add a bend. Select a bend and press Delete to remove that bend. Delete removes the selected path. One-way paths show an arrow. Loose ends are diamonds. Each type has its own line style, and the selected path is highlighted.

A fast-travel-only room cannot have a walking path. Removing a room detaches its paths at the room's last position. Ctrl+Z restores the room and the attachments.

**Measure** clicks successive points and shows each segment, the total in metres and feet, and the bearing of the last segment. Esc clears the measurement.

**Info** is a tool mode. Click a cell to see its ID, whether it is empty, filler or a room, the room details, paths through or ending in the cell, the cell centre, the cell size, and photo positions in that cell. Click a room, path or photo in the panel to select it.

The project saves itself shortly after each edit. **File → Save project** saves immediately. Backups are kept in `backups`. **File → Import HTML export** reads the old `game-world-grid.json` file and creates one room per occupied cell.

Ctrl+Z and Ctrl+Y undo and redo project edits. Removing a room detaches its paths and moves its photos to Unassigned. Removing a photo only removes it from the project.

Tick **Draw focus area** and drag a rectangle. Click a rectangle, or pick it in the Focus areas list, then press Delete or **Delete selected**. **Clear all** asks for confirmation. Ctrl+Z undoes the last add, delete or clear. The list shows each rectangle's size and area. Rectangles are saved in `focus-areas.json`; the previous file is kept as `focus-areas.json.bak`.

## Contours

Contours are off by default. Turn them on with **View → Show contours** or the C key. Choose the interval from **View → Contour interval**. The status bar shows elevation under the cursor when the cache is loaded. The Info tool shows elevation at the cell centre.

A room can take a manual elevation in the inspector. Leave the field blank to use the contour estimate. The export stores `elevationM`, `elevationFt` and `elevationSource`.

## Export and validation

Click **Validate** to list errors, warnings and info. Click an item to select the room, photo or path it concerns. Errors block export. Warnings do not.

**File → Export game world** opens the posterize preview. Set the number of colours and the optional blur, then export. The mapper writes a new dated folder under `world\exports`:

```
game-world.json
rename-log.csv
media\
map-reference.png
map-annotated.png
map-posterized.png
```

Photo copies are renamed like `bp_r0001_01.jpg`. The rename log records each original path and the exported name. Original photos are not renamed, moved or deleted. HEIC views are converted to JPEG for LÖVE.

The reference and annotated maps are about 1,800 px on the long side. The posterized map uses the same size and extent, with no room or path marks baked in.

## LÖVE loader

After exporting, run the example reader. LÖVE is the same runtime used by North Wind.

```
love love-loader "D:\NANAIMO MAPPER\world\exports\2026-12-30_120000"
```

Click a room marker to open it. Left and Right change the view. Click an exit in the side list to walk that path. The side panel shows the fast-travel mode and the stable view ID.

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
app/paths.py
app/export.py
app/validate.py
app/contours.py
tiler/build_contours.py
love-loader/
tests/
```

Original orthophotos, generated tiles, location photos and working projects stay outside this repository.

## Tests

```
python -m unittest discover -s tests -v
```

The tests build a small synthetic orthophoto set, run the tiler, and check tile placement, coordinates, the hex grid, focus-rectangle save and undo, overlapping focus areas, and `--dry-run`. They also check project save and load, EXIF GPS and heading on generated JPEGs, HEIC when pillow-heif is installed, HTML import, assigning photos into room views, path bearings and length, one-way and two-way paths, open and loop paths, attaching and detaching loose ends, path-node undo, the cell lookup used by Info, the export schema, renamed-copy safety, validation rules, posterize output, contour cache building, elevation interpolation, and manual elevation override. Review regressions cover typing in a name field, the selected view heading, save without Apply, the new-project overwrite guard, one project grid, and export after a room is converted to filler.

Keyboard commands for zoom, delete and contours apply when the map has focus. Type normally in name and heading fields. Save commits the field you are editing.

The window opens at 1280 × 800 with the map in the centre and a resizable sidebar on the right. Use Fit rooms or Fit imagery from the toolbar. Focus-area drawing is under Tools → Prepare tiles. The mapper remembers the last tile folder, project, centre and zoom.

Select unassigned photos and click a room to attach them, or use Create room here when the photo has GPS. Drop photos onto a room or the view strip to add them as views. Select a thumbnail to edit its heading by dragging the wedge or typing an angle. The viewer tests need a display. On Linux without a desktop, run them under Xvfb:

```
xvfb-run -a python -m unittest discover -s tests -v
```

## License

MIT. Copyright (c) 2026 Jason Donnelly (leastfraction). See [LICENSE.txt](LICENSE.txt).
