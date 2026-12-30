# LÖVE map reader

Minimal LÖVE 2D reader for an exported game world. Schema versions 1 and 2 are accepted. Schema 2 rooms may include `elevationM`, `elevationFt` and `elevationSource`. It loads rooms, directional views, exits, fast-travel modes and the posterized map. Game logic stays in the real game.

View IDs are stable, so a later cinemagraph can attach to a view. North Wind draws a still `room.png` with a looped sprite-sheet patch described in `scene.lua`; this reader keeps those view IDs easy to reuse.

`json.lua` is a small MIT decoder written for this project. LÖVE has no built-in JSON reader.

## Run on Windows

Export a world from the mapper, then from this folder:

```
love . "D:\NANAIMO MAPPER\world\exports\2026-12-30_120000"
```

Or copy the export folder to `love-loader\world` and run:

```
love .
```

Click a room marker to open it. Left and Right change the view. Click an exit in the side list to walk that path. The side panel shows the room's fast-travel mode and the current view ID.

## Check without playing

```
love . --check "D:\NANAIMO MAPPER\world\exports\2026-12-30_120000"
```
