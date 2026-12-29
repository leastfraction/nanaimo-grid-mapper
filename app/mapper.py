# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Milestone 1 map viewer: orthophoto tiles, pan, zoom and grid overlay."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tkinter as tk
from collections import OrderedDict
from tkinter import filedialog, ttk

from PIL import Image, ImageTk

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.geo import (
    ORIGIN_E,
    ORIGIN_N,
    format_metres_feet,
    latlon_to_utm,
    utm_to_latlon,
)
from app.grid import (
    DEFAULT_CELL_SIZE_M,
    hex_corners,
    point_to_hex,
    square_cell,
    square_corners,
)

TILE_CACHE_LIMIT = 256
BACKGROUND = "#2b3036"
GRID_COLOUR = "#f0d080"
FOCUS_COLOUR = "#4dd2ff"

AREAS = {
    "Bowen Park": (430066.0, 5447309.0),
    "Saysutshun (Newcastle Island)": (431504.0, 5449859.0),
    "Waterfront": (431200.0, 5448200.0),
    "Downtown": (432200.0, 5447800.0),
    "South downtown": (432200.0, 5446500.0),
}


class TilePyramid:
    def __init__(self, folder: str):
        self.folder = os.path.abspath(folder)
        meta_path = os.path.join(self.folder, "tiles.json")
        if not os.path.isfile(meta_path):
            raise FileNotFoundError(f"No tiles.json in {self.folder}")
        with open(meta_path, "r", encoding="utf-8") as handle:
            self.meta = json.load(handle)
        self.origin_e = float(self.meta["originE"])
        self.origin_n = float(self.meta["originN"])
        self.tile_size = int(self.meta["tileSize"])
        self.extent = [float(v) for v in self.meta["extent"]]
        self.levels = {
            int(level): info for level, info in self.meta.get("levels", {}).items()
        }
        if not self.levels:
            raise ValueError("tiles.json has no levels.")
        self._cache: OrderedDict[tuple[int, int, int], Image.Image] = OrderedDict()

    def level_mpp(self, level: int) -> float:
        return float(self.levels[level]["metresPerPixel"])

    def best_level(self, metres_per_pixel: float) -> int:
        # Use the built level whose pixel size is closest to the screen scale.
        # Past the finest built level, enlarge those tiles.
        best = None
        best_diff = None
        for level in self.levels:
            diff = abs(math.log(self.level_mpp(level) / metres_per_pixel))
            if best is None or diff < best_diff:
                best = level
                best_diff = diff
        return best

    def tile_image(self, level: int, col: int, row: int) -> Image.Image | None:
        key = (level, col, row)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached
        path = None
        for ext in ("jpg", "png"):
            candidate = os.path.join(self.folder, str(level), str(col), f"{row}.{ext}")
            if os.path.isfile(candidate):
                path = candidate
                break
        if path is None:
            return None
        with Image.open(path) as image:
            loaded = image.convert("RGBA")
        self._cache[key] = loaded
        if len(self._cache) > TILE_CACHE_LIMIT:
            self._cache.popitem(last=False)
        return loaded


class MapperApp:
    def __init__(self, root: tk.Tk, tiles_folder: str | None = None):
        self.root = root
        self.root.title("Nanaimo grid mapper")
        self.root.geometry("1200x800")
        self.pyramid: TilePyramid | None = None
        self.center_e = ORIGIN_E + 2000.0
        self.center_n = ORIGIN_N - 3000.0
        self.metres_per_pixel = 8.0
        self.drag_start = None
        self.grid_visible = tk.BooleanVar(value=True)
        self.grid_type = tk.StringVar(value="hex")
        self.cell_size = tk.DoubleVar(value=DEFAULT_CELL_SIZE_M)
        self.focus_mode = tk.BooleanVar(value=False)
        self.focus_rects: list[tuple[float, float, float, float]] = []
        self.focus_drag = None
        self._photo_refs: list[ImageTk.PhotoImage] = []
        self._redraw_job = None

        self._build_ui()
        if tiles_folder:
            self.open_tiles(tiles_folder)

    def _build_ui(self) -> None:
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Open tile folder…", command=self.choose_tiles)
        file_menu.add_command(label="Save focus rectangles", command=self.save_focus_rects)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.destroy)
        menubar.add_cascade(label="File", menu=file_menu)
        view_menu = tk.Menu(menubar, tearoff=0)
        view_menu.add_command(label="Fit all imagery", command=self.fit_all)
        view_menu.add_checkbutton(label="Show grid", variable=self.grid_visible, command=self.redraw)
        menubar.add_cascade(label="View", menu=view_menu)
        self.root.config(menu=menubar)

        toolbar = ttk.Frame(self.root, padding=4)
        toolbar.pack(side=tk.TOP, fill=tk.X)
        ttk.Button(toolbar, text="−", width=3, command=lambda: self.zoom_at_centre(1.25)).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="+", width=3, command=lambda: self.zoom_at_centre(0.8)).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Button(toolbar, text="Fit all", command=self.fit_all).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(toolbar, text="Go to area").pack(side=tk.LEFT)
        self.area_choice = ttk.Combobox(toolbar, values=list(AREAS), state="readonly", width=28)
        self.area_choice.set("Bowen Park")
        self.area_choice.pack(side=tk.LEFT, padx=4)
        self.area_choice.bind("<<ComboboxSelected>>", self.goto_area)
        ttk.Checkbutton(toolbar, text="Grid", variable=self.grid_visible, command=self.redraw).pack(side=tk.LEFT, padx=(8, 2))
        ttk.Radiobutton(toolbar, text="Hex", variable=self.grid_type, value="hex", command=self.redraw).pack(side=tk.LEFT)
        ttk.Radiobutton(toolbar, text="Squares", variable=self.grid_type, value="square", command=self.redraw).pack(side=tk.LEFT)
        ttk.Label(toolbar, text="Cell").pack(side=tk.LEFT, padx=(8, 2))
        self.cell_spin = ttk.Spinbox(
            toolbar, from_=10, to=500, increment=5, textvariable=self.cell_size, width=6, command=self.redraw
        )
        self.cell_spin.pack(side=tk.LEFT)
        self.cell_spin.bind("<Return>", lambda _e: self.redraw())
        self.cell_label = ttk.Label(toolbar, text=format_metres_feet(DEFAULT_CELL_SIZE_M))
        self.cell_label.pack(side=tk.LEFT, padx=6)
        ttk.Checkbutton(
            toolbar, text="Draw focus area", variable=self.focus_mode
        ).pack(side=tk.LEFT, padx=(8, 0))

        self.canvas = tk.Canvas(self.root, background=BACKGROUND, highlightthickness=0, cursor="fleur")
        self.canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.status = ttk.Label(self.root, anchor=tk.W, padding=(8, 3))
        self.status.pack(side=tk.BOTTOM, fill=tk.X)

        self.canvas.bind("<Configure>", lambda _e: self.schedule_redraw())
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<ButtonPress-2>", self.on_press)
        self.canvas.bind("<B2-Motion>", self.on_drag)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<MouseWheel>", self.on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self.on_wheel_linux(e, 0.8))
        self.canvas.bind("<Button-5>", lambda e: self.on_wheel_linux(e, 1.25))
        self.root.bind("<plus>", lambda _e: self.zoom_at_centre(0.8))
        self.root.bind("<equal>", lambda _e: self.zoom_at_centre(0.8))
        self.root.bind("<minus>", lambda _e: self.zoom_at_centre(1.25))
        self.root.bind("<KP_Add>", lambda _e: self.zoom_at_centre(0.8))
        self.root.bind("<KP_Subtract>", lambda _e: self.zoom_at_centre(1.25))

    def choose_tiles(self) -> None:
        folder = filedialog.askdirectory(title="Open tile pyramid folder")
        if folder:
            self.open_tiles(folder)

    def open_tiles(self, folder: str) -> None:
        self.pyramid = TilePyramid(folder)
        focus_path = os.path.join(self.pyramid.folder, "focus-areas.json")
        self.focus_rects = []
        if os.path.isfile(focus_path):
            with open(focus_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            for item in data.get("rectangles", []):
                self.focus_rects.append(
                    (float(item["minE"]), float(item["minN"]), float(item["maxE"]), float(item["maxN"]))
                )
        self.fit_all()

    def fit_all(self) -> None:
        if not self.pyramid:
            return
        min_e, min_n, max_e, max_n = self.pyramid.extent
        self.center_e = (min_e + max_e) / 2.0
        self.center_n = (min_n + max_n) / 2.0
        width = max(self.canvas.winfo_width(), 100)
        height = max(self.canvas.winfo_height(), 100)
        self.metres_per_pixel = max((max_e - min_e) / width, (max_n - min_n) / height) * 1.05
        self.clamp_zoom()
        self.redraw()

    def goto_area(self, _event=None) -> None:
        name = self.area_choice.get()
        if name not in AREAS:
            return
        self.center_e, self.center_n = AREAS[name]
        if self.metres_per_pixel > 2.0:
            self.metres_per_pixel = 1.0
        self.redraw()

    def clamp_zoom(self) -> None:
        if not self.pyramid:
            return
        finest = min(self.pyramid.levels)
        coarsest = max(self.pyramid.levels)
        min_mpp = self.pyramid.level_mpp(finest) / 8.0
        max_mpp = self.pyramid.level_mpp(coarsest) * 4.0
        self.metres_per_pixel = min(max(self.metres_per_pixel, min_mpp), max_mpp)

    def screen_to_world(self, x: float, y: float) -> tuple[float, float]:
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        easting = self.center_e + (x - width / 2.0) * self.metres_per_pixel
        northing = self.center_n - (y - height / 2.0) * self.metres_per_pixel
        return easting, northing

    def world_to_screen(self, easting: float, northing: float) -> tuple[float, float]:
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        x = width / 2.0 + (easting - self.center_e) / self.metres_per_pixel
        y = height / 2.0 - (northing - self.center_n) / self.metres_per_pixel
        return x, y

    def zoom_at(self, x: float, y: float, factor: float) -> None:
        before = self.screen_to_world(x, y)
        self.metres_per_pixel *= factor
        self.clamp_zoom()
        after = self.screen_to_world(x, y)
        self.center_e += before[0] - after[0]
        self.center_n += before[1] - after[1]
        self.redraw()

    def zoom_at_centre(self, factor: float) -> None:
        self.zoom_at(self.canvas.winfo_width() / 2.0, self.canvas.winfo_height() / 2.0, factor)

    def on_wheel(self, event) -> None:
        factor = 0.8 if event.delta > 0 else 1.25
        self.zoom_at(event.x, event.y, factor)

    def on_wheel_linux(self, event, factor: float) -> None:
        self.zoom_at(event.x, event.y, factor)

    def on_press(self, event) -> None:
        if self.focus_mode.get():
            self.focus_drag = (event.x, event.y, event.x, event.y)
            return
        self.drag_start = (event.x, event.y, self.center_e, self.center_n)

    def on_drag(self, event) -> None:
        if self.focus_mode.get() and self.focus_drag:
            self.focus_drag = (self.focus_drag[0], self.focus_drag[1], event.x, event.y)
            self.redraw()
            return
        if not self.drag_start:
            return
        dx = event.x - self.drag_start[0]
        dy = event.y - self.drag_start[1]
        self.center_e = self.drag_start[2] - dx * self.metres_per_pixel
        self.center_n = self.drag_start[3] + dy * self.metres_per_pixel
        self.schedule_redraw()

    def on_release(self, event) -> None:
        if self.focus_mode.get() and self.focus_drag:
            x0, y0, x1, y1 = self.focus_drag
            e0, n0 = self.screen_to_world(x0, y0)
            e1, n1 = self.screen_to_world(x1, y1)
            if abs(e1 - e0) > 1 and abs(n1 - n0) > 1:
                self.focus_rects.append((min(e0, e1), min(n0, n1), max(e0, e1), max(n0, n1)))
                self.save_focus_rects()
            self.focus_drag = None
            self.redraw()
            return
        self.drag_start = None

    def on_motion(self, event) -> None:
        easting, northing = self.screen_to_world(event.x, event.y)
        self.update_status(easting, northing)

    def update_status(self, easting: float | None = None, northing: float | None = None) -> None:
        cell = float(self.cell_size.get() or DEFAULT_CELL_SIZE_M)
        self.cell_label.config(text=format_metres_feet(cell))
        parts = []
        if easting is not None and northing is not None:
            lat, lon = utm_to_latlon(easting, northing)
            parts.append(f"E {easting:.1f}  N {northing:.1f}")
            parts.append(f"{lat:.6f}, {lon:.6f}  NAD83(CSRS)")
            if self.grid_type.get() == "hex":
                q, r = point_to_hex(easting, northing, cell)
                parts.append(f"hex:{q},{r}")
            else:
                col, row = square_cell(easting, northing, cell)
                parts.append(f"sq:{col},{row}")
        parts.append(format_metres_feet(cell))
        if self.pyramid:
            parts.append(f"{self.metres_per_pixel:.3f} m/px")
        self.status.config(text="   |   ".join(parts))

    def save_focus_rects(self) -> None:
        if not self.pyramid:
            return
        path = os.path.join(self.pyramid.folder, "focus-areas.json")
        data = {
            "rectangles": [
                {"minE": r[0], "minN": r[1], "maxE": r[2], "maxN": r[3]} for r in self.focus_rects
            ]
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")

    def schedule_redraw(self) -> None:
        if self._redraw_job is not None:
            self.root.after_cancel(self._redraw_job)
        self._redraw_job = self.root.after(16, self.redraw)

    def redraw(self) -> None:
        self._redraw_job = None
        self.canvas.delete("all")
        self._photo_refs = []
        if not self.pyramid:
            self.canvas.create_text(
                20, 20, anchor=tk.NW, fill="#dbe4ec", text="Open a tile pyramid folder from the File menu."
            )
            self.update_status()
            return
        self._draw_tiles()
        self._draw_focus()
        if self.grid_visible.get():
            self._draw_grid()
        self.update_status()

    def _draw_tiles(self) -> None:
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        level = self.pyramid.best_level(self.metres_per_pixel)
        mpp = self.pyramid.level_mpp(level)
        tile_m = self.pyramid.tile_size * mpp
        west, north = self.screen_to_world(0, 0)
        east, south = self.screen_to_world(width, height)
        col0 = math.floor((west - self.pyramid.origin_e) / tile_m) - 1
        col1 = math.floor((east - self.pyramid.origin_e) / tile_m) + 1
        row0 = math.floor((self.pyramid.origin_n - north) / tile_m) - 1
        row1 = math.floor((self.pyramid.origin_n - south) / tile_m) + 1
        scale = mpp / self.metres_per_pixel
        draw_size = max(1, int(round(self.pyramid.tile_size * scale)))

        for row in range(row0, row1 + 1):
            for col in range(col0, col1 + 1):
                image = self.pyramid.tile_image(level, col, row)
                if image is None:
                    continue
                tile_west = self.pyramid.origin_e + col * tile_m
                tile_north = self.pyramid.origin_n - row * tile_m
                x, y = self.world_to_screen(tile_west, tile_north)
                draw_size = min(draw_size, 2048)
                if draw_size != self.pyramid.tile_size:
                    shown = image.resize((draw_size, draw_size), Image.Resampling.BILINEAR)
                else:
                    shown = image
                photo = ImageTk.PhotoImage(shown)
                self._photo_refs.append(photo)
                self.canvas.create_image(x, y, image=photo, anchor=tk.NW)

    def _draw_grid(self) -> None:
        cell = float(self.cell_size.get() or DEFAULT_CELL_SIZE_M)
        if cell / self.metres_per_pixel < 8:
            return
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        west, north = self.screen_to_world(0, 0)
        east, south = self.screen_to_world(width, height)
        origin_e = self.pyramid.origin_e if self.pyramid else ORIGIN_E
        origin_n = self.pyramid.origin_n if self.pyramid else ORIGIN_N
        if self.grid_type.get() == "hex":
            q0, r0 = point_to_hex(west, north, cell, origin_e, origin_n)
            q1, r1 = point_to_hex(east, south, cell, origin_e, origin_n)
            for r in range(min(r0, r1) - 2, max(r0, r1) + 3):
                for q in range(min(q0, q1) - 2, max(q0, q1) + 3):
                    corners = hex_corners(q, r, cell, origin_e, origin_n)
                    pts = []
                    for e, n in corners:
                        pts.extend(self.world_to_screen(e, n))
                    self.canvas.create_polygon(pts, outline=GRID_COLOUR, fill="", width=1)
        else:
            c0, r0 = square_cell(west, north, cell, origin_e, origin_n)
            c1, r1 = square_cell(east, south, cell, origin_e, origin_n)
            for row in range(min(r0, r1) - 1, max(r0, r1) + 2):
                for col in range(min(c0, c1) - 1, max(c0, c1) + 2):
                    corners = square_corners(col, row, cell, origin_e, origin_n)
                    pts = []
                    for e, n in corners:
                        pts.extend(self.world_to_screen(e, n))
                    self.canvas.create_polygon(pts, outline=GRID_COLOUR, fill="", width=1)

    def _draw_focus(self) -> None:
        rects = list(self.focus_rects)
        if self.focus_drag:
            x0, y0, x1, y1 = self.focus_drag
            e0, n0 = self.screen_to_world(x0, y0)
            e1, n1 = self.screen_to_world(x1, y1)
            rects.append((min(e0, e1), min(n0, n1), max(e0, e1), max(n0, n1)))
        for min_e, min_n, max_e, max_n in rects:
            x0, y0 = self.world_to_screen(min_e, max_n)
            x1, y1 = self.world_to_screen(max_e, min_n)
            self.canvas.create_rectangle(x0, y0, x1, y1, outline=FOCUS_COLOUR, width=2)

    def export_view(self, path: str) -> None:
        """Write the current canvas view to a PNG, for tests and screenshots."""
        self.root.update_idletasks()
        self.root.update()
        width = max(self.canvas.winfo_width(), 1)
        height = max(self.canvas.winfo_height(), 1)
        image = Image.new("RGB", (width, height), BACKGROUND)
        if self.pyramid:
            # Rebuild the same mosaic without relying on a screen grab.
            level = self.pyramid.best_level(self.metres_per_pixel)
            mpp = self.pyramid.level_mpp(level)
            tile_m = self.pyramid.tile_size * mpp
            west, north = self.screen_to_world(0, 0)
            east, south = self.screen_to_world(width, height)
            col0 = math.floor((west - self.pyramid.origin_e) / tile_m) - 1
            col1 = math.floor((east - self.pyramid.origin_e) / tile_m) + 1
            row0 = math.floor((self.pyramid.origin_n - north) / tile_m) - 1
            row1 = math.floor((self.pyramid.origin_n - south) / tile_m) + 1
            scale = mpp / self.metres_per_pixel
            draw_size = max(1, int(round(self.pyramid.tile_size * scale)))
            for row in range(row0, row1 + 1):
                for col in range(col0, col1 + 1):
                    tile = self.pyramid.tile_image(level, col, row)
                    if tile is None:
                        continue
                    tile_west = self.pyramid.origin_e + col * tile_m
                    tile_north = self.pyramid.origin_n - row * tile_m
                    x, y = self.world_to_screen(tile_west, tile_north)
                    shown = tile.resize((draw_size, draw_size), Image.Resampling.BILINEAR)
                    image.paste(shown, (int(round(x)), int(round(y))), shown)
        image.save(path)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Open a Nanaimo tile pyramid in the map viewer.")
    parser.add_argument("tiles", nargs="?", help="Folder containing tiles.json and level folders.")
    parser.add_argument("--export-view", help="Write the current view to a PNG and keep running unless --quit is set.")
    parser.add_argument("--quit", action="store_true", help="Exit after the first draw, used by tests.")
    parser.add_argument("--goto", choices=list(AREAS), help="Centre the view on a named area.")
    return parser.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    root = tk.Tk()
    app = MapperApp(root, args.tiles)
    if args.goto:
        app.area_choice.set(args.goto)
        app.goto_area()
    if args.export_view or args.quit:
        def finish():
            app.redraw()
            if args.export_view:
                app.export_view(args.export_view)
            if args.quit:
                root.destroy()
        root.after(200, finish)
    root.mainloop()


if __name__ == "__main__":
    main()
