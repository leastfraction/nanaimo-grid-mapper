# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Milestone 2 project editing: rooms, photos, views and undo."""

from __future__ import annotations

import copy
import os
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

from app.html_import import import_html_export
from app.media import collect_photos, ensure_thumbnail, heading_direction
from app.project import (
    FAST_TRAVEL_MODES,
    add_media_from_file,
    add_view,
    convert_filler_to_room,
    convert_room_to_filler,
    copy_into_project,
    derived_filler_cells,
    find_media,
    find_room,
    load_project,
    media_heading,
    media_position,
    new_project,
    place_room,
    remove_room,
    resolve_media_path,
    room_cell,
    room_for_media,
    save_project,
    set_start_room,
    set_view_heading,
    start_room_error,
    unassigned_media,
)
from app.grid import hex_centre, point_to_hex

ROOM_COLOUR = "#ffb347"
PHOTO_COLOUR = "#4dd2ff"
FILLER_COLOUR = "#8a99a8"
AUTOSAVE_MS = 800


class ProjectEditor:
    def __init__(self, app):
        self.app = app
        self.project = None
        self.project_path = None
        self.tool = tk.StringVar(value="pan")
        self.copy_photos = tk.BooleanVar(value=True)
        self.snap_cells = tk.BooleanVar(value=False)
        self.selected_room = None
        self.selected_media = None
        self.show_labels = tk.BooleanVar(value=False)
        self._hover_id = None
        self._tip = None
        self._tip_photo = None
        self._undo = []
        self._redo = []
        self._autosave_job = None
        self._thumbs = {}
        self._build_panel()
        self._bind()
        self._enable_drop()

    def _build_panel(self) -> None:
        panel = ttk.Frame(self.app.root, padding=6, width=280)
        panel.pack(side=tk.LEFT, fill=tk.Y, before=self.app.canvas)
        panel.pack_propagate(False)
        tools = ttk.Frame(panel)
        tools.pack(fill=tk.X)
        for value, label in (
            ("pan", "Pan"),
            ("place", "Place room"),
            ("assign", "Assign photo"),
            ("convert", "Convert cell"),
        ):
            ttk.Radiobutton(tools, text=label, variable=self.tool, value=value).pack(anchor=tk.W)
        ttk.Checkbutton(panel, text="Copy photos into project", variable=self.copy_photos).pack(anchor=tk.W, pady=(6, 0))
        ttk.Checkbutton(panel, text="Snap new rooms to cell centre", variable=self.snap_cells).pack(anchor=tk.W)
        ttk.Checkbutton(panel, text="Photo filename labels", variable=self.show_labels, command=self.app.redraw).pack(anchor=tk.W)

        notebook = ttk.Notebook(panel)
        self.notebook = notebook
        notebook.pack(fill=tk.BOTH, expand=True, pady=6)
        rooms_tab = ttk.Frame(notebook)
        unassigned_tab = ttk.Frame(notebook)
        notebook.add(rooms_tab, text="Rooms")
        notebook.add(unassigned_tab, text="Unassigned")
        self.room_list = tk.Listbox(rooms_tab, exportselection=False, height=6)
        self.room_list.pack(fill=tk.BOTH, expand=True)
        self.room_list.bind("<<ListboxSelect>>", self.on_room_select)
        ttk.Button(rooms_tab, text="Fast-travel-only room", command=self.add_fast_travel_room).pack(fill=tk.X, pady=2)
        ttk.Button(rooms_tab, text="Add area…", command=self.add_area).pack(fill=tk.X, pady=2)
        self.unassigned_list = tk.Listbox(unassigned_tab, exportselection=False, height=6)
        self.unassigned_list.pack(fill=tk.BOTH, expand=True)
        self.unassigned_list.bind("<<ListboxSelect>>", self.on_unassigned_select)

        inspector = ttk.LabelFrame(panel, text="Inspector", padding=4)
        inspector.pack(fill=tk.X)
        self.name_var = tk.StringVar()
        self.area_var = tk.StringVar()
        self.fast_var = tk.StringVar(value="unlock_on_visit")
        self.heading_var = tk.StringVar()
        ttk.Label(inspector, text="Name").pack(anchor=tk.W)
        ttk.Entry(inspector, textvariable=self.name_var).pack(fill=tk.X)
        ttk.Label(inspector, text="Area").pack(anchor=tk.W)
        self.area_box = ttk.Combobox(inspector, textvariable=self.area_var, state="readonly")
        self.area_box.pack(fill=tk.X)
        ttk.Label(inspector, text="Fast travel").pack(anchor=tk.W)
        ttk.Combobox(inspector, textvariable=self.fast_var, values=FAST_TRAVEL_MODES, state="readonly").pack(fill=tk.X)
        ttk.Label(inspector, text="View heading (degrees)").pack(anchor=tk.W)
        ttk.Entry(inspector, textvariable=self.heading_var).pack(fill=tk.X)
        ttk.Button(inspector, text="Apply", command=self.apply_inspector).pack(fill=tk.X, pady=3)
        ttk.Button(inspector, text="Set as starting room", command=self.make_start_room).pack(fill=tk.X, pady=2)
        ttk.Button(inspector, text="Remove from project", command=self.remove_selected).pack(fill=tk.X)
        self.start_label = ttk.Label(inspector, text="Starting room: none")
        self.start_label.pack(anchor=tk.W, pady=(4, 0))

        self.thumb_label = ttk.Label(panel, text="No photo selected")
        self.thumb_label.pack(anchor=tk.W, pady=4)
        self.views_list = tk.Listbox(panel, exportselection=False, height=4)
        self.views_list.pack(fill=tk.X)
        self.views_list.bind("<<ListboxSelect>>", self.on_view_select)
        self.save_label = ttk.Label(panel, text="No project")
        self.save_label.pack(anchor=tk.W, pady=(6, 0))

    def _bind(self) -> None:
        file_menu = self.app.file_menu
        file_menu.insert_command(0, label="New project…", command=self.new_project)
        file_menu.insert_command(1, label="Open project…", command=self.open_project)
        file_menu.insert_command(2, label="Save project", command=self.save_now)
        file_menu.insert_command(3, label="Import photos…", command=self.import_dialog)
        file_menu.insert_command(4, label="Import HTML export…", command=self.import_html)
        file_menu.insert_separator(5)
        self.app.root.bind("<Control-z>", self.undo)
        self.app.root.bind("<Control-y>", self.redo)
        self.app.root.bind("<Control-s>", lambda _e: self.save_now())

    def _enable_drop(self) -> None:
        try:
            self.app.canvas.drop_target_register("DND_Files")
            self.app.canvas.dnd_bind("<<Drop>>", self.on_drop)
        except Exception:
            pass
        self.app.canvas.bind("<Leave>", lambda _e: self.hide_tip(), add="+")

    def on_drop(self, event) -> None:
        paths = self.app.root.tk.splitlist(event.data)
        self.import_paths(list(paths))

    def current_area(self) -> str:
        if not self.project:
            return "bowen-park"
        name = self.app.area_choice.get()
        for area in self.project["areas"]:
            if area["name"] == name or area["id"] == name:
                return area["id"]
        return self.project["areas"][0]["id"]

    def new_project(self) -> None:
        folder = filedialog.askdirectory(title="Choose a project folder")
        if not folder:
            return
        self.project_path = os.path.join(folder, "world.project.json")
        self.project = new_project()
        self._undo.clear()
        self._redo.clear()
        self.save_now()
        self.refresh()

    def open_project(self) -> None:
        path = filedialog.askopenfilename(
            title="Open project", filetypes=[("Project", "*.json"), ("All files", "*.*")]
        )
        if not path:
            return
        self.load_from(path)

    def load_from(self, path: str) -> None:
        self.project = load_project(path)
        self.project_path = path
        self._undo.clear()
        self._redo.clear()
        self.selected_room = None
        self.selected_media = None
        self.refresh()
        self.save_label.config(text="Opened")

    def push_undo(self) -> None:
        if self.project is None:
            return
        self._undo.append(copy.deepcopy(self.project))
        self._redo.clear()
        if len(self._undo) > 40:
            self._undo.pop(0)

    def undo(self, _event=None):
        if not self._undo:
            return
        self._redo.append(copy.deepcopy(self.project))
        self.project = self._undo.pop()
        self.refresh()
        self.schedule_save()
        return "break"

    def redo(self, _event=None):
        if not self._redo:
            return
        self._undo.append(copy.deepcopy(self.project))
        self.project = self._redo.pop()
        self.refresh()
        self.schedule_save()
        return "break"

    def schedule_save(self) -> None:
        if self._autosave_job is not None:
            self.app.root.after_cancel(self._autosave_job)
        self.save_label.config(text="Unsaved")
        self._autosave_job = self.app.root.after(AUTOSAVE_MS, self.save_now)

    def save_now(self) -> None:
        self._autosave_job = None
        if not self.project or not self.project_path:
            return
        save_project(self.project_path, self.project)
        self.save_label.config(text="Saved")

    def cache_dir(self) -> str:
        return os.path.join(os.path.dirname(self.project_path), "cache", "thumbnails")

    def import_dialog(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Import photos",
            filetypes=[("Photos", "*.jpg *.jpeg *.heic *.heif"), ("All files", "*.*")],
        )
        if paths:
            self.import_paths(list(paths))

    def import_folder(self) -> None:
        folder = filedialog.askdirectory(title="Import a photo folder")
        if folder:
            self.import_paths([folder])

    def import_paths(self, paths: list[str]) -> None:
        if not self.project:
            messagebox.showinfo("No project", "Create or open a project before importing photos.")
            return
        photos = collect_photos(paths)
        if not photos:
            return
        self.push_undo()
        for source in photos:
            stored = source
            if self.copy_photos.get():
                stored = copy_into_project(self.project_path, source)
            add_media_from_file(self.project, source, stored)
        self.refresh()
        self.schedule_save()

    def import_html(self) -> None:
        if not self.project:
            messagebox.showinfo("No project", "Create or open a project first.")
            return
        path = filedialog.askopenfilename(title="Import HTML export", filetypes=[("JSON", "*.json")])
        if not path:
            return
        self.push_undo()
        result = import_html_export(self.project, path, self.current_area())
        self.refresh()
        self.schedule_save()
        messagebox.showinfo("Imported", f"Created {result['rooms']} rooms from {result['file']}.")

    def marker_at(self, x: float, y: float):
        if not self.project:
            return None
        best = None
        best_d = 16.0
        for media in self.project["media"]:
            position = media_position(media)
            if not position:
                continue
            mx, my = self.app.world_to_screen(position[0], position[1])
            dist = ((mx - x) ** 2 + (my - y) ** 2) ** 0.5
            if dist <= best_d:
                best = media
                best_d = dist
        return best

    def select_media(self, media_id: str, centre: bool = False) -> None:
        if not self.project:
            return
        media = find_media(self.project, media_id)
        if media is None:
            return
        self.selected_media = media_id
        room = room_for_media(self.project, media_id)
        self.selected_room = room["id"] if room else None
        if room:
            self.notebook.select(0)
            index = self.project["rooms"].index(room)
            self.room_list.selection_clear(0, tk.END)
            self.room_list.selection_set(index)
            self.room_list.see(index)
            self.fill_inspector(room)
            self.refresh_views(room)
            for view_index, view in enumerate(room["views"]):
                if view["media"] == media_id:
                    self.views_list.selection_clear(0, tk.END)
                    self.views_list.selection_set(view_index)
                    break
        else:
            self.notebook.select(1)
            unassigned = unassigned_media(self.project)
            for index, item in enumerate(unassigned):
                if item["id"] == media_id:
                    self.unassigned_list.selection_clear(0, tk.END)
                    self.unassigned_list.selection_set(index)
                    self.unassigned_list.see(index)
                    break
        self.show_thumb(media)
        position = media_position(media)
        if centre and position:
            self.app.center_e, self.app.center_n = position
        self.app.redraw()

    def handle_click(self, x: float, y: float) -> bool:
        if not self.project:
            return False
        media = self.marker_at(x, y)
        if media is not None and self.tool.get() in ("pan", "assign"):
            self.select_media(media["id"], centre=False)
            if self.tool.get() == "assign":
                self.selected_media = media["id"]
            return True
        if self.tool.get() == "pan":
            return False
        easting, northing = self.app.screen_to_world(x, y)
        if self.tool.get() == "place":
            self.place_at(easting, northing)
            return True
        if self.tool.get() == "assign":
            self.assign_at(easting, northing)
            return True
        if self.tool.get() == "convert":
            self.convert_at(easting, northing)
            return True
        return False

    def _snap(self, easting: float, northing: float) -> list[float]:
        if not self.snap_cells.get():
            return [easting, northing]
        grid = self.project["grid"]
        q, r = point_to_hex(easting, northing, grid["cellSizeM"], grid["originE"], grid["originN"])
        return list(hex_centre(q, r, grid["cellSizeM"], grid["originE"], grid["originN"]))

    def place_at(self, easting: float, northing: float) -> None:
        name = simpledialog.askstring("Place room", "Room name:", parent=self.app.root)
        if not name:
            return
        self.push_undo()
        room = place_room(self.project, name, self._snap(easting, northing), self.current_area())
        self.selected_room = room["id"]
        self.refresh()
        self.schedule_save()

    def add_area(self) -> None:
        if not self.project:
            return
        name = simpledialog.askstring("Add area", "Area name:", parent=self.app.root)
        if not name:
            return
        area_id = "".join(ch.lower() if ch.isalnum() else "-" for ch in name).strip("-")
        if not area_id:
            return
        self.push_undo()
        self.project["areas"].append({"id": area_id, "name": name, "code": area_id[:2]})
        self.refresh()
        self.schedule_save()

    def add_fast_travel_room(self) -> None:
        if not self.project:
            return
        name = simpledialog.askstring("Fast-travel room", "Room name:", parent=self.app.root)
        if not name:
            return
        self.push_undo()
        room = place_room(self.project, name, None, self.current_area(), "fast_travel_only")
        self.selected_room = room["id"]
        self.refresh()
        self.schedule_save()

    def assign_at(self, easting: float, northing: float) -> None:
        media_id = self.selected_media
        if not media_id:
            return
        room = self.room_near(easting, northing)
        self.push_undo()
        media = find_media(self.project, media_id)
        if room is None:
            room = place_room(
                self.project,
                media.get("label") or "Room",
                self._snap(easting, northing),
                self.current_area(),
            )
        if media.get("capturePosition") is None:
            media["capturePosition"] = [easting, northing]
            media["correctionM"] = [0, 0]
        add_view(self.project, room, media_id)
        self.selected_room = room["id"]
        self.selected_media = None
        self.refresh()
        self.schedule_save()

    def convert_at(self, easting: float, northing: float) -> None:
        grid = self.project["grid"]
        cell = point_to_hex(easting, northing, grid["cellSizeM"], grid["originE"], grid["originN"])
        room = None
        for item in self.project["rooms"]:
            if item.get("position") and point_to_hex(
                item["position"][0], item["position"][1], grid["cellSizeM"], grid["originE"], grid["originN"]
            ) == cell:
                room = item
                break
        self.push_undo()
        if room:
            if self.project.get("startRoom") == room["id"]:
                messagebox.showinfo("Starting room", "Choose another starting room before converting this one to filler.")
                self._undo.pop()
                return
            convert_room_to_filler(self.project, room["id"])
        else:
            convert_filler_to_room(self.project, [easting, northing], self.current_area())
        self.refresh()
        self.schedule_save()

    def room_near(self, easting: float, northing: float):
        best = None
        best_d = 25.0 / max(self.app.metres_per_pixel, 0.01) * self.app.metres_per_pixel
        # 18 screen pixels, converted to metres.
        limit = 18.0 * self.app.metres_per_pixel
        for room in self.project["rooms"]:
            if not room.get("position"):
                continue
            dist = ((room["position"][0] - easting) ** 2 + (room["position"][1] - northing) ** 2) ** 0.5
            if dist <= limit and (best is None or dist < best_d):
                best = room
                best_d = dist
        return best

    def on_room_select(self, _event=None) -> None:
        selection = self.room_list.curselection()
        if not selection or not self.project:
            return
        room = self.project["rooms"][selection[0]]
        self.selected_room = room["id"]
        self.selected_media = None
        self.fill_inspector(room)
        self.refresh_views(room)
        if room.get("position"):
            self.app.center_e, self.app.center_n = room["position"]
            self.app.redraw()

    def on_unassigned_select(self, _event=None) -> None:
        selection = self.unassigned_list.curselection()
        if not selection or not self.project:
            return
        media = unassigned_media(self.project)[selection[0]]
        self.select_media(media["id"], centre=True)

    def on_view_select(self, _event=None) -> None:
        room = find_room(self.project, self.selected_room) if self.project and self.selected_room else None
        selection = self.views_list.curselection()
        if not room or not selection:
            return
        view = room["views"][selection[0]]
        self.heading_var.set("" if view.get("headingDeg") is None else str(view["headingDeg"]))
        media = find_media(self.project, view["media"])
        if media:
            self.select_media(media["id"], centre=True)

    def fill_inspector(self, room: dict) -> None:
        self.name_var.set(room.get("name") or "")
        area_name = room.get("area")
        for area in self.project["areas"]:
            if area["id"] == room.get("area"):
                area_name = area["name"]
        self.area_var.set(area_name)
        self.fast_var.set(room.get("fast_travel") or "none")
        if room.get("views"):
            heading = room["views"][0].get("headingDeg")
            self.heading_var.set("" if heading is None else str(heading))

    def apply_inspector(self) -> None:
        if not self.project or not self.selected_room:
            return
        room = find_room(self.project, self.selected_room)
        if room is None:
            return
        self.push_undo()
        room["name"] = self.name_var.get().strip() or room["name"]
        for area in self.project["areas"]:
            if area["name"] == self.area_var.get() or area["id"] == self.area_var.get():
                room["area"] = area["id"]
        if self.fast_var.get() in FAST_TRAVEL_MODES:
            if (
                self.project.get("startRoom") == room["id"]
                and self.fast_var.get() == "fast_travel_only"
            ):
                messagebox.showinfo("Starting room", "The starting room cannot be fast-travel only.")
                self._undo.pop()
                return
            room["fast_travel"] = self.fast_var.get()
        text = self.heading_var.get().strip()
        if room["views"]:
            selection = self.views_list.curselection()
            view = room["views"][selection[0] if selection else 0]
            if text == "":
                set_view_heading(view, None)
            else:
                set_view_heading(view, float(text))
        self.refresh()
        self.schedule_save()

    def make_start_room(self) -> None:
        if not self.project or not self.selected_room:
            return
        room = find_room(self.project, self.selected_room)
        error = start_room_error(room)
        if error:
            messagebox.showinfo("Starting room", error)
            return
        current = self.project.get("startRoom")
        if current and current != room["id"]:
            previous = find_room(self.project, current)
            previous_name = previous["name"] if previous else current
            if not messagebox.askyesno(
                "Starting room",
                f"Move the starting location from {previous_name} to {room['name']}?",
            ):
                return
        self.push_undo()
        set_start_room(self.project, room["id"])
        self.refresh()
        self.schedule_save()

    def remove_selected(self) -> None:
        if not self.project:
            return
        if self.selected_room:
            self.push_undo()
            remove_room(self.project, self.selected_room)
            self.selected_room = None
            self.refresh()
            self.schedule_save()
            return
        if self.selected_media:
            self.push_undo()
            self.project["media"] = [item for item in self.project["media"] if item["id"] != self.selected_media]
            self.selected_media = None
            self.refresh()
            self.schedule_save()

    def show_thumb(self, media: dict) -> None:
        path = resolve_media_path(self.project_path, media["source"])
        thumb = ensure_thumbnail(path, self.cache_dir(), media["id"])
        if not thumb:
            self.thumb_label.config(text=media.get("label") or media["id"], image="")
            return
        image = Image.open(thumb)
        photo = ImageTk.PhotoImage(image)
        self._thumbs[media["id"]] = photo
        self.thumb_label.config(image=photo, text="")

    def refresh(self) -> None:
        self.room_list.delete(0, tk.END)
        self.unassigned_list.delete(0, tk.END)
        if not self.project:
            return
        self.area_box.config(values=[area["name"] for area in self.project["areas"]])
        start = self.project.get("startRoom")
        start_room = find_room(self.project, start) if start else None
        self.start_label.config(
            text="Starting room: " + (start_room["name"] if start_room else "none")
        )
        for room in self.project["rooms"]:
            cell = room_cell(self.project, room) or "no position"
            mark = "  START" if room["id"] == start else ""
            self.room_list.insert(tk.END, f"{room['id']}  {room['name']}  {cell}{mark}")
        for media in unassigned_media(self.project):
            flag = "" if media.get("gps") or media.get("capturePosition") else "  (no GPS)"
            self.unassigned_list.insert(tk.END, f"{media['id']}  {media.get('label')}{flag}")
        room = find_room(self.project, self.selected_room) if self.selected_room else None
        if room:
            self.fill_inspector(room)
            self.refresh_views(room)
        self.app.redraw()

    def refresh_views(self, room: dict) -> None:
        self.views_list.delete(0, tk.END)
        for index, view in enumerate(room.get("views", []), start=1):
            heading = "unset" if view.get("headingDeg") is None else f"{view['headingDeg']:.0f}°"
            direction = view.get("direction") or ""
            self.views_list.insert(tk.END, f"{index:02d}  {direction}  {heading}  {view['id']}")

    def hide_tip(self) -> None:
        self._hover_id = None
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
            self._tip_photo = None

    def hover(self, x: float, y: float, x_root: int, y_root: int) -> None:
        media = self.marker_at(x, y)
        media_id = media["id"] if media else None
        if media_id == self._hover_id:
            if self._tip is not None:
                self._tip.geometry(f"+{x_root + 16}+{y_root + 12}")
            return
        self.hide_tip()
        if media is None:
            return
        self._hover_id = media_id
        tip = tk.Toplevel(self.app.root)
        tip.wm_overrideredirect(True)
        tip.geometry(f"+{x_root + 16}+{y_root + 12}")
        name = media.get("label") or media["id"]
        room = room_for_media(self.project, media_id)
        caption = name if room is None else f"{name}  ·  {room['name']}"
        tk.Label(tip, text=caption, background="#1c242c", foreground="#f4f7fb", padx=6, pady=3).pack()
        path = resolve_media_path(self.project_path, media["source"])
        thumb = ensure_thumbnail(path, self.cache_dir(), media_id)
        if thumb:
            image = Image.open(thumb)
            self._tip_photo = ImageTk.PhotoImage(image)
            tk.Label(tip, image=self._tip_photo, background="#1c242c").pack(padx=4, pady=(0, 4))
        self._tip = tip

    def draw(self) -> None:
        if not self.project or not self.app.pyramid:
            return
        import math

        grid = self.project["grid"]
        canvas = self.app.canvas
        for q, r in derived_filler_cells(self.project):
            easting, northing = hex_centre(q, r, grid["cellSizeM"], grid["originE"], grid["originN"])
            x, y = self.app.world_to_screen(easting, northing)
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, outline=FILLER_COLOUR)
        start_id = self.project.get("startRoom")
        for room in self.project["rooms"]:
            if not room.get("position"):
                continue
            x, y = self.app.world_to_screen(room["position"][0], room["position"][1])
            if room["id"] == start_id:
                canvas.create_oval(x - 16, y - 16, x + 16, y + 16, outline="#ffffff", width=3)
                canvas.create_oval(x - 11, y - 11, x + 11, y + 11, fill="#7CFF6B", outline="#102010", width=2)
                canvas.create_text(x, y - 22, text="START", fill="#eaffea", anchor=tk.S)
            else:
                canvas.create_oval(x - 6, y - 6, x + 6, y + 6, fill=ROOM_COLOUR, outline="#141414")
            canvas.create_text(x + 10, y - 10, text=room["name"], fill="#ffe1ae", anchor=tk.SW)
        assigned = set()
        for room in self.project["rooms"]:
            for view in room.get("views", []):
                assigned.add(view["media"])
        for media in self.project["media"]:
            position = media_position(media)
            if not position:
                continue
            x, y = self.app.world_to_screen(position[0], position[1])
            selected = media["id"] == self.selected_media
            fill = "#ff9f1c" if media["id"] in assigned else "#3ec6ff"
            canvas.create_oval(x - 13, y - 13, x + 13, y + 13, fill="#ffffff", outline="")
            canvas.create_oval(x - 10, y - 10, x + 10, y + 10, fill="#111418", outline="")
            canvas.create_oval(
                x - 8,
                y - 8,
                x + 8,
                y + 8,
                fill=fill,
                outline="#ffe08a" if selected else "#ffffff",
                width=3 if selected else 2,
            )
            heading = media_heading(self.project, media["id"])
            if heading is not None:
                angle = math.radians(heading)
                tip_x = x + 26 * math.sin(angle)
                tip_y = y - 26 * math.cos(angle)
                left = angle + math.radians(150)
                right = angle - math.radians(150)
                canvas.create_polygon(
                    tip_x,
                    tip_y,
                    x + 8 * math.sin(left),
                    y - 8 * math.cos(left),
                    x + 8 * math.sin(right),
                    y - 8 * math.cos(right),
                    fill=fill,
                    outline="#111418",
                )
            if self.show_labels.get() or selected:
                canvas.create_text(
                    x + 16,
                    y + 14,
                    text=media.get("label") or media["id"],
                    fill="#ffffff",
                    anchor=tk.NW,
                )
