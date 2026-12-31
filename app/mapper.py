# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Milestone 1 map viewer: orthophoto tiles, pan, zoom and grid overlay."""

from __future__ import annotations

import argparse
import json
import math
import os
import queue
import sys
import threading
import tkinter as tk
from collections import OrderedDict
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.focus import (
    format_rect_label,
    hit_rect,
    load_focus_file,
    save_focus_file,
    union_area_m2,
)
from app.contours import ContourIndex, INTERVALS_M, level_for_zoom, load_level, load_meta, metres_to_feet
from app.geo import (
    ORIGIN_E,
    ORIGIN_N,
    format_metres_feet,
    utm_to_latlon,
)
from app.editor import ProjectEditor
from app.grid import (
    DEFAULT_CELL_SIZE_M,
    hex_corners,
    point_to_hex,
    square_cell,
    square_corners,
)

TILE_CACHE_LIMIT = 192
PHOTO_CACHE_LIMIT = 192
BACKGROUND = "#2b3036"
GRID_COLOUR = "#f0d080"
FOCUS_COLOUR = "#4dd2ff"
FOCUS_SELECTED = "#ffe08a"
REDRAW_MS = 33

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
            self.meta = json_load(meta_path)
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
        self._missing: set[tuple[int, int, int]] = set()
        self._lock = threading.Lock()

    def level_mpp(self, level: int) -> float:
        return float(self.levels[level]["metresPerPixel"])

    def best_level(self, metres_per_pixel: float) -> int:
        best = None
        best_diff = None
        for level in self.levels:
            diff = abs(math.log(self.level_mpp(level) / metres_per_pixel))
            if best is None or diff < best_diff:
                best = level
                best_diff = diff
        return best

    def cached_image(self, level: int, col: int, row: int) -> Image.Image | None:
        key = (level, col, row)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
            return cached

    def load_image(self, level: int, col: int, row: int) -> Image.Image | None:
        cached = self.cached_image(level, col, row)
        if cached is not None:
            return cached
        key = (level, col, row)
        with self._lock:
            if key in self._missing:
                return None
        path = None
        for ext in ("jpg", "png"):
            candidate = os.path.join(self.folder, str(level), str(col), f"{row}.{ext}")
            if os.path.isfile(candidate):
                path = candidate
                break
        if path is None:
            with self._lock:
                self._missing.add(key)
            return None
        with Image.open(path) as image:
            loaded = image.convert("RGBA")
        with self._lock:
            self._cache[(level, col, row)] = loaded
            if len(self._cache) > TILE_CACHE_LIMIT:
                self._cache.popitem(last=False)
        return loaded


def json_load(path: str):
    import json

    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


class MapperApp:
    def __init__(self, root: tk.Tk, tiles_folder: str | None = None, contours_folder: str | None = None):
        self.root = root
        self.root.title("Nanaimo grid mapper")
        self.root.geometry("1280x800")
        self.pyramid: TilePyramid | None = None
        self.center_e = ORIGIN_E + 2000.0
        self.center_n = ORIGIN_N - 3000.0
        self.metres_per_pixel = 8.0
        self.drag_start = None
        self.panning = False
        self.grid_visible = tk.BooleanVar(value=True)
        self.contours_visible = tk.BooleanVar(value=False)
        self.contour_interval = tk.DoubleVar(value=2.0)
        self.contour_folder = contours_folder
        self.contour_meta = None
        self.contour_lines: dict[int, list] = {}
        self.contour_index: ContourIndex | None = None
        self._contour_loading: set[int] = set()
        self._contour_requests: queue.Queue = queue.Queue()
        self._contour_done: queue.Queue = queue.Queue()
        self._contour_worker = threading.Thread(target=self._contour_worker_loop, daemon=True)
        self._contour_worker.start()
        self.grid_type = tk.StringVar(value="hex")
        self.cell_size = tk.DoubleVar(value=DEFAULT_CELL_SIZE_M)
        self.focus_mode = tk.BooleanVar(value=False)
        self.focus_rects: list[tuple[float, float, float, float]] = []
        self.focus_selected: int | None = None
        self.focus_drag = None
        self._undo: list[list[tuple[float, float, float, float]]] = []
        self._photo_refs: list[ImageTk.PhotoImage] = []
        self._photo_cache: OrderedDict[tuple, ImageTk.PhotoImage] = OrderedDict()
        self._redraw_job = None
        self._wheel_job = None
        self._wheel_delta = 0
        self._wheel_pos = (0, 0)
        self._status_job = None
        self._pending_status = None
        self._load_requests: queue.Queue = queue.Queue()
        self._load_done: queue.Queue = queue.Queue()
        self._load_pending: set[tuple[int, int, int]] = set()
        self._loader = threading.Thread(target=self._load_worker, daemon=True)
        self._loader.start()
        self._grid_key = None
        self._closed = False
        self._poll_job = self.root.after(REDRAW_MS, self._poll_loads)

        self._build_ui()
        self.editor = ProjectEditor(self)
        if tiles_folder:
            self.open_tiles(tiles_folder)
        if contours_folder:
            self.open_contours(contours_folder)
        if tiles_folder is None:
            self.restore_session(True)

    def _build_ui(self) -> None:
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Open tile folder…", command=self.choose_tiles)
        file_menu.add_command(label="Open contour cache…", command=self.choose_contours)
        file_menu.add_command(label="Save focus rectangles", command=self.save_focus_rects)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.close_app)
        menubar.add_cascade(label="File", menu=file_menu)
        self.file_menu = file_menu
        view_menu = tk.Menu(menubar, tearoff=0)
        view_menu.add_command(label="Fit all imagery", command=self.fit_all)
        view_menu.add_checkbutton(label="Show grid", variable=self.grid_visible, command=self.redraw)
        view_menu.add_checkbutton(label="Show contours", variable=self.contours_visible, command=self.apply_contour_visibility)
        interval_menu = tk.Menu(view_menu, tearoff=0)
        for interval in INTERVALS_M:
            interval_menu.add_radiobutton(
                label=f"{interval:g} m",
                variable=self.contour_interval,
                value=interval,
                command=self.on_contour_interval,
            )
        view_menu.add_cascade(label="Contour interval", menu=interval_menu)
        menubar.add_cascade(label="View", menu=view_menu)
        self._space_down = False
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
        ttk.Radiobutton(toolbar, text="Hex", variable=self.grid_type, value="hex", command=self.on_grid_changed).pack(side=tk.LEFT)
        ttk.Radiobutton(toolbar, text="Squares", variable=self.grid_type, value="square", command=self.on_grid_changed).pack(side=tk.LEFT)
        ttk.Label(toolbar, text="Cell").pack(side=tk.LEFT, padx=(8, 2))
        self.cell_spin = ttk.Spinbox(
            toolbar, from_=10, to=500, increment=5, textvariable=self.cell_size, width=6, command=self.redraw
        )
        self.cell_spin.pack(side=tk.LEFT)
        self.cell_spin.bind("<Return>", lambda _e: self.on_grid_changed())
        self.cell_spin.bind("<FocusOut>", lambda _e: self.on_grid_changed())
        self.cell_label = ttk.Label(toolbar, text=format_metres_feet(DEFAULT_CELL_SIZE_M))
        self.cell_label.pack(side=tk.LEFT, padx=6)
        ttk.Button(toolbar, text="Fit rooms", command=self.fit_rooms).pack(side=tk.LEFT, padx=(8, 2))
        ttk.Button(toolbar, text="Fit imagery", command=self.fit_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Sidebar", command=self.toggle_sidebar).pack(side=tk.LEFT, padx=2)

        tools_menu = tk.Menu(menubar, tearoff=0)
        tools_menu.add_command(label="Prepare tiles…", command=self.open_prepare_tiles)
        menubar.add_cascade(label="Tools", menu=tools_menu)
        self.root.config(menu=menubar)

        self.panes = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        self.panes.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        map_column = ttk.Frame(self.panes)
        self.panes.add(map_column, weight=4)
        self.canvas = tk.Canvas(map_column, background=BACKGROUND, highlightthickness=0, cursor="fleur", takefocus=True)
        self.canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.thumb_strip = ttk.Frame(map_column, height=92)
        self.thumb_strip.pack(side=tk.BOTTOM, fill=tk.X)
        self.sidebar = ttk.Frame(self.panes, width=320)
        self.panes.add(self.sidebar, weight=1)
        self.sidebar_visible = True

        self._prepare = tk.Toplevel(self.root)
        self._prepare.withdraw()
        self._prepare.title("Prepare tiles")
        panel = ttk.Frame(self._prepare, padding=6)
        panel.pack(fill=tk.BOTH, expand=True)
        ttk.Label(panel, text="Focus areas").pack(anchor=tk.W)
        self.focus_list = tk.Listbox(panel, height=16, exportselection=False)
        self.focus_list.pack(fill=tk.BOTH, expand=True, pady=4)
        self.focus_list.bind("<<ListboxSelect>>", self.on_focus_list)
        self.focus_summary = ttk.Label(panel, text="No focus areas", wraplength=240)
        self.focus_summary.pack(anchor=tk.W, pady=(0, 6))
        ttk.Button(panel, text="Delete selected", command=self.delete_selected_focus).pack(fill=tk.X, pady=2)
        ttk.Button(panel, text="Clear all…", command=self.clear_focus_rects).pack(fill=tk.X, pady=2)
        ttk.Button(panel, text="Undo", command=self.undo_focus).pack(fill=tk.X, pady=2)
        ttk.Checkbutton(panel, text="Draw focus area", variable=self.focus_mode).pack(anchor=tk.W)

        self.status = ttk.Label(self.root, anchor=tk.W, padding=(8, 3))
        self.status.pack(side=tk.BOTTOM, fill=tk.X)

        self.canvas.bind("<Configure>", lambda _e: self.schedule_redraw())
        self.canvas.bind("<c>", lambda _e: self.toggle_contours())
        self.canvas.bind("<C>", lambda _e: self.toggle_contours())
        self.canvas.bind("<KeyPress-space>", lambda _e: self._set_space(True))
        self.canvas.bind("<KeyRelease-space>", lambda _e: self._set_space(False))
        self.canvas.bind("<plus>", lambda _e: self.zoom_at_centre(0.8))
        self.canvas.bind("<equal>", lambda _e: self.zoom_at_centre(0.8))
        self.canvas.bind("<minus>", lambda _e: self.zoom_at_centre(1.25))
        self.canvas.bind("<Delete>", lambda _e: self.delete_key())
        self.canvas.bind("<BackSpace>", lambda _e: self.delete_key())
        self.canvas.bind("<Control-z>", lambda _e: self._canvas_undo())
        self.canvas.bind("<Control-y>", lambda _e: self._canvas_redo())
        self.canvas.bind("<f>", lambda _e: self.frame_selection())
        self.canvas.bind("<F>", lambda _e: self.frame_selection())
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<ButtonPress-2>", self.on_press)
        self.canvas.bind("<B2-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-2>", self.on_release)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<MouseWheel>", self.on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self.on_wheel_linux(e, -1))
        self.canvas.bind("<Button-5>", lambda e: self.on_wheel_linux(e, 1))
        self.canvas.bind("<plus>", lambda _e: self.zoom_at_centre(0.8))
        self.canvas.bind("<equal>", lambda _e: self.zoom_at_centre(0.8))
        self.canvas.bind("<minus>", lambda _e: self.zoom_at_centre(1.25))
        self.canvas.bind("<Delete>", lambda _e: self.delete_key())
        self.canvas.bind("<BackSpace>", lambda _e: self.delete_key())
        self.canvas.bind("<Control-z>", lambda _e: self._canvas_undo())
        self.canvas.bind("<Control-y>", lambda _e: self._canvas_redo())
        self.canvas.bind("<f>", lambda _e: self.frame_selection())
        self.canvas.bind("<F>", lambda _e: self.frame_selection())
        self.root.protocol("WM_DELETE_WINDOW", self.close_app)

    def _load_worker(self) -> None:
        while True:
            item = self._load_requests.get()
            if item is None:
                return
            pyramid, key = item
            try:
                pyramid.load_image(*key)
            except Exception:
                pass
            self._load_done.put(key)

    def _poll_loads(self) -> None:
        if self._closed or not self.root.winfo_exists():
            return
        loaded = False
        while True:
            try:
                key = self._load_done.get_nowait()
            except queue.Empty:
                break
            self._load_pending.discard(key)
            loaded = True
        if loaded:
            self.schedule_redraw()
        self._poll_contours()
        if self._closed:
            return
        try:
            self._poll_job = self.root.after(REDRAW_MS, self._poll_loads)
        except tk.TclError:
            return

    def request_tile(self, level: int, col: int, row: int) -> Image.Image | None:
        if not self.pyramid:
            return None
        cached = self.pyramid.cached_image(level, col, row)
        if cached is not None:
            return cached
        key = (level, col, row)
        if key in self.pyramid._missing:
            return None
        if key not in self._load_pending:
            self._load_pending.add(key)
            self._load_requests.put((self.pyramid, key))
        return None

    def _contour_worker_loop(self) -> None:
        while True:
            item = self._contour_requests.get()
            if item is None:
                return
            folder, level = item
            try:
                lines = load_level(folder, level)
            except Exception:
                lines = []
            self._contour_done.put((level, lines))

    def choose_contours(self) -> None:
        folder = filedialog.askdirectory(title="Open contour cache folder")
        if folder:
            self.open_contours(folder)

    def open_contours(self, folder: str) -> None:
        self.contour_folder = folder
        self.contour_meta = load_meta(folder)
        self.contour_lines.clear()
        self.contour_index = None
        self._request_contour_level(0)
        self._request_contour_level(level_for_zoom(self.metres_per_pixel))
        self.schedule_redraw()

    def _request_contour_level(self, level: int) -> None:
        if not self.contour_folder or level in self.contour_lines or level in self._contour_loading:
            return
        self._contour_loading.add(level)
        self._contour_requests.put((self.contour_folder, level))

    def _poll_contours(self) -> None:
        loaded = False
        while True:
            try:
                level, lines = self._contour_done.get_nowait()
            except queue.Empty:
                break
            self._contour_loading.discard(level)
            self.contour_lines[level] = lines
            if level == 0:
                self.contour_index = ContourIndex(lines)
            loaded = True
        if loaded:
            self.schedule_redraw()

    def toggle_contours(self) -> None:
        self.contours_visible.set(not self.contours_visible.get())
        self.apply_contour_visibility()

    def apply_contour_visibility(self) -> None:
        if self.contours_visible.get() and not self.contour_folder:
            self.contours_visible.set(False)
            messagebox.showinfo("Contours", "Open a contour cache folder first.")
        self._save_view_settings()
        self.redraw()

    def on_contour_interval(self) -> None:
        self._save_view_settings()
        self.redraw()

    def _save_view_settings(self) -> None:
        editor = getattr(self, "editor", None)
        if not editor or not editor.project:
            return
        editor.project["view"] = {
            "contours": bool(self.contours_visible.get()),
            "contourIntervalM": float(self.contour_interval.get()),
        }
        editor.schedule_save()

    def apply_view_settings(self, project: dict) -> None:
        view = project.get("view") or {}
        self.contour_interval.set(float(view.get("contourIntervalM") or 2.0))
        want = bool(view.get("contours"))
        if want and self.contour_folder:
            self.contours_visible.set(True)
        else:
            self.contours_visible.set(False)
        self.redraw()

    def _draw_contours(self) -> None:
        level = level_for_zoom(self.metres_per_pixel)
        self._request_contour_level(level)
        self._poll_contours()
        lines = self.contour_lines.get(level)
        if not lines:
            return
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        west, north = self.screen_to_world(0, 0)
        east, south = self.screen_to_world(width, height)
        interval = float(self.contour_interval.get() or 2.0)
        index_step = 10.0 if interval >= 10.0 else 5.0
        show_labels = self.metres_per_pixel <= 2.5
        for line in lines:
            elevation = float(line["z"])
            steps = elevation / interval
            if abs(steps - round(steps)) > 0.02:
                continue
            points = line["points"]
            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            if max(xs) < west or min(xs) > east or max(ys) < south or min(ys) > north:
                continue
            screen = []
            for easting, northing in points:
                x, y = self.world_to_screen(easting, northing)
                screen.extend((x, y))
            index = abs((elevation / index_step) - round(elevation / index_step)) < 0.02
            colour = "#7ec8ff" if line.get("depression") else ("#f2e2a2" if index else "#c8b48a")
            self.canvas.create_line(
                *screen,
                fill=colour,
                width=2 if index else 1,
                dash=(4, 3) if line.get("depression") else (),
            )
            if show_labels and index and len(points) >= 2:
                mid = points[len(points) // 2]
                x, y = self.world_to_screen(mid[0], mid[1])
                self.canvas.create_text(x, y, text=f"{elevation:g}", fill="#fff4cc", font=("TkDefaultFont", 8))

    def session_path(self) -> str:
        return os.environ.get("NANAIMO_MAPPER_STATE") or os.path.join(os.path.expanduser("~"), ".nanaimo-mapper.json")

    def save_session(self) -> None:
        data = {
            "tiles": self.pyramid.folder if self.pyramid else None,
            "contours": self.contour_folder,
            "project": getattr(getattr(self, "editor", None), "project_path", None),
            "centerE": self.center_e,
            "centerN": self.center_n,
            "metresPerPixel": self.metres_per_pixel,
        }
        try:
            with open(self.session_path(), "w", encoding="utf-8") as handle:
                json.dump(data, handle)
        except OSError:
            pass

    def restore_session(self, open_tiles: bool) -> None:
        try:
            with open(self.session_path(), encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return
        if open_tiles and data.get("tiles") and os.path.isdir(data["tiles"]):
            self.open_tiles(data["tiles"])
        if data.get("contours") and os.path.isdir(data["contours"]):
            self.open_contours(data["contours"])
        project = data.get("project")
        if project and os.path.isfile(project) and getattr(self, "editor", None):
            self.editor.load_from(project)
        if data.get("centerE") is not None:
            self.center_e = float(data["centerE"])
            self.center_n = float(data["centerN"])
            self.metres_per_pixel = float(data.get("metresPerPixel") or self.metres_per_pixel)
            self.redraw()

    def open_prepare_tiles(self) -> None:
        self._prepare.deiconify()
        self._prepare.lift()

    def toggle_sidebar(self) -> None:
        if self.sidebar_visible:
            self.panes.forget(self.sidebar)
            self.sidebar_visible = False
        else:
            self.panes.add(self.sidebar, weight=1)
            self.sidebar_visible = True

    def fit_rooms(self) -> None:
        editor = getattr(self, "editor", None)
        if not editor or not editor.project:
            return
        points = [room["position"] for room in editor.project["rooms"] if room.get("position")]
        if not points:
            return
        if self.canvas.winfo_width() < 50:
            self.root.after(40, self.fit_rooms)
            return
        eastings = [point[0] for point in points]
        northings = [point[1] for point in points]
        self.center_e = (min(eastings) + max(eastings)) / 2.0
        self.center_n = (min(northings) + max(northings)) / 2.0
        span_e = max(max(eastings) - min(eastings), 40.0)
        span_n = max(max(northings) - min(northings), 40.0)
        self.metres_per_pixel = max(span_e / self.canvas.winfo_width(), span_n / self.canvas.winfo_height()) * 1.4
        self.clamp_zoom()
        self.redraw()

    def close_app(self) -> None:
        self._closed = True
        self.save_session()
        if getattr(self, "editor", None):
            if self.editor._autosave_job is not None:
                try:
                    self.root.after_cancel(self.editor._autosave_job)
                except tk.TclError:
                    pass
                self.editor._autosave_job = None
            self.editor.save_now()
        self._load_requests.put(None)
        self._contour_requests.put(None)
        try:
            pending = self.root.tk.call("after", "info")
        except tk.TclError:
            pending = ()
        if isinstance(pending, str):
            pending = (pending,)
        for job in pending:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass
        self.root.destroy()

    def choose_tiles(self) -> None:
        folder = filedialog.askdirectory(title="Open tile pyramid folder")
        if folder:
            self.open_tiles(folder)

    def open_tiles(self, folder: str) -> None:
        self.pyramid = TilePyramid(folder)
        self._photo_cache.clear()
        focus_path = os.path.join(self.pyramid.folder, "focus-areas.json")
        self.focus_rects = load_focus_file(focus_path)
        self.focus_selected = None
        self._undo.clear()
        self.refresh_focus_list()
        self.root.update_idletasks()
        self.fit_all()

    def fit_all(self) -> None:
        if self._closed or not self.pyramid:
            return
        if self.canvas.winfo_width() < 50 or self.canvas.winfo_height() < 50:
            self.root.after(40, self.fit_all)
            return
        min_e, min_n, max_e, max_n = self.pyramid.extent
        self.center_e = (min_e + max_e) / 2.0
        self.center_n = (min_n + max_n) / 2.0
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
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
        self.schedule_redraw()

    def zoom_at_centre(self, factor: float) -> None:
        self.zoom_at(self.canvas.winfo_width() / 2.0, self.canvas.winfo_height() / 2.0, factor)

    def on_wheel(self, event) -> None:
        self._wheel_delta += 1 if event.delta > 0 else -1
        self._wheel_pos = (event.x, event.y)
        self._schedule_wheel()

    def on_wheel_linux(self, event, direction: int) -> None:
        self._wheel_delta += -direction
        self._wheel_pos = (event.x, event.y)
        self._schedule_wheel()

    def _schedule_wheel(self) -> None:
        if self._wheel_job is not None:
            return
        self._wheel_job = self.root.after(REDRAW_MS, self._apply_wheel)

    def _apply_wheel(self) -> None:
        self._wheel_job = None
        steps = self._wheel_delta
        self._wheel_delta = 0
        if steps == 0:
            return
        factor = 0.8 ** steps if steps > 0 else 1.25 ** (-steps)
        self.zoom_at(self._wheel_pos[0], self._wheel_pos[1], factor)

    def _set_space(self, down: bool) -> None:
        self._space_down = down

    def focus_is_text(self) -> bool:
        widget = self.root.focus_get()
        if widget is None:
            return False
        return widget.winfo_class() in {"Entry", "TEntry", "Spinbox", "TSpinbox", "TCombobox", "Text"}

    def _canvas_undo(self) -> None:
        if self.focus_is_text():
            return
        if getattr(self, "editor", None):
            self.editor.undo()
            return
        self.undo_focus()

    def _canvas_redo(self) -> None:
        if getattr(self, "editor", None):
            self.editor.redo()

    def frame_selection(self) -> None:
        editor = getattr(self, "editor", None)
        if not editor or not editor.project:
            return
        position = editor.selection_position()
        if position:
            self.center_e, self.center_n = position
            self.redraw()

    def on_grid_changed(self) -> None:
        editor = getattr(self, "editor", None)
        if editor and editor.project:
            editor.project["grid"]["type"] = self.grid_type.get()
            try:
                editor.project["grid"]["cellSizeM"] = float(self.cell_size.get())
            except (tk.TclError, ValueError):
                pass
            editor.schedule_save()
        self.redraw()

    def sync_grid_from_project(self, project: dict) -> None:
        grid = project.get("grid") or {}
        self.grid_type.set(grid.get("type") or "hex")
        self.cell_size.set(float(grid.get("cellSizeM") or DEFAULT_CELL_SIZE_M))
        self.redraw()

    def on_press(self, event) -> None:
        self.canvas.focus_set()
        if event.num == 2 or self._space_down:
            self.drag_start = (event.x, event.y, self.center_e, self.center_n)
            self.panning = True
            return
        if event.num == 1 and self.focus_mode.get():
            self.focus_drag = (event.x, event.y, event.x, event.y)
            return
        if getattr(self, "editor", None) and self.editor.begin_heading_drag(event.x, event.y):
            self.drag_start = (event.x, event.y, self.center_e, self.center_n)
            self.panning = False
            return
        if getattr(self, "editor", None) and self.editor.begin_bend_drag(event.x, event.y):
            self.drag_start = (event.x, event.y, self.center_e, self.center_n)
            self.panning = False
            return
        self.drag_start = (event.x, event.y, self.center_e, self.center_n)
        self.panning = False

    def on_drag(self, event) -> None:
        if self.focus_mode.get() and self.focus_drag:
            self.focus_drag = (self.focus_drag[0], self.focus_drag[1], event.x, event.y)
            self.schedule_redraw()
            return
        if not self.drag_start:
            return
        dx = event.x - self.drag_start[0]
        dy = event.y - self.drag_start[1]
        if getattr(self, "editor", None) and self.editor.drag_heading(event.x, event.y):
            return
        if getattr(self, "editor", None) and self.editor.object_drag_pending():
            if abs(dx) < 4 and abs(dy) < 4:
                return
            if self.editor.drag_bend(event.x, event.y):
                return
        elif getattr(self, "editor", None) and self.editor.drag_bend(event.x, event.y):
            return
        if abs(dx) > 2 or abs(dy) > 2:
            self.panning = True
        self.center_e = self.drag_start[2] - dx * self.metres_per_pixel
        self.center_n = self.drag_start[3] + dy * self.metres_per_pixel
        self.schedule_redraw()

    def on_release(self, event) -> None:
        if getattr(self, "editor", None) and self.editor.end_heading_drag():
            return
        if getattr(self, "editor", None) and self.editor.end_bend_drag():
            return
        if self.focus_mode.get() and self.focus_drag:
            x0, y0, x1, y1 = self.focus_drag
            self.focus_drag = None
            if abs(x1 - x0) < 4 and abs(y1 - y0) < 4:
                self.select_focus_at(event.x, event.y)
                self.redraw()
                return
            e0, n0 = self.screen_to_world(x0, y0)
            e1, n1 = self.screen_to_world(x1, y1)
            if abs(e1 - e0) > 1 and abs(n1 - n0) > 1:
                self.push_undo()
                self.focus_rects.append((min(e0, e1), min(n0, n1), max(e0, e1), max(n0, n1)))
                self.focus_selected = len(self.focus_rects) - 1
                self.save_focus_rects()
                self.refresh_focus_list()
            self.redraw()
            return
        if self.drag_start and not self.panning and event.num == 1:
            if not self.editor.handle_click(event.x, event.y):
                self.select_focus_at(event.x, event.y)
        self.drag_start = None
        self.panning = False
        self.redraw()

    def select_focus_at(self, x: float, y: float) -> None:
        easting, northing = self.screen_to_world(x, y)
        self.focus_selected = hit_rect(easting, northing, self.focus_rects)
        self.refresh_focus_list()

    def on_focus_list(self, _event=None) -> None:
        selection = self.focus_list.curselection()
        if not selection:
            return
        self.focus_selected = int(selection[0])
        self.schedule_redraw()

    def push_undo(self) -> None:
        self._undo.append(list(self.focus_rects))
        if len(self._undo) > 20:
            self._undo.pop(0)

    def undo_focus(self) -> None:
        if not self._undo:
            return
        self.focus_rects = self._undo.pop()
        if self.focus_selected is not None and self.focus_selected >= len(self.focus_rects):
            self.focus_selected = None
        self.save_focus_rects()
        self.refresh_focus_list()
        self.redraw()

    def delete_key(self) -> None:
        if getattr(self, "editor", None) and self.editor.on_delete() == "break":
            return
        self.delete_selected_focus()

    def delete_selected_focus(self) -> None:
        if self.focus_selected is None:
            return
        if not (0 <= self.focus_selected < len(self.focus_rects)):
            return
        self.push_undo()
        del self.focus_rects[self.focus_selected]
        self.focus_selected = None
        self.save_focus_rects()
        self.refresh_focus_list()
        self.redraw()

    def clear_focus_rects(self) -> None:
        if not self.focus_rects:
            return
        if not messagebox.askyesno("Clear focus areas", "Remove every focus rectangle?"):
            return
        self.push_undo()
        self.focus_rects = []
        self.focus_selected = None
        self.save_focus_rects()
        self.refresh_focus_list()
        self.redraw()

    def refresh_focus_list(self) -> None:
        self.focus_list.delete(0, tk.END)
        for index, rect in enumerate(self.focus_rects):
            self.focus_list.insert(tk.END, format_rect_label(index, rect))
        if self.focus_selected is not None and 0 <= self.focus_selected < len(self.focus_rects):
            self.focus_list.selection_set(self.focus_selected)
            self.focus_list.see(self.focus_selected)
        if self.focus_rects:
            area_m2 = union_area_m2(self.focus_rects)
            area_text = (
                f"{area_m2:.0f} m²" if area_m2 < 1000.0 else f"{area_m2 / 1_000_000.0:.3f} km²"
            )
            self.focus_summary.config(
                text=f"{len(self.focus_rects)} rectangles, union {area_text}"
            )
        else:
            self.focus_summary.config(text="No focus areas")

    def on_motion(self, event) -> None:
        if getattr(self, "editor", None):
            self.editor.hover(event.x, event.y, event.x_root, event.y_root)
        self._pending_status = self.screen_to_world(event.x, event.y)
        if self._status_job is None:
            self._status_job = self.root.after(REDRAW_MS, self._flush_status)

    def _flush_status(self) -> None:
        self._status_job = None
        if self._pending_status is None:
            return
        easting, northing = self._pending_status
        self.update_status(easting, northing)

    def update_status(self, easting: float | None = None, northing: float | None = None) -> None:
        project = getattr(getattr(self, "editor", None), "project", None)
        if project:
            from app.project import cell_id_at, cell_size as project_cell_size

            cell = project_cell_size(project)
        else:
            cell = float(self.cell_size.get() or DEFAULT_CELL_SIZE_M)
        self.cell_label.config(text=format_metres_feet(cell))
        parts = []
        if easting is not None and northing is not None:
            lat, lon = utm_to_latlon(easting, northing)
            parts.append(f"E {easting:.1f}  N {northing:.1f}")
            parts.append(f"{lat:.6f}, {lon:.6f}  NAD83(CSRS)")
            if project:
                parts.append(cell_id_at(project, easting, northing))
            elif self.grid_type.get() == "hex":
                q, r = point_to_hex(easting, northing, cell)
                parts.append(f"hex:{q},{r}")
            else:
                col, row = square_cell(easting, northing, cell)
                parts.append(f"sq:{col},{row}")
        parts.append(format_metres_feet(cell))
        if easting is not None and northing is not None and self.contour_index is not None:
            elevation = self.contour_index.elevation_at(easting, northing)
            if elevation is None:
                parts.append("elev —")
            else:
                parts.append(f"elev {elevation:.1f} m ({metres_to_feet(elevation):.0f} ft)")
        if self.pyramid:
            parts.append(f"{self.metres_per_pixel:.3f} m/px")
        self.status.config(text="   |   ".join(parts))

    def save_focus_rects(self) -> None:
        if not self.pyramid:
            return
        path = os.path.join(self.pyramid.folder, "focus-areas.json")
        save_focus_file(path, self.focus_rects)

    def schedule_redraw(self) -> None:
        if getattr(self, "_closed", False) or not self.root.winfo_exists():
            return
        if self._redraw_job is not None:
            return
        self._redraw_job = self.root.after(REDRAW_MS, self.redraw)

    def redraw(self) -> None:
        self._redraw_job = None
        if getattr(self, "_closed", False) or not self.root.winfo_exists():
            return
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
        if self.contours_visible.get():
            self._draw_contours()
        if self.grid_visible.get() and not self.panning:
            self._draw_grid()
        if getattr(self, "editor", None):
            self.editor.draw()
        self.update_status()

    def _photo_for(self, level: int, col: int, row: int, image: Image.Image, draw_size: int):
        key = (level, col, row, draw_size)
        cached = self._photo_cache.get(key)
        if cached is not None:
            self._photo_cache.move_to_end(key)
            return cached
        if draw_size != self.pyramid.tile_size:
            shown = image.resize((draw_size, draw_size), Image.Resampling.BILINEAR)
        else:
            shown = image
        photo = ImageTk.PhotoImage(shown)
        self._photo_cache[key] = photo
        if len(self._photo_cache) > PHOTO_CACHE_LIMIT:
            self._photo_cache.popitem(last=False)
        return photo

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
        draw_size = min(2048, max(1, int(round(self.pyramid.tile_size * scale))))

        for row in range(row0, row1 + 1):
            for col in range(col0, col1 + 1):
                image = self.request_tile(level, col, row)
                if image is None:
                    continue
                tile_west = self.pyramid.origin_e + col * tile_m
                tile_north = self.pyramid.origin_n - row * tile_m
                x, y = self.world_to_screen(tile_west, tile_north)
                photo = self._photo_for(level, col, row, image, draw_size)
                self._photo_refs.append(photo)
                self.canvas.create_image(x, y, image=photo, anchor=tk.NW)

    def _draw_grid(self) -> None:
        project = getattr(getattr(self, "editor", None), "project", None)
        if project:
            cell = float(project["grid"]["cellSizeM"])
            grid_type = project["grid"].get("type") or "hex"
            origin_e = float(project["grid"]["originE"])
            origin_n = float(project["grid"]["originN"])
        else:
            cell = float(self.cell_size.get() or DEFAULT_CELL_SIZE_M)
            grid_type = self.grid_type.get()
            origin_e = self.pyramid.origin_e if self.pyramid else ORIGIN_E
            origin_n = self.pyramid.origin_n if self.pyramid else ORIGIN_N
        if cell / self.metres_per_pixel < 8:
            return
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        west, north = self.screen_to_world(0, 0)
        east, south = self.screen_to_world(width, height)
        if grid_type == "hex":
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
        for index, (min_e, min_n, max_e, max_n) in enumerate(self.focus_rects):
            x0, y0 = self.world_to_screen(min_e, max_n)
            x1, y1 = self.world_to_screen(max_e, min_n)
            selected = index == self.focus_selected
            self.canvas.create_rectangle(
                x0,
                y0,
                x1,
                y1,
                outline=FOCUS_SELECTED if selected else FOCUS_COLOUR,
                width=3 if selected else 2,
            )
        if self.focus_drag:
            x0, y0, x1, y1 = self.focus_drag
            self.canvas.create_rectangle(x0, y0, x1, y1, outline=FOCUS_COLOUR, width=2, dash=(4, 3))

    def wait_for_tiles(self, timeout_s: float = 3.0) -> None:
        import time

        self.redraw()
        self.root.update()
        deadline = time.time() + timeout_s
        while self._load_pending and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.redraw()
        self.root.update()

    def export_view(self, path: str) -> None:
        """Write the current canvas view to a PNG, for tests and screenshots."""
        self.root.update_idletasks()
        self.root.update()
        self.wait_for_tiles()
        width = max(self.canvas.winfo_width(), 1)
        height = max(self.canvas.winfo_height(), 1)
        image = Image.new("RGB", (width, height), BACKGROUND)
        if self.pyramid:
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
                    tile = self.pyramid.load_image(level, col, row)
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
    parser.add_argument("--project", help="Project JSON to open.")
    parser.add_argument("--contours", help="Contour cache folder containing contours.json.")
    return parser.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    try:
        from tkinterdnd2 import TkinterDnD

        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    app = MapperApp(root, args.tiles, args.contours)
    if args.project:
        app.editor.load_from(args.project)
    if args.goto:
        app.area_choice.set(args.goto)
        app.goto_area()
    if args.export_view or args.quit:
        def finish():
            app.wait_for_tiles()
            if args.export_view:
                app.export_view(args.export_view)
            if args.quit:
                root.destroy()
        root.after(200, finish)
    root.mainloop()


if __name__ == "__main__":
    main()
