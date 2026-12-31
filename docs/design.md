# Nanaimo game-world grid mapper

Agreed design for an offline Python and tkinter app that turns Nanaimo orthophotos and original location photos into a map of connected rooms for a dark, surreal point-and-click adventure.

## Contents

- [Changes from review](#changes-from-review)
- [Goal](#goal)
- [Carrying over the HTML draft](#carrying-over-the-html-draft)
- [Orthophoto data](#orthophoto-data)
- [Building the tile pyramid](#building-the-tile-pyramid)
- [Window layout](#window-layout)
- [Tools and modes](#tools-and-modes)
- [Hexagonal grid](#hexagonal-grid)
- [Project data and game export](#project-data-and-game-export)
- [LÖVE map reader](#löve-map-reader)
- [Photo names and file safety](#photo-names-and-file-safety)
- [Repository layout](#repository-layout)
- [Project folders](#project-folders)
- [Later layer: contours](#later-layer-contours)
- [Milestones](#milestones)
- [Decisions](#decisions)

## Changes from review

Jason answered all remaining questions on December 29, 2026. The design decisions are listed at the end of this page.

- Second review: limited the mapper to early map creation, using original photos with free view headings. Cinemagraphs are made later, outside the mapper.
- Second review: set the default cell size to 100 m (328 ft), adjustable per project.
- Second review: the game determines visible exits and the view on arrival from exported headings and bearings. Rooms now have three fast-travel modes, including fast travel only.
- Second review: simplified the LÖVE reader and updated the layout to match the live GitHub repository.
- First review: added drag-and-drop, hexagons with optional squares and feet shown alongside metres, paths through filler cells, conversion between filler and rooms, and posterized map export. Removed video handling and lidar.

## Goal

The mapper is an early tool, used mostly to create the map for a dark, surreal point-and-click adventure in the vein of Dark Fall or Cosmology of Kyoto. It records each room's position, room images and their facing directions, and the paths, entrances and exits between rooms. More complex game logic is written later in the game engine.

- Works offline with only the City of Nanaimo orthophotos as its basemap, on Windows now and Linux later.
- Focus areas are Bowen Park and its surroundings including the waterfront, Saysutshun (Newcastle Island), downtown and south downtown.
- Uses original photos. The game reads an exported JSON file and draws a smaller, stylized map from the same coordinates.
- Python 3.10+, tkinter/ttk, Pillow and tkinterdnd2 for drag-and-drop; pillow-heif only for iPhone HEIC (not installed in the Python 3.10.9 environment checked on your PC). No GDAL, pyproj or hosted map tiles.
- One versioned JSON project file records the world. Source photos and orthophotos stay unchanged.
- First target engine is LÖVE 2D. Defold is the next choice, and Godot is possible if the game includes 3D elements.
- Project repository: https://github.com/leastfraction/nanaimo-grid-mapper

## Carrying over the HTML draft

| HTML draft | Python app |
| --- | --- |
| Drop photos or folders; read JPEG and HEIC GPS | Drag photos or folders in from the file manager, or add them through a dialog. tkinterdnd2 is a required dependency on Windows and Linux. Pillow reads JPEG metadata and pillow-heif opens HEIC files and their previews. |
| Photos in the same cell form a location | Named rooms are independent objects. Photos are assigned to a room, whether or not they share its cell or have GPS. |
| Square grid, default 45 ft (13.7 m) | Pointy-top hexagonal grid by default, with squares as an optional setting. Store metres and always show feet alongside distances, cell sizes and nudges. |
| Occupied cells and optional empty filler neighbours | Keep both. Occupied cells come from rooms. Paths can pass through filler cells, and filler cells can always be converted to room cells and back. |
| Move a photo one cell at a time | Drag a room or a photo marker, nudge it by 1 m or one cell, or reset it to its recorded GPS position. |
| Cell inspector | Inspector for the selected room, photo or path, including paths and validation warnings. |
| Fit photos | Fit all imagery, fit all rooms, fit selected rooms, and jump to a named area. |
| Browser autosave; re-drop files after reload | Autosave a project on disk. Thumbnails are cached, so the project reopens with its previews. |
| Export game world JSON | Export rooms, directional views, fast-travel modes, paths and exit bearings, derived cells, reference images and a posterized map. |
| CARTO, Esri and OSM basemaps | Local orthophoto tiles only. |

To bring existing work across, export `game-world-grid.json` from the HTML app and import that file. The importer would create one room per occupied cell and preserve the nudged positions. The HTML default centre, 49.1977, −123.9402, is on Saysutshun. New projects open on Bowen Park at 49.1746, −123.9595.

## Orthophoto data

`D:\NANAIMO ORTHOPHOTO DATA` holds six sheets from 2026, 18 km² in total, with 26,580 contour lines. D: has 312 GB free. All six orthophoto and contour sets are unzipped.

Sheet arrangement (grid north up). The northwest and southwest 2 × 1.5 km corners of the bounding box have no imagery.

```
N 5,450,500  +------------------+------------------+
             |   No coverage    |       453A       |
N 5,449,000  +------------------+------------------+
             |       452D       |       453C       |
N 5,447,500  +------------------+------------------+
             |       552B       |       553A       |
N 5,446,000  +------------------+------------------+
             |   No coverage    |       553C       |
N 5,444,500  +------------------+------------------+
             E 429,000          E 431,000          E 433,000
```

Bowen Park centre is about E 430,066, N 5,447,309. The old HTML centre, E 431,504, N 5,449,859, is on Saysutshun.

| Sheet | Easting (m) | Northing (m) | Contour lines |
| --- | --- | --- | --- |
| 453A | 431,000–433,000 | 5,449,000–5,450,500 | 6,256 |
| 452D | 429,000–431,000 | 5,447,500–5,449,000 | 3,558 |
| 453C | 431,000–433,000 | 5,447,500–5,449,000 | 2,185 |
| 552B | 429,000–431,000 | 5,446,000–5,447,500 | 9,005 |
| 553A | 431,000–433,000 | 5,446,000–5,447,500 | 2,399 |
| 553C | 431,000–433,000 | 5,444,500–5,446,000 | 3,177 |

```
D:\NANAIMO ORTHOPHOTO DATA\
  452D.tif\  ... 553C.tif\   16 .tif + 16 .tfw per sheet (2.42 GB)
  452DSHP\   ... 553CSHP\    contour shapefile set per sheet (0.40 GB)
  Remote Sensing Downloads.csv / .json   City index; JSON has sheet polygons
```

| Extent | Value |
| --- | --- |
| UTM easting | 429,000 to 433,000 m |
| UTM northing | 5,444,500 to 5,450,500 m |
| Latitude | 49.14922 to 49.20363 °N |
| Longitude | 123.97469 to 123.91878 °W |

The bounding box is 4 × 6 km, but the northwest and southwest 2 × 1.5 km corners have no imagery. Each of the 96 sub-tiles is 12,500 × 9,375 pixels at 4 cm, covering 500 × 375 m. All inspected world files are north-up with no rotation, and the sheets meet exactly, so they can be placed side by side without reprojection. The coordinate system is NAD83(CSRS) / UTM zone 10N, EPSG:3157.

## Building the tile pyramid

A one-time script, `tiler/build_tiles.py`, cuts the sheets into one pyramid in native UTM metres. The same script can be launched from the app's File menu and runs in a background thread with progress and cancel. It only reads the source folder.

1. **Find and place the sub-tiles.** Read the folders ending in .tif and pair each TIFF with its .tfw. The world file's coordinates refer to the centre of the first pixel; subtract half a pixel to get the outer corner. Check that every image is EPSG:3157 and axis-aligned.
2. **Decode in small pieces.** Read the TIFF's internal 256 × 256 JPEG blocks using their byte offsets and shared JPEG tables, and decode each block with Pillow. Process one source image at a time and discard full-resolution data as soon as it has been reduced.
3. **Write a common grid of tiles.** Start at the fixed northwest corner E 429,000, N 5,450,500 and write `tiles/<level>/<column>/<row>.jpg`, where level 0 is 4 cm/px and each higher level doubles the pixel size. Use JPEG at quality 85, and PNG for tiles that are partly outside the imagery or crop, so those parts are transparent. Skip fully empty tiles.
4. **Build coarser levels.** Combine each group of four tiles into one at half the resolution, stopping when the whole area fits in a few tiles.
5. **Record the result.** Write `tiles.json` with the coordinate system, origin, tile size, levels, formats and coverage. Save progress so an interrupted build can resume, and allow new sheets or a higher-detail crop to be added later.

Pillow 12.3.0 on your PC opened a sub-tile, and Pillow decoded five of its internal JPEG blocks into RGB in memory. It also lists libtiff as the decoder for the whole image. Before building the full set, check a complete sub-tile for correct colours and memory use, and repeat on Linux. A full sub-tile decodes to about 352 MB, and Pillow warns that each image exceeds its default size limit; raise that limit only for these known files.

| Finest level | 256 px tile | Tiles, all levels | Disk |
| --- | ---: | ---: | ---: |
| 4 cm/px | 10.24 m | 228,882 | 3.20 GB |
| 8 cm/px | 20.48 m | 57,220 | 0.81 GB |
| 16 cm/px (overall) | 40.96 m | 14,305 | 0.20 GB |
| 32 cm/px | 81.92 m | 3,576 | 0.05 GB |

Disk figures are estimates based on the 2.42 GB of source TIFFs across all 18 km²; actual sizes depend on image content and compression. The full-resolution set is about 11.25 billion pixels. The table assumes the same finest level everywhere.

- Decided: build 16 cm/px, with all coarser levels, across the full area, then add 8 cm/px only over several user-drawn rectangles around the focus areas. If those rectangles cover half the area, the combined set is roughly 0.6 GB.
- Keep the original TIFFs. Full 4 cm detail can be generated later for selected areas without changing any room or path.
- Store the pyramid in a separate folder on D:, for example `D:\NANAIMO MAPPER\tiles`. If a later sheet extends north or west, rebuild the pyramid with a shifted origin.
- Use 256 px tiles to match the source blocks. 512 px tiles would cut the file count to about a quarter, which is worth considering if the build is done at 4 cm.

### Coordinates in the app

The app stores and draws everything in UTM easting and northing, in metres. A short transverse Mercator implementation converts photo GPS to UTM 10N and back. Its constants are the GRS80 ellipsoid, central meridian 123°W, scale factor 0.9996, false easting 500,000 m and false northing 0. Treat phone WGS 84 coordinates as equivalent to NAD83(CSRS); the difference is generally smaller than phone GPS error.

Show both UTM and latitude/longitude in the status bar and inspector. Grid north differs from true north by less than 1° here, but exit directions should still be calculated against true north. Keep the recorded compass reference along with the heading: GPSImgDirectionRef says whether the camera recorded true or magnetic north.

## Window layout

The working window keeps the map first. A top toolbar holds Select, Place room, Draw path, Measure, Info, Fit rooms, Fit imagery and Layers. The right sidebar is about 320 px, resizable, and can be hidden. Its upper half is a notebook of Rooms, Unassigned and Paths. Its lower half edits the current selection. A collapsible view strip sits under the map. The bottom bar shows the next action, the save state and the issue count. Focus rectangles live under Tools → Prepare tiles.



```
File  Edit  View  Layers  Export  Help
[Select] [Pan] [Place room] [Assign photo] [Draw path] [Measure]
Go to area [Bowen Park v]   [Fit all] [Fit rooms]   Hex grid [100 m / 328 ft]

+-----------------------------------+---------------------+
|                                   | Rooms | Unassigned  |
|        MAP CANVAS                 | Filter: Bowen Park  |
|                                   | Park entrance   r1  |
|      .------------------.         | River path      r2  |
|     /  (o)------(o)    /          |                     |
|    '--------------+---'           +---------------------+
|                   |               | INSPECTOR           |
|                  (o) ~~ ferry     | Name, area, notes   |
|                                   | Position, cell      |
|                                   | Exits, fast travel  |
+-----------------------------------+---------------------+
| VIEWS: Park entrance                                     |
| [ 01 NE ] [ 02 S ] [ 03 W ] [+ Add photos]               |
| NE · 55°                     | [Move left/right]           |
+----------------------------------------------------------+
E 430066.0  N 5447308.7 | 49.174600, -123.959500
Cell hex | Scale 100 m / 328 ft | Place room | Saved
```

- Keyboard commands for zoom, contours, delete and undo apply to the map canvas. Text fields keep their own typing, Backspace and undo. Clicking the map gives the canvas focus.
- The inspector edits the selected view by its stable view ID. Valid field edits commit on Enter, leaving the field, changing selection, Save, export and close. Escape restores the field. The save state reads Editing, Saving…, Saved or Save failed.
- Delete actions are explicit: Unassign view, Remove photo from project, Delete path, and Delete room. Deleting a room asks first and shows the view and path counts. Finishing a path selects that path alone.
- New project refuses to overwrite an existing `world.project.json` without opening it or choosing another folder. File → Exit and the window close button use the same save check.
- Drawing, snapping, filler, Info, the status bar and export all use the project grid. Changing grid type or cell size keeps room positions in metres.
- Info converts or restores a named room. Connections stay in the project and are left out of the exported paths and exits while the room is inactive.
- Middle-drag and Space-drag pan before any object hit test. A left click selects. Dragging a room or bend starts only after a small movement.
- While assigning a photo, a room under the pointer takes the click ahead of a photo marker. In Select, overlapping objects open a chooser. Paths are drawn under room markers.
- Photo-first assignment: select one or more unassigned photos, then click a highlighted room to attach them all, or use Create room here at the photo GPS. Photos without GPS are placed by clicking the map. After assignment the next unassigned photo is selected and the map stays still.
- A drop onto a room or the view strip adds every photo as a view in one undo step. A drop on bare map leaves the photos unassigned.
- Selecting a view draws its heading wedge with the room's outgoing path bearings. Drag the wedge or type an angle. The original EXIF heading and the view ID stay unchanged. The compass direction is shown beside the active thumbnail.
- Sidebar lists show the name first and the count second. The selected item stays highlighted on the map and in the list. Double-click or F frames it. IDs appear in the details line.
- A missing-heading validation issue opens that view. A blocked export opens the validation results.
- The lower sidebar swaps a small frame for the current target. A room shows name, area, travel and start status. A path shows named ends, type, direction and labels. A view shows its heading. A photo shows its own details. Info shows the cell contents. Nothing selected shows a short hint.

- Map canvas: only visible tiles are loaded, with a bounded memory cache. The grid is hidden when cells become too small to read. Layer toggles cover orthophotos, grid, rooms, photo markers, paths, headings and, later, contours.
- Room panel: searchable tree grouped by area, plus an Unassigned tab for media without a room. Photos outside the imagery are flagged there or in a problems list.
- Inspector: edits the selected room, cell, path or photo, including the room's fast-travel mode. Several selected rooms can receive the same area or fast-travel setting at once.
- Photo strip: ordered still views of the selected room, labelled by facing direction. Reorder views, rename them, set headings by typing degrees or drawing an arrow, or move photos to another room.
- Units: cell size, scale bar, path lengths and movements always show metres and feet together, for example 100 m (328 ft). Coordinates remain UTM metres and latitude/longitude.
- Areas: each room has one primary area from an editable list. Initial areas are Bowen Park, waterfront, Saysutshun (Newcastle Island), downtown and south downtown.

## Tools and modes

| Tool | Behaviour |
| --- | --- |
| Pan and zoom | Wheel zooms around the cursor; the + and − keys zoom around the centre. Space-drag or middle-drag pans in every mode. Zooming does nothing at either limit. Past the finest built level, the app enlarges the existing tiles. |
| Place room | Click the map to create an empty room, then type its name. Rooms land at the clicked point, with an optional snap to cell centre. Assign initial area from the current area filter. From the Room panel, also create a fast-travel-only room without a map position. |
| Assign photos | Drag files or folders in from the file manager, or add them through a dialog. Photos dropped onto a room are assigned to it; other drops are imported normally. Located photos appear as markers; photos without GPS stay in Unassigned. Select photos and click a room, or click empty map to create a room there. A manual click also records the location of a photo without GPS. |
| Draw path | Click a starting room or a free map point, click map points to add bends, then click a destination room, click the origin to close a loop, or press Enter or double-click to leave an open end. The path may cross any number of filler cells. Set two-way or one-way and the type: trail, street, bridge, stairs, ferry or custom. An optional chain setting starts the next path from the destination room. While drawing, Ctrl+Z and Backspace remove the last placed node. Esc cancels the unfinished path. |
| Info | Click a cell to show its ID, state, room details, paths, centre, cell size and photo positions. Click an item in the panel to select it. |
| Select and edit | Click to select rooms, photos or paths. Drag rooms and path bends; double-click a path segment to add a bend. Arrow keys nudge by 1 m, Shift + arrow moves one cell. Merge rooms, split selected views into a new room, reverse a path, or remove the selection from the project. |
| Convert cell | Use the cell inspector or right-click menu to turn a filler cell into a room, or a room into a filler cell. Both actions support undo. |
| Measure | Click successive points to read segment lengths, total distance in metres and feet, and bearing. Esc clears the measurement. |

- On import, offer to create suggested rooms by grouping photos taken near each other in place and time. Show the suggestions before applying them; nothing is grouped automatically without confirmation.
- Record original GPS, capture time (DateTimeOriginal, with offset when present) and compass heading in media metadata. Corrections are stored as east and north offsets in metres, separate from the original GPS.
- Moving a room does not rewrite its photos' capture positions. Attach a photo to only one room.
- Paths can cross filler cells. Derived filler includes unoccupied cells crossed by paths and filler neighbours of rooms; filler cells can also be added manually.
- Converting filler to a room creates a room at the cell centre. Converting a room back to filler retains that room, its photos and its paths as inactive project data, excluded from the game export, so converting it back restores everything. Other paths already crossing the cell stay unchanged.
- Ctrl+Z and Ctrl+Y undo and redo every edit, including removing a room. Removing a room detaches its paths into loose ends and moves its media to Unassigned.

Paths are explicit. Sharing a cell edge never creates a connection, because a fence or the river may block it, and a ferry connects rooms that are far apart. Exit directions default to the bearing from the room toward the first path segment; either end can have a custom entrance or exit label such as "Cross the bridge". Two rooms may have more than one path between them if the types differ.

The project stores each path's length in metres, its departure bearing at the origin and its arrival bearing at the destination. Those bearings follow the first and last segments, including bends, and are degrees clockwise from true north. A two-way path also stores the return departure and arrival bearings. The mapper does not record visible exits per view. A fast-travel-only room cannot have a walking path.

Either end of a path may be a room or a free point in metres. A path may start at a free point as well as at a room, so a sketched route can be attached later and so reversing an open path stays valid. `from` and `to` hold room IDs, or null when that end is free; `fromPoint` and `toPoint` then store the free end in metres. Loose ends and loops are allowed in the mapper. Milestone 4 validation flags them as warnings and does not block export. A loose end is drawn as a diamond. Drag a loose end onto a room to attach it. Detach start or Detach end turns an attached end back into a free point at the room. Deleting a room detaches its path ends at the room's last position, and undo restores the attachments.

While a path is being drawn, Ctrl+Z and Backspace remove the last node, one point at a time. After the path is finished, adding, moving or deleting a bend is an undo and redo step. Esc cancels an unfinished path.

The Info tool is a map mode, not a right-click action. Right-click stays free for a later context menu. Info builds a cell-to-path index once, then looks up the clicked cell. A project may name a cell in `cellNames`.

## Hexagonal grid

Use pointy-top hexagons for the whole map. They suit parks, trails and shorelines, and downtown rooms will be much sparser and mostly fast-travel destinations. Most accessible rooms throughout the world will allow fast travel. A square grid remains an optional project setting.

| Size between centres | Walking time | Trade-off |
| --- | --- | --- |
| 30 m (98 ft) | About 20 seconds | Keeps nearby park spots distinct, but can split one continuous place into many rooms. |
| 60 m (197 ft) | About 45 seconds | A middle ground between close detail and fewer, larger locations. |
| 100 m (328 ft), default | About 70 seconds | Gives rooms breathing room and makes neighbours more clearly different, but puts more rooms in the same cell. |

The default is 100 m (328 ft) between neighbouring centres. Each project can use another size, typically from 30 to 100 m (98 to 328 ft). Walking times are rough estimates.

| | Hexagon (default) | Square (optional setting) |
| --- | --- | --- |
| Neighbours | 6 neighbours, all at the same distance | 4 edge neighbours at equal distance, plus 4 diagonal ones about 41% farther |
| Exits | Six directions or the usual eight compass directions, based on actual path bearings | Natural north, south, east and west |
| Cell size | Distance between centres, equal to the width across opposite flat sides | Width and height of a cell |
| Cell ID | hex:q,r; axial coordinates q and r | sq:col,row; columns increase east, rows increase north |

- Pointy-top hexes have neighbours to the east and west. The project stores the orientation; flat-top hexes have neighbours to the north and south.
- Axial coordinates start from a fixed origin, initially E 429,000, N 5,450,500. For pointy-top cells, q increases east and r increases southwest; the third coordinate is implied by s = −q − r. A position is converted to fractional hex coordinates and rounded to the nearest cell.
- Rooms, paths, photo corrections and manually marked filler positions are stored in metres. Changing cell size, grid type, orientation or origin only recalculates cell IDs and never loses data.
- Allow several rooms in one cell, shown as separate markers, since a bridge and the path below it may overlap on the map. Start with one anchor point per room; an optional outline for larger rooms can be added later.

## Project data and game export

The project file is the source of truth. It stores stable IDs and measured positions; cell IDs are derived when displaying or exporting. Every position pair below is [easting, northing] in metres.

### Directional views

- A room can have any number of views, each with any heading from 0° to just under 360°. Each view uses one original still photo.
- Read the heading from EXIF `GPSImgDirection` or set it manually by typing degrees or drawing an arrow. A view can also have a description as its name.
- Changing a view's heading does not overwrite the compass heading recorded in the original media metadata. A view without a heading stays unset until Jason supplies one.
- Media not referenced by any room's views are unassigned. The first view is the room's representative image in the mapper and a fallback for the game.
- Photo markers are large enough to read on light and dark imagery, with a contrasting halo. Unassigned and assigned photos use different colours, the selected photo is highlighted, and a heading draws a direction wedge. Hovering a marker shows the filename and a thumbnail. Filename labels are optional.
- Views do not store exits. Export every room's exit bearings and every view's heading; the game determines which exits are visible in a view.
- On entering a room, the game opens the view closest to the player's direction of travel. The mapper only exports the headings and path bearings needed for this.
- Cinemagraphs are made later, outside the mapper, from the original photos or other photos of the same place. Keep view IDs stable so later tools or the engine can attach cinemagraphs to them. Video cut-scenes are handled in the engine.

### Fast travel

| `fast_travel` | Meaning |
| --- | --- |
| `none` | The room is not a fast-travel destination. |
| `unlock_on_visit` | A normal room on the map. The game unlocks fast travel to it on the player's first visit. |
| `fast_travel_only` | A room reached by fast travel, such as some downtown locations or shops reachable from any cell. After leaving, the game returns the player to the cell they came from. |

A fast-travel-only room needs no walking paths and no adjacent cells. It can have a map position, or its `position` can be null. Without a position, it appears in the room list, and its exported coordinates, map position and cell are null. Such a room does not occupy a cell or generate filler. Give it a position before drawing any walking path to it.

The project stores one starting room in `startRoom`. It must be a map room with a position, and it cannot be `fast_travel_only`. The game treats the start room as unlocked for fast travel from the start; it is the only location unlocked automatically. Setting a different room as the start moves the start away from the previous room. The mapper marks the start room with a distinct START marker.

### Example project file (illustrative data)

```json
{
  "_example": "Illustrative data, not a real survey",
  "format": "nanaimo-grid-mapper-project",
  "schemaVersion": 1,
  "crs": "EPSG:3157",
  "tiles": "tiles/tiles.json",
  "grid": { "type": "hex", "orientation": "pointy", "cellSizeM": 100, "originE": 429000, "originN": 5450500 },
  "startRoom": "r0001",
  "nextRoomNumber": 4,
  "areas": [
    { "id": "bowen-park", "name": "Bowen Park", "code": "bp" },
    { "id": "waterfront", "name": "Waterfront", "code": "wf" },
    { "id": "saysutshun", "name": "Saysutshun (Newcastle Island)", "code": "ni" },
    { "id": "downtown", "name": "Downtown", "code": "dt" },
    { "id": "south-downtown", "name": "South downtown", "code": "sd" }
  ],
  "rooms": [
    {
      "id": "r0001",
      "name": "Park entrance",
      "area": "bowen-park",
      "position": [430062, 5447309],
      "views": [
        { "id": "v0001", "media": "m0001", "headingDeg": 55, "headingRef": "true", "direction": "NE" },
        { "id": "v0002", "media": "m0002", "headingDeg": 225, "headingRef": "manual", "direction": "SW" }
      ],
      "notes": "",
      "fast_travel": "unlock_on_visit"
    },
    {
      "id": "r0002",
      "name": "River path",
      "area": "bowen-park",
      "position": [430092, 5447330],
      "views": [
        { "id": "v0003", "media": "m0003", "headingDeg": 235, "headingRef": "manual", "direction": "SW" }
      ],
      "notes": "",
      "fast_travel": "none"
    },
    {
      "id": "r0003",
      "name": "Downtown shop",
      "area": "downtown",
      "position": null,
      "views": [
        { "id": "v0004", "media": "m0004", "headingDeg": 0, "headingRef": "manual", "direction": "N" }
      ],
      "notes": "",
      "fast_travel": "fast_travel_only"
    }
  ],
  "media": [
    {
      "id": "m0001",
      "type": "photo",
      "source": "media/originals/IMG_4102.HEIC",
      "label": "Toward the river path",
      "gps": { "lat": 49.174603, "lng": -123.959553 },
      "capturePosition": [430062, 5447309],
      "correctionM": [0, 0],
      "headingDeg": 55,
      "headingRef": "true",
      "takenAt": "2026-12-20T13:42:10-08:00"
    },
    {
      "id": "m0002",
      "type": "photo",
      "source": "media/originals/IMG_4103.jpg",
      "label": "Toward the street",
      "gps": null,
      "capturePosition": null,
      "correctionM": [0, 0],
      "headingDeg": null,
      "headingRef": null,
      "takenAt": null
    },
    {
      "id": "m0003",
      "type": "photo",
      "source": "media/originals/scan_0007.jpg",
      "label": "Main view",
      "gps": null,
      "capturePosition": null,
      "correctionM": [0, 0],
      "headingDeg": 235,
      "headingRef": "manual",
      "takenAt": null
    },
    {
      "id": "m0004",
      "type": "photo",
      "source": "media/originals/IMG_4208.jpg",
      "label": "Shop interior",
      "gps": null,
      "capturePosition": null,
      "correctionM": [0, 0],
      "headingDeg": null,
      "headingRef": null,
      "takenAt": null
    }
  ],
  "paths": [
    {
      "id": "p0001",
      "from": "r0001",
      "to": "r0002",
      "fromPoint": null,
      "toPoint": null,
      "bidirectional": true,
      "type": "trail",
      "bends": [
        [430078, 5447316]
      ],
      "exitLabel": null,
      "returnLabel": null,
      "locked": false,
      "lengthM": 128.4,
      "departureBearingDeg": 65.7,
      "arrivalBearingDeg": 44.3,
      "returnDepartureBearingDeg": 224.3,
      "returnArrivalBearingDeg": 245.7
    }
  ],
  "filler": [
    { "position": [430062, 5447209] }
  ],
  "inactiveRooms": []
}
```

### Example game export (illustrative data)

```json
{
  "_example": "Illustrative data, not a real survey",
  "format": "nanaimo-game-world",
  "schemaVersion": 1,
  "crs": "EPSG:3157",
  "attribution": "Orthophotography: City of Nanaimo, 2026",
  "startRoom": "r0001",
  "extent": [429000, 5444500, 433000, 5450500],
  "grid": { "type": "hex", "orientation": "pointy", "cellSizeM": 100, "originE": 429000, "originN": 5450500 },
  "mapImage": { "file": "map-posterized.png", "referenceFile": "map-reference.png", "annotatedFile": "map-annotated.png", "width": 1200, "height": 1800 },
  "rooms": [
    {
      "id": "r0001",
      "name": "Park entrance",
      "area": "bowen-park",
      "position": [430062, 5447309],
      "latLng": [49.174603, -123.959553],
      "map": [0.2655, 0.531833],
      "cell": "hex:-8,37",
      "views": [
        { "id": "v0001", "file": "media/bp_r0001_01.jpg", "type": "photo", "label": "Toward the river path", "headingDeg": 55, "direction": "NE" },
        { "id": "v0002", "file": "media/bp_r0001_02.jpg", "type": "photo", "label": "Toward the street", "headingDeg": 225, "direction": "SW" }
      ],
      "exits": [
        { "path": "p0001", "to": "r0002", "bearingDeg": 65.7, "arrivalBearingDeg": 44.3, "direction": "NE", "label": "NE" }
      ],
      "fast_travel": "unlock_on_visit"
    },
    {
      "id": "r0002",
      "name": "River path",
      "area": "bowen-park",
      "position": [430092, 5447330],
      "latLng": [49.174795, -123.959145],
      "map": [0.273, 0.528333],
      "cell": "hex:-7,36",
      "views": [
        { "id": "v0003", "file": "media/bp_r0002_01.jpg", "type": "photo", "label": "Back to the entrance", "headingDeg": 235, "direction": "SW" }
      ],
      "exits": [
        { "path": "p0001", "to": "r0001", "bearingDeg": 224.3, "arrivalBearingDeg": 245.7, "direction": "SW", "label": "SW" }
      ],
      "fast_travel": "none"
    },
    {
      "id": "r0003",
      "name": "Downtown shop",
      "area": "downtown",
      "position": null,
      "latLng": null,
      "map": null,
      "cell": null,
      "views": [
        { "id": "v0004", "file": "media/dt_r0003_01.jpg", "type": "photo", "label": "Shop interior", "headingDeg": 0, "direction": "N" }
      ],
      "exits": [],
      "fast_travel": "fast_travel_only"
    }
  ],
  "paths": [
    {
      "id": "p0001",
      "from": "r0001",
      "to": "r0002",
      "bidirectional": true,
      "type": "trail",
      "locked": false,
      "points": [
        [430062, 5447309],
        [430078, 5447316],
        [430092, 5447330]
      ],
      "mapPoints": [
        [0.2655, 0.531833],
        [0.2695, 0.530667],
        [0.273, 0.528333]
      ],
      "lengthM": 37.3
    }
  ],
  "fillerCells": ["hex:-9,37", "hex:-8,38", "hex:-6,36"]
}
```

- Exported view `headingDeg` and exit bearings are degrees clockwise from true north. The project keeps the original compass reference; the export converts headings to true north so the game can compare them with bearings.
- An exit's `bearingDeg` follows the first path segment leaving the room. Its `arrivalBearingDeg` follows the last path segment entering the destination.
- Two-way paths remain one path record and produce an exit in both rooms. A one-way path produces an exit only in its starting room.
- The filler list in this example is shortened. A real export includes unoccupied neighbours of positioned rooms when filler is enabled, cells crossed by paths, and manually added filler, without duplicating occupied cells.
- The game treats `startRoom` as unlocked for fast travel from the start. No other room is unlocked automatically.
- The export is engine-neutral JSON, with image formats chosen for LÖVE 2D first. Defold or Godot can read the same data.
- Game map coordinates run from 0 to 1 across the exported extent, with x to the east and y downward. The game can multiply them by its own map size.
- Export a downscaled reference image, about 1,800 px on its long side, plus an annotated copy showing rooms, paths and grid.
- Produce a posterized map as part of every game export. It is the starting image for the stylized game map, with adjustable colour reduction and no room or path annotations baked in.
- Keep all three map images the same size and aligned to the same extent, so a later hand-edited version of the posterized map can replace it without moving rooms or paths.
- LÖVE cannot open HEIC directly, so a LÖVE export converts HEIC photos to JPEG. Conversion remains optional for other engines, and the export records the resulting filenames.
- Leave capture timestamps and original filenames out of the game export. Include the City of Nanaimo credit, and check the City's terms before distributing orthophoto-derived images with the game.
- Export to a new dated folder after writing all files to a temporary folder, so a failed export doesn't leave a half-written set.

## LÖVE map reader

Put a minimal LÖVE reader in `love-loader/`. It reads the exported map data and leaves game behaviour to the engine.

- Read `game-world.json` with a bundled Lua JSON decoder, since LÖVE has no built-in JSON reader. The decoder in `love-loader/json.lua` is MIT, written for this project. Check that `schemaVersion` is supported. The example reader accepts the export folder as an argument so it can open a folder outside the LÖVE source directory.
- Return the map data together with lookup tables for rooms, views and paths by ID, preserving view headings, exit bearings and each room's `fast_travel` mode.
- Resolve relative, forward-slash paths to exported photos and map images.
- Convert normalized map coordinates to a displayed map size.

## Photo names and file safety

Export name: area code, room ID and view number. For example, `bp_r0001_01.jpg`, `bp_r0001_02.jpg`, `ni_r0014_01.heic`. Areas use bp (Bowen Park), wf (waterfront), ni (Saysutshun, Newcastle Island), dt (downtown) and sd (south downtown).

- Room numbers are unique across the whole project and never reused. Renaming or moving a room never changes its ID. View IDs are also unique and never change, even when views are reordered.
- Use lowercase ASCII and keep the file extension, lowercased. The area prefix may change on a later export if a room moves to another area; the room ID stays the same.
- Assigning a photo changes only the project file. Renaming happens at export and copies files into the export folder with the new names.
- An optional separate command can rename files inside the project's own media folder. It shows a preview, refuses to overwrite existing files, writes a CSV log of old and new names, and supports undo.
- Removing a photo or room from the project removes only the reference. Any request to delete an actual file sends it to the Windows Recycle Bin or the Linux desktop trash, after confirmation. If no trash is available, stop instead of deleting permanently.
- Autosave by writing a temporary file and replacing the project file. Keep rotating backups, and offer Relink for media whose folder has moved.

## Repository layout

The project is kept in https://github.com/leastfraction/nanaimo-grid-mapper. This public repository uses the `main` branch and currently contains only `LICENSE.txt`, under the MIT license. Keep that file as it is; everything else below is still to be added.

```
nanaimo-grid-mapper/
  LICENSE.txt             existing; MIT, Jason Donnelly (leastfraction)
  README.md
  requirements.txt        Pillow, tkinterdnd2, pillow-heif
  .gitignore              exclude imagery, tiles, photos and exports
  docs/
    design.md             this design
  tiler/
    build_tiles.py
  app/
    mapper.py             tkinter app
    geo.py, grid.py, project.py, paths.py, export.py, validate.py
  love-loader/            minimal LÖVE map reader and a small sample world
  tests/
```

The repository holds the code, documentation and small sample data. Original orthophotos, generated tiles, location photos and working projects stay in separate local folders, outside this public repository.

## Project folders

```
D:\NANAIMO MAPPER\            suggested working folder
  tiles\
    tiles.json
    1\  2\  ... <level>\<column>\<row>.jpg or .png
  world\
    world.project.json
    media\
      originals\             optional copies of imported photos
    backups\
    cache\
      thumbnails\
    logs\
      rename-log.csv
    exports\
      2026-12-29_1400\
        game-world.json
        media\
        map-reference.png
        map-annotated.png
        map-posterized.png
```

Imported media can stay where they are or be copied into `media/originals`; importing never moves them. Store paths inside the project with forward slashes, relative to the project file where the file is on the same drive. Keep machine-specific locations, such as the orthophoto folder, in a local settings file so the project still opens after copying it to Linux. Use lowercase names throughout to avoid case-sensitivity problems on Linux.

## Contours and elevation

Implemented in milestone 5. Path climb and grade are not part of this milestone.

- Contour overlay: `tiler/build_contours.py` reads PolylineZ shapefiles from each `<sheet>SHP` folder and writes a simplified cache. Source shapefiles are not modified. The viewer loads the cache on a worker thread. The overlay is off by default, toggled from the View menu or the C key, and the choice is saved in the project's view settings. The interval can be 0.5, 1, 2, 5 or 10 m. Index contours every 5 m, or every 10 m when the interval is 10 m, are drawn heavier, with elevation labels at close zoom. Depressions, when the shapefile marks them, are dashed.
- The status bar shows elevation under the cursor when a contour cache is loaded. The Info tool shows elevation at the clicked cell centre.
- Room elevation: each exported room has `elevationM`, `elevationFt` and `elevationSource` (`contours` or `manual`). Contour elevation is interpolated from the nearest contours on either side of the room anchor. A manual override is available in the room panel. Rooms outside contour coverage export null and get a validation warning. Fast-travel-only rooms without a position are exempt.
- The 552B contour file records heights in metres relative to CGVD28. Phone GPS altitude is often less reliable, so keep it separate.
- Lidar/LAZ is out of scope; a 3D overworld map could revisit it much later.

## Milestones

| Stage | Deliverable | Done when |
| --- | --- | --- |
| M1: Tiler and viewer | Preprocessing script, coordinate conversion, pan and zoom, area shortcuts, both grid types | Bowen Park and Saysutshun display as one map without visible gaps or seams; cursor coordinates agree with known locations; the viewer runs on Windows and Linux. |
| M2: Rooms and photos | Project save and autosave, dialog and drag-and-drop import of JPEG/HEIC, place rooms, convert filler cells, assign directional still views, fast-travel modes, areas, undo, import from HTML export | A set of photos, including some without GPS, can be dropped in, arranged into directional room views, closed and reopened unchanged. |
| M3: Paths | Draw and edit paths, including through filler cells; one-way and two-way, path types, bends, exit labels, measure tool, open ends, loops, and the Info tool | A ferry path between the waterfront and Saysutshun and a one-way trail save and reload correctly. Implemented: each path stores length and true-north departure and arrival bearings from the first and last segments, including bends. Loose ends and loops are allowed here and become M4 warnings. |
| M4: Export and validation | Game JSON, renamed media copies, reference and posterized images, validation panel, example LÖVE loader | The LÖVE reader loads the exported rooms, directional views, exits, fast-travel modes and posterized map; clicking a validation warning selects the affected room, photo or path. Implemented: export writes a dated folder, renamed photo copies, a rename log, and the three map images. Loose ends and loops are warnings. |
| M5: Contours and elevation | Toggleable contour overlay and room ground elevation in the export | Implemented: contour cache, overlay, cursor and Info elevation, and exported `elevationM` / `elevationFt` with a contours or manual source. Path climb and grade were not included. |

Validation errors block export: broken references, duplicate IDs, no starting room, a starting room that has been converted to filler, and a room without a position unless it is fast-travel only. Warnings allow export after review: rooms unreachable by walking paths from the starting room, rooms from which the player cannot return because of one-way paths, rooms with no views or photos, missing media files, unassigned photos, views without a heading, positioned rooms outside the imagery, duplicate room names, a fast-travel-only room with a walking path, and paths with a loose end or a loop. Fast-travel-only rooms do not warn about missing walking paths; they are listed as info because they are reached by fast travel. Clicking a validation item selects the room, photo or path it concerns.

## Decisions

### Decided

| Topic | Decision |
| --- | --- |
| Grid | Pointy-top hexagons for the whole map, switchable at any time; squares remain optional. Show feet alongside metres. |
| Cell size | 100 m (328 ft) between centres by default, adjustable per project. The working range is typically 30–100 m. |
| Downtown and fast travel | Downtown rooms are sparse and mainly fast-travel locations. Each room uses one of three modes: `none`, `unlock_on_visit` or `fast_travel_only`. Fast travel unlocks on the first visit. |
| Filler cells | Paths can pass through filler cells. Convert filler cells to room cells and back at any time. |
| Photo import | Drag-and-drop with tkinterdnd2, alongside the file and folder dialog. |
| Tile detail | 16 cm/px everywhere, 8 cm/px in focus areas, full 4 cm only on request. |
| Focus-area crops | Draw the rectangles in the app during M1, after seeing a coarse overview. |
| Photo names | bp_r0001_01.jpg: area, room ID, view number. |
| Rooms and cells | Several rooms may share a cell. Each room starts with one anchor point. |
| Room views | Any number of views per room, with free headings, using original photos. |
| Visible exits | The game derives visible exits from view headings and exit bearings. |
| View on arrival | The game opens the view closest to the player's direction of travel. |
| Cinemagraphs | Made later, outside the mapper, from the original photos or other photos of the same place. Cut-scene video is handled in the engine. |
| Game map artwork | Posterization is part of producing the game maps, and posterized export is a planned feature. |
| Copying imported photos | Offer copying by default, so the project folder is self-contained. |
| Game engine | Orient the engine-neutral export to LÖVE 2D for now and provide a minimal map reader. Defold is next; Godot is possible for 3D. |
| Terrain | Contours remain an optional later layer. Lidar is out of scope. |
| Scope | The mapper is used early and mainly records room positions and images, facing directions, paths, entrances and exits. Game logic is written later in the engine. |
| Repository | https://github.com/leastfraction/nanaimo-grid-mapper, under the MIT license. |

All design questions from the two reviews are settled.
