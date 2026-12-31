# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Project editing: rooms, photos, views, paths and undo."""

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
from app.export import export_world, posterize_image, render_reference
from app.geo import format_distance, format_metres_feet, utm_to_latlon
from app.validate import export_blocked, validate_project
from app.grid import hex_centre, hex_id, point_to_hex, square_id
from app.paths import (
    PATH_TYPES,
    add_path,
    attach_end,
    build_path_cell_index,
    cell_of_point,
    detach_end,
    distance_to_segment,
    end_position,
    find_path,
    move_free_end,
    path_block_reason,
    path_length_m,
    path_points,
    refresh_all_paths,
    refresh_path_metrics,
    remove_path,
    reverse_path,
    segment_length,
    true_bearing_deg,
)

ROOM_COLOUR = "#ffb347"
PHOTO_COLOUR = "#4dd2ff"
FILLER_COLOUR = "#8a99a8"
AUTOSAVE_MS = 800


def tempfile_dir() -> str:
    import tempfile

    return tempfile.gettempdir()


class TreeList:
    """Listbox-shaped wrapper around a Treeview with name and count columns."""

    def __init__(self, parent, selectmode="browse"):
        self.tree = ttk.Treeview(parent, columns=("name", "count"), show="headings", selectmode=selectmode, height=8)
        self.tree.heading("name", text="Name")
        self.tree.heading("count", text="Count")
        self.tree.column("name", width=180)
        self.tree.column("count", width=70)
        self._rows = []
        self._ids = []

    def pack(self, **kwargs):
        self.tree.pack(**kwargs)

    def bind(self, sequence, callback):
        self.tree.bind(sequence, callback)

    def delete(self, _start, _end=None):
        self.tree.delete(*self.tree.get_children())
        self._rows = []
        self._ids = []

    def insert(self, _index, text):
        parts = str(text).split("  ", 1)
        name = parts[1] if len(parts) > 1 else parts[0]
        count = parts[0]
        self.insert_row(name, count, "")

    def insert_row(self, name, count, item_id=""):
        iid = str(len(self._rows))
        self._rows.append(name)
        self._ids.append(item_id)
        self.tree.insert("", tk.END, iid=iid, values=(name, count))

    def item_id(self, index):
        if 0 <= int(index) < len(self._ids):
            return self._ids[int(index)]
        return ""

    def curselection(self):
        return tuple(int(iid) for iid in self.tree.selection())

    def selection_clear(self, _start, _end=None):
        self.tree.selection_remove(*self.tree.selection())

    def selection_set(self, index):
        if index == tk.END:
            index = len(self._rows) - 1
        if 0 <= int(index) < len(self._rows):
            self.tree.selection_set(str(int(index)))

    def see(self, index):
        if 0 <= int(index) < len(self._rows):
            self.tree.see(str(int(index)))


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
        self.selected_path = None
        self.selected_bend = None
        self.selected_view_id = None
        self.active_kind = None
        self.pending_media = []
        self._heading_drag = False
        self._field_snapshot = {}
        self._drag_armed = False
        self.path_from = None
        self.path_start_point = None
        self.path_bends = []
        self.measure_points = []
        self.info_cell = None
        self._path_cell_index = {}
        self._end_drag = None
        self.chain_paths = tk.BooleanVar(value=False)
        self.path_two_way = tk.BooleanVar(value=True)
        self.path_type = tk.StringVar(value="trail")
        self.exit_label_var = tk.StringVar()
        self.return_label_var = tk.StringVar()
        self._bend_drag = None
        self._room_drag = None
        self._drag_undo = False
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
        toolbar = ttk.Frame(self.app.root, padding=2)
        toolbar.pack(side=tk.TOP, fill=tk.X, before=self.app.panes)
        for value, label in (
            ("pan", "Select"),
            ("place", "Place room"),
            ("path", "Draw path"),
            ("measure", "Measure"),
            ("info", "Info"),
            ("assign", "Assign photo"),
        ):
            ttk.Radiobutton(toolbar, text=label, variable=self.tool, value=value).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Import photos…", command=self.import_dialog).pack(side=tk.LEFT, padx=6)
        ttk.Button(toolbar, text="Finish open", command=self.finish_open_path).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Undo point", command=self.undo_draft_node).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Cancel", command=self.cancel_draft).pack(side=tk.LEFT)

        panel = ttk.Frame(self.app.sidebar, padding=6)
        panel.pack(fill=tk.BOTH, expand=True)
        notebook = ttk.Notebook(panel)
        self.notebook = notebook
        notebook.pack(fill=tk.BOTH, expand=True)
        rooms_tab = ttk.Frame(notebook)
        unassigned_tab = ttk.Frame(notebook)
        paths_tab = ttk.Frame(notebook)
        notebook.add(rooms_tab, text="Rooms")
        notebook.add(unassigned_tab, text="Unassigned")
        notebook.add(paths_tab, text="Paths")
        self.room_list = TreeList(rooms_tab)
        self.room_list.pack(fill=tk.BOTH, expand=True)
        self.room_list.bind("<<ListboxSelect>>", self.on_room_select)
        self.unassigned_list = TreeList(unassigned_tab, selectmode="extended")
        self.unassigned_list.pack(fill=tk.BOTH, expand=True)
        self.unassigned_list.bind("<<ListboxSelect>>", self.on_unassigned_select)
        self.path_list = TreeList(paths_tab)
        self.path_list.pack(fill=tk.BOTH, expand=True)
        self.path_list.bind("<<ListboxSelect>>", self.on_path_select)
        for listing, kind in (
            (self.room_list, "room"),
            (self.unassigned_list, "photo"),
            (self.path_list, "path"),
        ):
            listing.tree.bind("<Double-Button-1>", lambda _e, target=kind: self.frame_list_item(target))
            listing.tree.bind("<f>", lambda _e: self.app.frame_selection())
            listing.tree.bind("<F>", lambda _e: self.app.frame_selection())
        self.details_label = ttk.Label(panel, text="", wraplength=280)
        self.details_label.pack(anchor=tk.W, pady=(2, 0))
        self.create_here_button = ttk.Button(panel, text="Create room here", command=self.create_room_here)

        self.name_var = tk.StringVar()
        self.area_var = tk.StringVar()
        self.fast_var = tk.StringVar(value="unlock_on_visit")
        self.heading_var = tk.StringVar()
        self.elevation_var = tk.StringVar()
        self.context_holder = ttk.Frame(panel)
        self.context_holder.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        self.context_frames = {}

        empty = ttk.LabelFrame(self.context_holder, text="Selection", padding=4)
        self.hint_label = ttk.Label(empty, text="Select a room, path, photo or cell.", wraplength=280)
        self.hint_label.pack(anchor=tk.W)
        self.path_status = ttk.Label(empty, text="", wraplength=280)
        self.path_status.pack(anchor=tk.W)
        ttk.Checkbutton(empty, text="Chain paths", variable=self.chain_paths).pack(anchor=tk.W)
        self.context_frames["empty"] = empty

        room_frame = ttk.LabelFrame(self.context_holder, text="Room", padding=4)
        ttk.Label(room_frame, text="Name").pack(anchor=tk.W)
        ttk.Entry(room_frame, textvariable=self.name_var).pack(fill=tk.X)
        ttk.Label(room_frame, text="Area").pack(anchor=tk.W)
        self.area_box = ttk.Combobox(room_frame, textvariable=self.area_var, state="readonly")
        self.area_box.pack(fill=tk.X)
        ttk.Label(room_frame, text="Travel").pack(anchor=tk.W)
        ttk.Combobox(room_frame, textvariable=self.fast_var, values=FAST_TRAVEL_MODES, state="readonly").pack(fill=tk.X)
        self.start_label = ttk.Label(room_frame, text="Starting room: none")
        self.start_label.pack(anchor=tk.W, pady=(4, 0))
        ttk.Button(room_frame, text="Set as starting room", command=self.make_start_room).pack(fill=tk.X, pady=2)
        ttk.Button(room_frame, text="Delete room", command=self.delete_room).pack(fill=tk.X, pady=1)
        self.context_frames["room"] = room_frame

        path_frame = ttk.LabelFrame(self.context_holder, text="Path", padding=4)
        self.path_ends_label = ttk.Label(path_frame, text="", wraplength=280)
        self.path_ends_label.pack(anchor=tk.W)
        ttk.Label(path_frame, text="Type").pack(anchor=tk.W)
        ttk.Combobox(path_frame, textvariable=self.path_type, values=PATH_TYPES).pack(fill=tk.X)
        ttk.Label(path_frame, text="Direction").pack(anchor=tk.W)
        ttk.Checkbutton(path_frame, text="Two-way", variable=self.path_two_way).pack(anchor=tk.W)
        ttk.Label(path_frame, text="Exit label").pack(anchor=tk.W)
        ttk.Entry(path_frame, textvariable=self.exit_label_var).pack(fill=tk.X)
        ttk.Label(path_frame, text="Return label").pack(anchor=tk.W)
        ttk.Entry(path_frame, textvariable=self.return_label_var).pack(fill=tk.X)
        ttk.Button(path_frame, text="Delete path", command=self.delete_path).pack(fill=tk.X, pady=2)
        self.context_frames["path"] = path_frame

        view_frame = ttk.LabelFrame(self.context_holder, text="View", padding=4)
        self.view_label = ttk.Label(view_frame, text="", wraplength=280)
        self.view_label.pack(anchor=tk.W)
        ttk.Label(view_frame, text="Heading (degrees)").pack(anchor=tk.W)
        ttk.Entry(view_frame, textvariable=self.heading_var).pack(fill=tk.X)
        ttk.Button(view_frame, text="Unassign view", command=self.unassign_view).pack(fill=tk.X, pady=2)
        self.context_frames["view"] = view_frame

        photo_frame = ttk.LabelFrame(self.context_holder, text="Photo", padding=4)
        self.photo_label = ttk.Label(photo_frame, text="", wraplength=280)
        self.photo_label.pack(anchor=tk.W)
        ttk.Button(photo_frame, text="Remove photo from project", command=self.remove_photo).pack(fill=tk.X, pady=2)
        self.context_frames["photo"] = photo_frame

        info = ttk.LabelFrame(self.context_holder, text="Cell info", padding=4)
        self.info_text = tk.Text(info, height=6, wrap=tk.WORD, width=28)
        self.info_text.pack(fill=tk.X)
        self.info_text.config(state=tk.DISABLED)
        self.info_rooms = tk.Listbox(info, exportselection=False, height=2)
        self.info_rooms.pack(fill=tk.X)
        self.info_paths = tk.Listbox(info, exportselection=False, height=2)
        self.info_paths.pack(fill=tk.X)
        self.info_photos = tk.Listbox(info, exportselection=False, height=2)
        self.info_photos.pack(fill=tk.X)
        self.info_rooms.bind("<<ListboxSelect>>", self.on_info_room)
        self.info_paths.bind("<<ListboxSelect>>", self.on_info_path)
        self.info_photos.bind("<<ListboxSelect>>", self.on_info_photo)
        self.info_convert = ttk.Frame(info)
        self.info_convert.pack(fill=tk.X)
        self.context_frames["info"] = info
        self._info_room_ids = []
        self._info_path_ids = []
        self._info_photo_ids = []

        self.field_error = ttk.Label(panel, text="", wraplength=280)
        self.field_error.pack(anchor=tk.W)
        self.validation_list = tk.Listbox(panel, exportselection=False, height=3)
        self.validation_list.bind("<<ListboxSelect>>", self.on_validation_select)
        self._validation_issues = []
        self.show_context("empty")

        strip = self.app.thumb_strip
        self.thumb_label = ttk.Label(strip, text="No photo selected")
        self.thumb_label.pack(side=tk.LEFT, padx=6)
        self.compass_label = ttk.Label(strip, text="")
        self.compass_label.pack(side=tk.LEFT, padx=4)
        self.views_list = tk.Listbox(strip, exportselection=False, height=3)
        self.views_list.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.views_list.bind("<<ListboxSelect>>", self.on_view_select)
        ttk.Button(strip, text="Unassign", command=self.unassign_view).pack(side=tk.RIGHT, padx=4)
        ttk.Button(strip, text="Hide views", command=self.toggle_strip).pack(side=tk.RIGHT)

        status = ttk.Frame(self.app.root)
        status.pack(side=tk.BOTTOM, fill=tk.X)
        self.next_action = ttk.Label(status, text="Open a project")
        self.next_action.pack(side=tk.LEFT, padx=8)
        self.save_label = ttk.Label(status, text="No project")
        self.save_label.pack(side=tk.LEFT, padx=8)
        self.issue_label = ttk.Label(status, text="0 issues")
        self.issue_label.pack(side=tk.LEFT, padx=8)
        self.issue_label.bind("<Button-1>", lambda _e: self.show_validation_results())

    def show_context(self, kind: str) -> None:
        for frame in self.context_frames.values():
            frame.pack_forget()
        frame = self.context_frames.get(kind) or self.context_frames["empty"]
        frame.pack(fill=tk.BOTH, expand=True)
        if kind == "photo":
            self.create_here_button.pack(fill=tk.X, pady=(2, 0))
        else:
            self.create_here_button.pack_forget()
        self.context_kind = kind

    def toggle_strip(self) -> None:
        if self.app.thumb_strip.winfo_ismapped():
            self.app.thumb_strip.pack_forget()
        else:
            self.app.thumb_strip.pack(side=tk.BOTTOM, fill=tk.X)

    def _bind(self) -> None:
        file_menu = self.app.file_menu
        file_menu.insert_command(0, label="New project…", command=self.new_project)
        file_menu.insert_command(1, label="Open project…", command=self.open_project)
        file_menu.insert_command(2, label="Save project", command=self.save_now)
        file_menu.insert_command(3, label="Import photos…", command=self.import_dialog)
        file_menu.insert_command(4, label="Import HTML export…", command=self.import_html)
        file_menu.insert_command(5, label="Validate project", command=self.run_validation)
        file_menu.insert_command(6, label="Export game world…", command=self.export_dialog)
        file_menu.insert_separator(7)
        self.app.canvas.bind("<Control-z>", self.undo)
        self.app.canvas.bind("<Control-y>", self.redo)
        self.app.root.bind("<Control-s>", lambda _e: self.save_now())
        self.app.root.bind("<Escape>", self.on_escape)
        self.app.canvas.bind("<Return>", self.finish_open_path)
        self.app.canvas.bind("<Delete>", self.on_delete)
        self.app.canvas.bind("<BackSpace>", self.on_backspace)
        self.app.canvas.bind("<Double-Button-1>", self.on_double_click)
        for widget_name in ("name_var",):
            pass
        self.app.root.after(0, self._bind_field_commits)

    def _enable_drop(self) -> None:
        try:
            self.app.canvas.drop_target_register("DND_Files")
            self.app.canvas.dnd_bind("<<Drop>>", self.on_drop)
            self.app.thumb_strip.drop_target_register("DND_Files")
            self.app.thumb_strip.dnd_bind("<<Drop>>", self.on_strip_drop)
        except Exception:
            pass
        self.app.canvas.bind("<Leave>", lambda _e: self.hide_tip(), add="+")

    def on_drop(self, event) -> None:
        paths = list(self.app.root.tk.splitlist(event.data))
        easting, northing = self.app.screen_to_world(getattr(event, "x", 0), getattr(event, "y", 0))
        room = self.room_near(easting, northing) if self.project else None
        self.drop_photos(paths, room)

    def on_strip_drop(self, event) -> None:
        paths = list(self.app.root.tk.splitlist(event.data))
        room = find_room(self.project, self.selected_room) if self.project and self.selected_room else None
        self.drop_photos(paths, room)

    def drop_photos(self, paths: list[str], room) -> None:
        if not self.project:
            messagebox.showinfo("No project", "Create or open a project before importing photos.")
            return
        photos = collect_photos(paths)
        if not photos:
            return
        self.push_undo()
        added = []
        for source in photos:
            stored = source
            if self.copy_photos.get() and self.project_path:
                stored = copy_into_project(self.project_path, source)
            added.append(add_media_from_file(self.project, source, stored)["id"])
        if room is not None:
            for media_id in added:
                add_view(self.project, room, media_id)
            self.selected_room = room["id"]
            self.pending_media = []
        self.refresh()
        self.schedule_save()
        if room is None:
            self.select_next_unassigned()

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
        dest = os.path.join(folder, "world.project.json")
        if os.path.isfile(dest):
            choice = messagebox.askyesnocancel(
                "Project exists",
                "This folder already has a project. Open the existing project?",
            )
            if choice is None:
                return
            if choice:
                self._flush_pending()
                self.load_from(dest)
                return
            folder = filedialog.askdirectory(title="Choose another folder")
            if not folder:
                return
            dest = os.path.join(folder, "world.project.json")
            if os.path.isfile(dest):
                messagebox.showinfo("Project exists", "That folder already has a project. Open it or choose another folder.")
                return
        self._flush_pending()
        self.project_path = dest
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
        self._flush_pending()
        self.project = load_project(path)
        self.app.sync_grid_from_project(self.project)
        self.project_path = path
        self.app.apply_view_settings(self.project)
        self._undo.clear()
        self._redo.clear()
        self.selected_room = None
        self.selected_media = None
        self.selected_path = None
        self.path_from = None
        self.path_start_point = None
        self.path_bends = []
        self.measure_points = []
        self.info_cell = None
        self.refresh()
        self.save_label.config(text="Opened")

    def push_undo(self) -> None:
        if self.project is None:
            return
        self._undo.append(copy.deepcopy(self.project))
        self._redo.clear()
        if len(self._undo) > 40:
            self._undo.pop(0)

    def drawing_path(self) -> bool:
        return self.path_from is not None or self.path_start_point is not None

    def undo_draft_node(self) -> None:
        if self.path_bends:
            self.path_bends.pop()
        else:
            self.path_from = None
            self.path_start_point = None
        count = len(self.path_bends)
        if self.drawing_path():
            self.path_status.config(text=f"{count} bend(s). Undo last point removes the last node. Enter finishes an open end.")
        else:
            self.path_status.config(text="Path drawing cancelled.")
        self.app.redraw()

    def undo(self, _event=None):
        if self.drawing_path():
            self.undo_draft_node()
            return "break"
        if not self._undo:
            return
        self._redo.append(copy.deepcopy(self.project))
        self.project = self._undo.pop()
        self.refresh()
        self.schedule_save()
        return "break"

    def redo(self, _event=None):
        if self.drawing_path():
            return "break"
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
        self.save_label.config(text="Editing")
        self._autosave_job = self.app.root.after(AUTOSAVE_MS, self.save_now)

    def save_now(self) -> None:
        self._autosave_job = None
        if not self.app.root.winfo_exists():
            return
        if not self.project or not self.project_path:
            return
        if not self.commit_fields():
            self.save_label.config(text="Save failed")
            return
        self.save_label.config(text="Saving…")
        try:
            save_project(self.project_path, self.project)
        except OSError:
            self.save_label.config(text="Save failed")
            return
        self.save_label.config(text="Saved")

    def cache_dir(self) -> str:
        folder = os.path.dirname(self.project_path) if self.project_path else tempfile_dir()
        return os.path.join(folder, "cache", "thumbnails")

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
        self.commit_fields()
        self.selected_media = media_id
        room = room_for_media(self.project, media_id)
        self.selected_room = room["id"] if room else None
        self.selected_path = None
        self.active_kind = "view" if room else "photo"
        self.selected_view_id = None
        if room:
            for view in room["views"]:
                if view["media"] == media_id:
                    self.selected_view_id = view["id"]
                    break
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
        self.update_compass()
        self.show_details()
        if room:
            self.view_label.config(text=f"{room['name']}  ·  {self.selected_view_id}")
            self.show_context("view")
        else:
            gps = "GPS" if media.get("gps") or media.get("capturePosition") else "No GPS"
            self.photo_label.config(text=f"{media.get('label') or media['id']}\n{gps}")
            self.show_context("photo")
        position = media_position(media)
        if centre and position:
            self.app.center_e, self.app.center_n = position
        self.app.redraw()

    def handle_click(self, x: float, y: float) -> bool:
        if not self.project:
            return False
        easting, northing = self.app.screen_to_world(x, y)
        if self.pending_media or self.tool.get() == "assign":
            room = self.room_near(easting, northing)
            if room is not None and (self.pending_media or self.selected_media):
                self.assign_pending_to_room(room)
                return True
            if self.tool.get() == "assign":
                media = self.marker_at(x, y)
                if media is not None and media["id"] in (self.pending_media or [self.selected_media]):
                    self.create_room_here()
                    return True
        media = self.marker_at(x, y)
        if media is not None and self.tool.get() == "pan":
            hits = self.objects_at(x, y)
            if len(hits) > 1:
                self.choose_overlap(hits)
                return True
            self.select_media(media["id"], centre=False)
            return True
        if self.tool.get() == "pan":
            hits = self.objects_at(x, y)
            if len(hits) > 1:
                self.choose_overlap(hits)
                return True
            room = self.room_near(easting, northing)
            if room is not None:
                self.select_room(room)
                return True
            path = self.path_at(x, y)
            if path is not None:
                self.select_path(path["id"])
                return True
            return False
        if self.tool.get() == "place":
            self.place_at(easting, northing)
            return True
        if self.tool.get() == "assign":
            self.assign_at(easting, northing)
            return True
        if self.tool.get() == "convert":
            self.convert_at(easting, northing)
            return True
        if self.tool.get() == "path":
            self.path_click(easting, northing)
            return True
        if self.tool.get() == "info":
            self.show_cell_info(easting, northing)
            return True
        if not self.selected_room and not self.selected_path and not self.selected_media:
            self.show_context("empty")
        if self.tool.get() == "measure":
            self.measure_points.append([easting, northing])
            self.refresh_measure()
            self.app.redraw()
            return True
        path = self.path_at(x, y)
        if path is not None:
            self.select_path(path["id"])
            return True
        return False

    def _snap(self, easting: float, northing: float) -> list[float]:
        if not self.snap_cells.get():
            return [easting, northing]
        from app.project import cell_centre_of, cell_coords

        return list(cell_centre_of(self.project, cell_coords(self.project, easting, northing)))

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
        media_ids = list(self.pending_media) or ([self.selected_media] if self.selected_media else [])
        if not media_ids:
            return
        room = self.room_near(easting, northing)
        self.push_undo()
        if room is None:
            first = find_media(self.project, media_ids[0])
            room = place_room(
                self.project,
                (first.get("label") if first else None) or "Room",
                self._snap(easting, northing),
                self.current_area(),
            )
        for media_id in media_ids:
            media = find_media(self.project, media_id)
            if media is None:
                continue
            if media.get("capturePosition") is None:
                media["capturePosition"] = [easting, northing]
                media["correctionM"] = [0, 0]
            add_view(self.project, room, media_id)
        self.selected_room = room["id"]
        self.pending_media = []
        self.selected_media = None
        self.refresh()
        self.schedule_save()
        self.select_next_unassigned()

    def assign_pending_to_room(self, room: dict) -> None:
        media_ids = list(self.pending_media) or ([self.selected_media] if self.selected_media else [])
        if not media_ids:
            return
        self.push_undo()
        for media_id in media_ids:
            add_view(self.project, room, media_id)
        self.selected_room = room["id"]
        self.pending_media = []
        self.selected_media = None
        self.refresh()
        self.schedule_save()
        self.select_next_unassigned()

    def create_room_here(self) -> None:
        if not self.project:
            return
        media_ids = list(self.pending_media) or ([self.selected_media] if self.selected_media else [])
        if not media_ids:
            return
        media = find_media(self.project, media_ids[0])
        position = media_position(media) if media else None
        if not position:
            self.field_error.config(text="This photo has no GPS. Use Assign photo and click the map.")
            return
        self.assign_at(position[0], position[1])

    def select_next_unassigned(self) -> None:
        if not self.project:
            return
        remaining = unassigned_media(self.project)
        if not remaining:
            self.pending_media = []
            if getattr(self, "next_action", None):
                self.next_action.config(text="No unassigned photos")
            return
        self.select_media(remaining[0]["id"], centre=False)
        self.pending_media = [remaining[0]["id"]]
        if getattr(self, "next_action", None):
            self.next_action.config(text="Click a room to attach the selected photo")

    def convert_at(self, easting: float, northing: float) -> None:
        from app.project import cell_coords

        cell = cell_coords(self.project, easting, northing)
        room = None
        for item in self.project["rooms"]:
            if item.get("position") and cell_coords(self.project, item["position"][0], item["position"][1]) == cell:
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
        self.select_room(room)

    def on_unassigned_select(self, _event=None) -> None:
        selection = self.unassigned_list.curselection()
        if not selection or not self.project:
            return
        unassigned = unassigned_media(self.project)
        self.pending_media = [unassigned[index]["id"] for index in selection if index < len(unassigned)]
        if self.pending_media:
            self.select_media(self.pending_media[0], centre=False)
            self.pending_media = [unassigned[index]["id"] for index in selection if index < len(unassigned)]
            if getattr(self, "next_action", None):
                self.next_action.config(text="Click a highlighted room, or Create room here")
            self.app.redraw()

    def on_view_select(self, _event=None) -> None:
        room = find_room(self.project, self.selected_room) if self.project and self.selected_room else None
        selection = self.views_list.curselection()
        if not room or not selection:
            return
        self.commit_fields()
        view = room["views"][selection[0]]
        self.selected_view_id = view["id"]
        self.active_kind = "view"
        self.heading_var.set("" if view.get("headingDeg") is None else str(view["headingDeg"]))
        media = find_media(self.project, view["media"])
        if media:
            self.selected_media = media["id"]
            self.show_thumb(media)
            self.update_compass()
            self.show_details()
            self.view_label.config(text=f"{room['name']}  ·  {view['id']}")
            self.show_context("view")
            self.app.redraw()

    def fill_inspector(self, room: dict) -> None:
        self.name_var.set(room.get("name") or "")
        area_name = room.get("area")
        for area in self.project["areas"]:
            if area["id"] == room.get("area"):
                area_name = area["name"]
        self.area_var.set(area_name)
        self.fast_var.set(room.get("fast_travel") or "none")
        view = self.selected_view(room)
        if view:
            heading = view.get("headingDeg")
            self.heading_var.set("" if heading is None else str(heading))
        elif room.get("views"):
            heading = room["views"][0].get("headingDeg")
            self.heading_var.set("" if heading is None else str(heading))
        self._remember_fields()
        if room.get("elevationSource") == "manual" and room.get("elevationM") is not None:
            self.elevation_var.set(str(room["elevationM"]))
        else:
            self.elevation_var.set("")

    def apply_inspector(self) -> None:
        self.commit_fields()

    def commit_fields(self) -> bool:
        if not self.project:
            return True
        if self.active_kind == "path" and self.selected_path:
            return self._commit_path_fields()
        if self.selected_view_id and self.selected_room:
            room = find_room(self.project, self.selected_room)
            room_dirty = room is not None and self.name_var.get().strip() != (room.get("name") or "")
            if room_dirty:
                self.push_undo()
            if not self._commit_view_heading(record=not room_dirty):
                if room_dirty:
                    self._undo.pop()
                return False
            if not room_dirty:
                return True
            self._undo_open = True
        if not self.selected_room:
            return True
        room = find_room(self.project, self.selected_room)
        if room is None:
            return True
        name = self.name_var.get().strip()
        if not name:
            self.field_error.config(text="Enter a room name.")
            return False
        heading_text = ""
        heading = None
        elevation_text = self.elevation_var.get().strip()
        elevation = None
        if elevation_text:
            try:
                elevation = float(elevation_text)
            except ValueError:
                self.field_error.config(text="Elevation must be a number of metres.")
                return False
        self.field_error.config(text="")
        changed = (
            name != (room.get("name") or "")
            or self.fast_var.get() != (room.get("fast_travel") or "none")
            or elevation_text != self._field_snapshot.get("elevation", "")
            or self.area_var.get() != self._field_snapshot.get("area", "")
        )
        if not changed:
            self._undo_open = False
            return True
        if not getattr(self, "_undo_open", False):
            self.push_undo()
        self._undo_open = False
        room["name"] = name
        for area in self.project["areas"]:
            if area["name"] == self.area_var.get() or area["id"] == self.area_var.get():
                room["area"] = area["id"]
        if self.fast_var.get() in FAST_TRAVEL_MODES:
            if self.project.get("startRoom") == room["id"] and self.fast_var.get() == "fast_travel_only":
                self._undo.pop()
                self.field_error.config(text="The starting room cannot be fast-travel only.")
                return False
            room["fast_travel"] = self.fast_var.get()
        if elevation_text == "":
            if room.get("elevationSource") == "manual":
                room.pop("elevationM", None)
                room.pop("elevationSource", None)
        else:
            room["elevationM"] = elevation
            room["elevationSource"] = "manual"
        self._remember_fields()
        self.update_compass()
        self.schedule_save()
        return True

    def _commit_view_heading(self, record: bool = True) -> bool:
        room = find_room(self.project, self.selected_room)
        view = self.selected_view(room)
        if view is None:
            return True
        heading_text = self.heading_var.get().strip()
        heading = None
        if heading_text:
            try:
                heading = float(heading_text)
            except ValueError:
                self.field_error.config(text="Heading must be a number of degrees.")
                return False
        current = "" if view.get("headingDeg") is None else str(view.get("headingDeg"))
        if heading_text == current or (heading is not None and view.get("headingDeg") == heading):
            self.field_error.config(text="")
            return True
        self.field_error.config(text="")
        if record:
            self.push_undo()
        set_view_heading(view, heading)
        self._remember_fields()
        self.update_compass()
        self.schedule_save()
        return True

    def _commit_path_fields(self) -> bool:
        path = find_path(self.project, self.selected_path)
        if path is None:
            return True
        exit_label = self.exit_label_var.get().strip() or None
        return_label = self.return_label_var.get().strip() or None
        if (
            (path.get("type") or "trail") == (self.path_type.get().strip() or "trail")
            and bool(path.get("bidirectional")) == bool(self.path_two_way.get())
            and path.get("exitLabel") == exit_label
            and path.get("returnLabel") == return_label
        ):
            return True
        self.push_undo()
        path["type"] = self.path_type.get().strip() or "trail"
        path["bidirectional"] = bool(self.path_two_way.get())
        path["exitLabel"] = exit_label
        path["returnLabel"] = return_label
        refresh_path_metrics(self.project, path)
        self.schedule_save()
        return True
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
            if self.fast_var.get() == "fast_travel_only" and any(
                path.get("from") == room["id"] or path.get("to") == room["id"] for path in self.project.get("paths", [])
            ):
                messagebox.showinfo("Paths", "Remove this room's walking paths before making it fast-travel only.")
                self._undo.pop()
                return
            room["fast_travel"] = self.fast_var.get()
        elevation_text = self.elevation_var.get().strip()
        if elevation_text == "":
            if room.get("elevationSource") == "manual":
                room.pop("elevationM", None)
                room.pop("elevationSource", None)
        else:
            room["elevationM"] = float(elevation_text)
            room["elevationSource"] = "manual"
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

    def selected_view(self, room: dict | None = None):
        room = room or (find_room(self.project, self.selected_room) if self.project and self.selected_room else None)
        if not room:
            return None
        for view in room.get("views", []):
            if view["id"] == self.selected_view_id:
                return view
        return None

    def _remember_fields(self) -> None:
        self._field_snapshot = {
            "name": self.name_var.get(),
            "area": self.area_var.get(),
            "heading": self.heading_var.get(),
            "elevation": self.elevation_var.get(),
        }

    def _bind_field_commits(self) -> None:
        def walk(widget):
            if widget.winfo_class() in {"Entry", "TEntry", "Spinbox", "TSpinbox"}:
                widget.bind("<Return>", lambda _e: self.commit_fields(), add="+")
                widget.bind("<FocusOut>", lambda _e: self.commit_fields(), add="+")
            for child in widget.winfo_children():
                walk(child)

        walk(self.app.root)

    def _flush_pending(self) -> None:
        if self.project:
            self.commit_fields()
            if self.project_path:
                self.save_now()

    def on_escape(self, _event=None):
        if self.app.focus_is_text():
            self.name_var.set(self._field_snapshot.get("name", self.name_var.get()))
            self.heading_var.set(self._field_snapshot.get("heading", self.heading_var.get()))
            self.elevation_var.set(self._field_snapshot.get("elevation", self.elevation_var.get()))
            self.field_error.config(text="")
            return "break"
        self.cancel_draft()
        return "break"

    def selection_position(self):
        if not self.project:
            return None
        if self.selected_room:
            room = find_room(self.project, self.selected_room)
            if room and room.get("position"):
                return list(room["position"])
        if self.selected_media:
            media = find_media(self.project, self.selected_media)
            if media:
                return media_position(media)
        return None

    def object_drag_pending(self) -> bool:
        return bool(self._heading_drag or (self._drag_armed and (self._room_drag or self._bend_drag or self._end_drag)))

    def objects_at(self, x: float, y: float) -> list[tuple[str, str]]:
        hits = []
        media = self.marker_at(x, y)
        if media:
            hits.append(("photo", media["id"]))
        easting, northing = self.app.screen_to_world(x, y)
        room = self.room_near(easting, northing)
        if room:
            hits.append(("room", room["id"]))
        path = self.path_at(x, y)
        if path:
            hits.append(("path", path["id"]))
        return hits

    def choose_overlap(self, hits: list[tuple[str, str]]) -> None:
        labels = [f"{kind} {item_id}" for kind, item_id in hits]
        choice = simpledialog.askstring("Choose object", "Overlapping: " + ", ".join(labels) + "\nType one id:", parent=self.app.root)
        if not choice:
            return
        for kind, item_id in hits:
            if item_id == choice.strip() or f"{kind} {item_id}" == choice.strip():
                if kind == "photo":
                    self.select_media(item_id, centre=False)
                elif kind == "room":
                    room = find_room(self.project, item_id)
                    if room:
                        self.select_room(room)
                else:
                    self.select_path(item_id)
                return

    def unassign_view(self) -> None:
        if not self.project or not self.selected_view_id or not self.selected_room:
            return
        room = find_room(self.project, self.selected_room)
        if room is None:
            return
        self.push_undo()
        room["views"] = [view for view in room["views"] if view["id"] != self.selected_view_id]
        self.selected_view_id = None
        self.selected_media = None
        self.refresh()
        self.schedule_save()

    def remove_photo(self) -> None:
        if not self.project or not self.selected_media:
            return
        if not messagebox.askyesno("Remove photo", "Remove this photo from the project? The file stays on disk."):
            return
        self.push_undo()
        media_id = self.selected_media
        self.project["media"] = [item for item in self.project["media"] if item["id"] != media_id]
        for room in self.project["rooms"]:
            room["views"] = [view for view in room.get("views", []) if view.get("media") != media_id]
        self.selected_media = None
        self.selected_view_id = None
        self.refresh()
        self.schedule_save()

    def delete_path(self) -> None:
        if not self.project or not self.selected_path:
            return
        if not messagebox.askyesno("Delete path", f"Delete path {self.selected_path}?"):
            return
        self.push_undo()
        remove_path(self.project, self.selected_path)
        self.selected_path = None
        self.active_kind = None
        self.refresh()
        self.show_context("empty")
        self.schedule_save()

    def delete_room(self) -> None:
        if not self.project or not self.selected_room:
            return
        room = find_room(self.project, self.selected_room)
        if room is None:
            return
        views = len(room.get("views") or [])
        paths = sum(1 for path in self.project.get("paths", []) if path.get("from") == room["id"] or path.get("to") == room["id"])
        if not messagebox.askyesno(
            "Delete room",
            f"Delete {room['name']}? It has {views} view(s) and {paths} path(s).",
        ):
            return
        self.push_undo()
        remove_room(self.project, room["id"])
        self.selected_room = None
        self.selected_path = None
        self.active_kind = None
        self.refresh()
        self.show_context("empty")
        self.schedule_save()

    def remove_selected(self) -> None:
        if not self.project:
            return
        if self.selected_path and self.selected_bend is not None:
            path = find_path(self.project, self.selected_path)
            if path and 0 <= self.selected_bend < len(path.get("bends") or []):
                self.push_undo()
                path["bends"].pop(self.selected_bend)
                self.selected_bend = None
                refresh_path_metrics(self.project, path)
                self.refresh()
                self.schedule_save()
                return
        if self.selected_path:
            self.push_undo()
            remove_path(self.project, self.selected_path)
            self.selected_path = None
            self.refresh()
            self.schedule_save()
            return
        if self.selected_room:
            self.push_undo()
            remove_room(self.project, self.selected_room)
            self.selected_room = None
            self.selected_path = None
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
            self.update_compass()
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
            mark = "  START" if room["id"] == start else ""
            self.room_list.insert_row(f"{room['name']}{mark}", str(len(room.get("views") or [])), room["id"])
        for media in unassigned_media(self.project):
            flag = "" if media.get("gps") or media.get("capturePosition") else "  (no GPS)"
            self.unassigned_list.insert_row(f"{media.get('label') or media['id']}{flag}", "1", media["id"])
        self.path_list.delete(0, tk.END)
        for path in self.project.get("paths", []):
            way = "two-way" if path.get("bidirectional") else "one-way"
            start_name = path.get("from") or "open"
            finish = path.get("to") or "open"
            start_room = find_room(self.project, start_name) if path.get("from") else None
            end_room = find_room(self.project, finish) if path.get("to") else None
            label = f"{start_room['name'] if start_room else start_name} → {end_room['name'] if end_room else finish}"
            self.path_list.insert_row(label, way, path["id"])
            if path["id"] == self.selected_path:
                self.path_list.selection_set(tk.END)
        self.restore_list_highlight()
        self.show_details()
        if self.selected_path and find_path(self.project, self.selected_path) is None:
            self.selected_path = None
        room = find_room(self.project, self.selected_room) if self.selected_room else None
        if room:
            self.fill_inspector(room)
            self.refresh_views(room)
        elif self.selected_path:
            self.fill_path_inspector()
            self.show_context("path")
        elif self.selected_media:
            self.show_context("view" if self.selected_view_id else "photo")
        elif self.tool.get() == "info" and self.info_cell is not None:
            self.show_context("info")
        else:
            self.show_context("empty")
        if room:
            self.show_context("view" if self.selected_view_id else "room")
        self.rebuild_path_index()
        if self.info_cell is not None:
            self.fill_cell_info(self.info_cell)
        if self._validation_issues:
            self.run_validation()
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
        if self.drawing_path():
            self._path_cursor = self.app.screen_to_world(x, y)
            room = self.room_near(*self._path_cursor)
            if room:
                self.path_status.config(text=f"Destination: {room['name']}")
            self.app.schedule_redraw()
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
        from app.project import cell_centre_of

        for cell in derived_filler_cells(self.project):
            easting, northing = cell_centre_of(self.project, cell)
            x, y = self.app.world_to_screen(easting, northing)
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, outline=FILLER_COLOUR)
        self.draw_paths()
        if self.selected_room:
            room = find_room(self.project, self.selected_room)
            if room and room.get("position"):
                rx, ry = self.app.world_to_screen(room["position"][0], room["position"][1])
                for path in self.project.get("paths", []):
                    if path.get("from") != room["id"] and path.get("to") != room["id"]:
                        continue
                    bearing = path.get("departureBearingDeg") if path.get("from") == room["id"] else path.get("returnDepartureBearingDeg")
                    if bearing is None:
                        continue
                    angle = math.radians(bearing)
                    self.app.canvas.create_line(
                        rx, ry, rx + 36 * math.sin(angle), ry - 36 * math.cos(angle), fill="#9ad0ff", width=2
                    )
        start_id = self.project.get("startRoom")
        assign_mode = self.tool.get() == "assign" or bool(self.pending_media)
        for room in self.project["rooms"]:
            if not room.get("position"):
                continue
            x, y = self.app.world_to_screen(room["position"][0], room["position"][1])
            if room["id"] == start_id:
                canvas.create_oval(x - 16, y - 16, x + 16, y + 16, outline="#ffffff", width=3)
                canvas.create_oval(x - 11, y - 11, x + 11, y + 11, fill="#7CFF6B", outline="#102010", width=2)
                canvas.create_text(x, y - 22, text="START", fill="#eaffea", anchor=tk.S)
            else:
                outline = "#7CFF6B" if assign_mode else "#141414"
                width = 3 if room["id"] == self.selected_room else 1
                canvas.create_oval(x - 6, y - 6, x + 6, y + 6, fill=ROOM_COLOUR, outline=outline, width=width)
            if room["id"] == self.selected_room:
                canvas.create_oval(x - 14, y - 14, x + 14, y + 14, outline="#ffe08a", width=2)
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
        self.draw_measure()

    def select_room(self, room: dict) -> None:
        self.commit_fields()
        self.selected_room = room["id"]
        self.selected_media = None
        self.selected_path = None
        self.selected_view_id = None
        self.active_kind = "room"
        self.selected_bend = None
        self.fill_inspector(room)
        self.refresh_views(room)
        self.restore_list_highlight()
        self.show_details()
        start = "starting room" if self.project.get("startRoom") == room["id"] else "not the starting room"
        self.start_label.config(text=start)
        self.show_context("room")
        self.app.redraw()

    def select_path(self, path_id: str) -> None:
        self.commit_fields()
        self.selected_path = path_id
        self.selected_room = None
        self.selected_media = None
        self.selected_view_id = None
        self.active_kind = "path"
        self.selected_bend = None
        self.fill_path_inspector()
        self.restore_list_highlight()
        self.show_details()
        self.show_context("path")
        self.app.redraw()

    def on_path_select(self, _event=None) -> None:
        selection = self.path_list.curselection()
        if not selection or not self.project:
            return
        self.select_path(self.project["paths"][selection[0]]["id"])

    def fill_path_inspector(self) -> None:
        path = find_path(self.project, self.selected_path) if self.project and self.selected_path else None
        if path is None:
            return
        self.path_type.set(path.get("type") or "trail")
        self.path_two_way.set(bool(path.get("bidirectional")))
        self.exit_label_var.set(path.get("exitLabel") or "")
        self.return_label_var.set(path.get("returnLabel") or "")
        start = find_room(self.project, path.get("from")) if path.get("from") else None
        end = find_room(self.project, path.get("to")) if path.get("to") else None
        start_name = start["name"] if start else "open"
        end_name = end["name"] if end else "open"
        direction = "two-way" if path.get("bidirectional") else "one-way"
        self.path_ends_label.config(text=f"{start_name} → {end_name}  ·  {direction}")
        length = path.get("lengthM")
        depart = path.get("departureBearingDeg")
        arrive = path.get("arrivalBearingDeg")
        if length is None:
            self.path_status.config(text=path["id"])
            return
        self.path_status.config(
            text=(
                f"{path['id']}  {format_distance(length)}  "
                f"leave {depart:.1f}°  arrive {arrive:.1f}°"
            )
        )

    def apply_path_inspector(self) -> None:
        path = find_path(self.project, self.selected_path)
        if path is None:
            return
        self.push_undo()
        path["type"] = self.path_type.get().strip() or "trail"
        path["bidirectional"] = bool(self.path_two_way.get())
        path["exitLabel"] = self.exit_label_var.get().strip() or None
        path["returnLabel"] = self.return_label_var.get().strip() or None
        refresh_path_metrics(self.project, path)
        self.refresh()
        self.schedule_save()

    def reverse_selected_path(self) -> None:
        if not self.project or not self.selected_path:
            return
        self.push_undo()
        reverse_path(self.project, self.selected_path)
        self.refresh()
        self.schedule_save()

    def path_click(self, easting: float, northing: float) -> None:
        room = self.room_near(easting, northing)
        if not self.drawing_path():
            if room is not None:
                reason = path_block_reason(self.project, room["id"])
                if reason:
                    messagebox.showinfo("Draw path", reason)
                    return
                self.path_from = room["id"]
                self.path_start_point = None
                self.path_bends = []
                self.path_status.config(
                    text=f"From {room['name']}. Click bends, a room, or Enter to leave an open end."
                )
            else:
                self.path_from = None
                self.path_start_point = [easting, northing]
                self.path_bends = []
                self.path_status.config(text="From an open point. Click bends, a room, or Enter to finish.")
            self.app.redraw()
            return
        if self._closes_loop(easting, northing, room):
            if not self.path_bends:
                self.path_status.config(text="Add at least one bend before closing a loop.")
                return
            self.commit_path(to_id=self.path_from, to_point=None if self.path_from else self.path_start_point)
            return
        if room is not None:
            reason = path_block_reason(self.project, room["id"])
            if reason:
                messagebox.showinfo("Draw path", reason)
                return
            self.commit_path(to_id=room["id"])
            return
        self.path_bends.append([easting, northing])
        self.path_status.config(
            text=f"{len(self.path_bends)} bend(s). Click a room, the origin, or Enter to finish."
        )
        self.app.redraw()

    def _closes_loop(self, easting: float, northing: float, room) -> bool:
        if self.path_from and room is not None and room["id"] == self.path_from:
            return True
        if self.path_start_point and room is None:
            limit = 18.0 * self.app.metres_per_pixel
            dx = easting - self.path_start_point[0]
            dy = northing - self.path_start_point[1]
            return (dx * dx + dy * dy) ** 0.5 <= limit
        return False

    def commit_path(self, to_id: str | None = None, to_point: list | None = None) -> None:
        self.push_undo()
        try:
            path = add_path(
                self.project,
                self.path_from,
                to_id,
                bends=self.path_bends,
                path_type=self.path_type.get().strip() or "trail",
                bidirectional=bool(self.path_two_way.get()),
                from_point=self.path_start_point,
                to_point=to_point,
            )
        except ValueError as error:
            self._undo.pop()
            messagebox.showinfo("Draw path", str(error))
            return
        self.selected_path = path["id"]
        self.selected_room = None
        self.selected_media = None
        self.selected_view_id = None
        self.active_kind = "path"
        chain_room = to_id if self.chain_paths.get() else None
        self.path_from = chain_room
        self.path_start_point = None
        self.path_bends = []
        if chain_room:
            room = find_room(self.project, chain_room)
            name = room["name"] if room else chain_room
            self.path_status.config(text=f"From {name}. Click the next destination.")
        self.refresh()
        self.schedule_save()

    def finish_open_path(self, _event=None):
        if not self.drawing_path():
            return None
        if self.path_bends:
            end = list(self.path_bends[-1])
            bends = self.path_bends[:-1]
        else:
            self.path_status.config(text="Add a bend, or click a room, before finishing an open end.")
            return "break"
        self.path_bends = bends
        self.commit_path(to_point=end)
        return "break"

    def cancel_draft(self) -> None:
        self.path_from = None
        self.path_start_point = None
        self.path_bends = []
        self.measure_points = []
        self.path_status.config(text="")
        self.app.redraw()

    def detach_selected_end(self, which: str) -> None:
        if not self.project or not self.selected_path:
            return
        path = find_path(self.project, self.selected_path)
        if path is None or not path.get(which):
            return
        self.push_undo()
        try:
            detach_end(self.project, path["id"], which)
        except ValueError as error:
            self._undo.pop()
            messagebox.showinfo("Detach", str(error))
            return
        self.refresh()
        self.schedule_save()

    def on_backspace(self, _event=None):
        if self.drawing_path():
            self.undo_draft_node()
            return "break"
        return self.on_delete()

    def refresh_measure(self) -> None:
        points = self.measure_points
        if len(points) < 2:
            self.path_status.config(text="Click points to measure. Esc clears.")
            return
        total = path_length_m(points)
        last = segment_length(points[-2], points[-1])
        bearing = true_bearing_deg(points[-2], points[-1])
        self.path_status.config(
            text=f"Segment {format_distance(last)}  total {format_distance(total)}  bearing {bearing:.1f}°"
        )

    def path_at(self, x: float, y: float):
        if not self.project:
            return None
        best = None
        best_d = 8.0
        for path in self.project.get("paths", []):
            points = path_points(self.project, path)
            screen = [self.app.world_to_screen(point[0], point[1]) for point in points]
            for index in range(len(screen) - 1):
                dist = distance_to_segment(x, y, screen[index], screen[index + 1])
                if dist <= best_d:
                    best = path
                    best_d = dist
        return best

    def bend_at(self, x: float, y: float):
        if not self.project or not self.selected_path:
            return None
        path = find_path(self.project, self.selected_path)
        if path is None:
            return None
        for index, bend in enumerate(path.get("bends") or []):
            bx, by = self.app.world_to_screen(bend[0], bend[1])
            if (bx - x) ** 2 + (by - y) ** 2 <= 10 ** 2:
                return index
        return None

    def begin_bend_drag(self, x: float, y: float) -> bool:
        if not self.project or self.tool.get() not in ("pan", "path"):
            return False
        bend = self.bend_at(x, y)
        if bend is not None:
            self.selected_bend = bend
            self._bend_drag = bend
            self._drag_undo = False
            return True
        end = self.free_end_at(x, y)
        if end is not None:
            self.select_path(end[0])
            self._end_drag = end
            self._drag_undo = False
            return True
        if self.tool.get() == "pan":
            easting, northing = self.app.screen_to_world(x, y)
            room = self.room_near(easting, northing)
            if room is not None and room.get("position"):
                self.select_room(room)
                self._room_drag = room["id"]
                self._drag_undo = False
                self._drag_armed = True
                return True
        return False

    def drag_bend(self, x: float, y: float) -> bool:
        if self._end_drag is not None:
            if not self._drag_undo:
                self.push_undo()
                self._drag_undo = True
            easting, northing = self.app.screen_to_world(x, y)
            move_free_end(self.project, self._end_drag[0], self._end_drag[1], [easting, northing])
            self.app.schedule_redraw()
            return True
        if self._bend_drag is not None and self.selected_path:
            path = find_path(self.project, self.selected_path)
            if path is None:
                return False
            if not self._drag_undo:
                self.push_undo()
                self._drag_undo = True
            easting, northing = self.app.screen_to_world(x, y)
            path["bends"][self._bend_drag] = [easting, northing]
            refresh_path_metrics(self.project, path)
            self.app.schedule_redraw()
            return True
        if self._room_drag:
            room = find_room(self.project, self._room_drag)
            if room is None:
                return False
            if not self._drag_undo:
                self.push_undo()
                self._drag_undo = True
            easting, northing = self.app.screen_to_world(x, y)
            room["position"] = [easting, northing]
            refresh_all_paths(self.project)
            self.app.schedule_redraw()
            return True
        return False

    def end_bend_drag(self) -> bool:
        if self._bend_drag is None and not self._room_drag and self._end_drag is None:
            return False
        moved = bool(getattr(self, "_drag_undo", False))
        if self._end_drag is not None and moved:
            path_id, which = self._end_drag
            path = find_path(self.project, path_id)
            point = end_position(self.project, path, which) if path else None
            if point is not None:
                # Attach when the free end is dropped on a room.
                room = self.room_near(point[0], point[1])
                if room is not None:
                    try:
                        attach_end(self.project, path_id, which, room["id"])
                    except ValueError as error:
                        messagebox.showinfo("Attach", str(error))
        self._bend_drag = None
        self._room_drag = None
        self._end_drag = None
        self._drag_undo = False
        if moved:
            self.refresh()
            self.schedule_save()
        return True

    def on_double_click(self, event) -> None:
        if not self.project:
            return
        if self.drawing_path():
            self.finish_open_path()
            return
        path = self.path_at(event.x, event.y)
        if path is None:
            return
        easting, northing = self.app.screen_to_world(event.x, event.y)
        points = path_points(self.project, path)
        screen = [self.app.world_to_screen(point[0], point[1]) for point in points]
        insert_at = 0
        best = None
        for index in range(len(screen) - 1):
            dist = distance_to_segment(event.x, event.y, screen[index], screen[index + 1])
            if best is None or dist < best:
                best = dist
                insert_at = index
        self.push_undo()
        path.setdefault("bends", []).insert(insert_at, [easting, northing])
        refresh_path_metrics(self.project, path)
        self.select_path(path["id"])
        self.selected_bend = insert_at
        self.refresh()
        self.schedule_save()

    def on_delete(self, _event=None):
        if self.app.focus_is_text():
            return None
        if self.active_kind == "path" and self.selected_path:
            self.delete_path()
            return "break"
        if self.active_kind == "room" and self.selected_room:
            self.delete_room()
            return "break"
        if self.active_kind in {"photo", "view"} and self.selected_media:
            self.remove_photo()
            return "break"
        self.app.delete_selected_focus()
        return "break"

    def draw_paths(self) -> None:
        canvas = self.app.canvas
        styles = {
            "trail": ("#d7b07a", (), 3),
            "street": ("#d5dde6", (), 4),
            "bridge": ("#f3e6b8", (), 5),
            "stairs": ("#e0b0ff", (7, 4), 3),
            "ferry": ("#7ad7ff", (2, 6), 3),
            "custom": ("#ffffff", (8, 3), 3),
        }
        for path in self.project.get("paths", []):
            points = path_points(self.project, path)
            if len(points) < 2:
                continue
            screen = [self.app.world_to_screen(point[0], point[1]) for point in points]
            colour, dash, width = styles.get(path.get("type"), styles["custom"])
            selected = path["id"] == self.selected_path
            flat = [coord for point in screen for coord in point]
            if selected:
                canvas.create_line(*flat, fill="#ffe08a", width=width + 4, dash=dash)
            canvas.create_line(*flat, fill=colour, width=width, dash=dash)
            if not path.get("bidirectional"):
                self._draw_arrow(screen[-2], screen[-1], "#fff4c8" if selected else colour)
            label = path.get("exitLabel")
            if label:
                canvas.create_text(screen[0][0] + 8, screen[0][1] + 12, text=label, fill="#ffffff", anchor=tk.NW)
            for which, point in (("from", points[0]), ("to", points[-1])):
                if path.get(which):
                    continue
                ex, ey = self.app.world_to_screen(point[0], point[1])
                canvas.create_polygon(
                    ex, ey - 8, ex + 8, ey, ex, ey + 8, ex - 8, ey,
                    fill="#1c242c", outline="#ff7ad9", width=2,
                )
            if selected:
                for index, bend in enumerate(path.get("bends") or []):
                    bx, by = self.app.world_to_screen(bend[0], bend[1])
                    outline = "#ffffff" if index == self.selected_bend else "#ffe08a"
                    canvas.create_rectangle(bx - 5, by - 5, bx + 5, by + 5, fill="#1c242c", outline=outline, width=2)
        draft_start = None
        if self.path_from:
            room = find_room(self.project, self.path_from)
            if room and room.get("position"):
                draft_start = room["position"]
        elif self.path_start_point:
            draft_start = self.path_start_point
        cursor = getattr(self, "_path_cursor", None)
        if draft_start is not None and cursor:
            live = [draft_start, *self.path_bends, list(cursor)]
            screen = [self.app.world_to_screen(point[0], point[1]) for point in live]
            flat = [coord for point in screen for coord in point]
            if len(flat) >= 4:
                self.app.canvas.create_line(*flat, fill="#ffe08a", dash=(3, 2))
        if draft_start is not None:
            draft = [draft_start, *self.path_bends]
            screen = [self.app.world_to_screen(point[0], point[1]) for point in draft]
            if len(screen) >= 2:
                canvas.create_line(*[coord for point in screen for coord in point], fill="#ffe08a", dash=(4, 3), width=2)
            for point in screen:
                canvas.create_oval(point[0] - 4, point[1] - 4, point[0] + 4, point[1] + 4, outline="#ffe08a")
        self.draw_info_cell()

    def _draw_arrow(self, start, end, colour: str) -> None:
        import math

        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy) or 1.0
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        tip = (end[0] - ux * 20, end[1] - uy * 20)
        left = (tip[0] - ux * 16 + px * 8, tip[1] - uy * 16 + py * 8)
        right = (tip[0] - ux * 16 - px * 8, tip[1] - uy * 16 - py * 8)
        self.app.canvas.create_polygon(
            tip[0], tip[1], left[0], left[1], right[0], right[1], fill=colour, outline="#1c242c"
        )

    def draw_measure(self) -> None:
        if len(self.measure_points) < 1:
            return
        canvas = self.app.canvas
        screen = [self.app.world_to_screen(point[0], point[1]) for point in self.measure_points]
        for point in screen:
            canvas.create_oval(point[0] - 3, point[1] - 3, point[0] + 3, point[1] + 3, fill="#ffffff")
        if len(screen) < 2:
            return
        canvas.create_line(*[coord for point in screen for coord in point], fill="#ffffff", width=2)
        for index in range(len(self.measure_points) - 1):
            a = self.measure_points[index]
            b = self.measure_points[index + 1]
            mid = ((screen[index][0] + screen[index + 1][0]) / 2, (screen[index][1] + screen[index + 1][1]) / 2)
            canvas.create_text(mid[0], mid[1] - 8, text=format_distance(segment_length(a, b)), fill="#ffffff")

    def free_end_at(self, x: float, y: float):
        if not self.project:
            return None
        paths = self.project.get("paths", [])
        if self.selected_path:
            selected = find_path(self.project, self.selected_path)
            paths = [selected] + [path for path in paths if path["id"] != self.selected_path] if selected else paths
        for path in paths:
            if path is None:
                continue
            for which in ("from", "to"):
                if path.get(which):
                    continue
                point = end_position(self.project, path, which)
                if point is None:
                    continue
                px, py = self.app.world_to_screen(point[0], point[1])
                if (px - x) ** 2 + (py - y) ** 2 <= 12 ** 2:
                    return path["id"], which
        return None

    def grid_kind(self) -> str:
        if self.project:
            from app.project import grid_kind

            return grid_kind(self.project)
        return self.app.grid_type.get() if getattr(self.app, "grid_type", None) else "hex"

    def rebuild_path_index(self) -> None:
        if not self.project:
            self._path_cell_index = {}
            return
        self._path_cell_index = build_path_cell_index(self.project, self.grid_kind())

    def cell_id_for(self, cell: tuple) -> str:
        if self.grid_kind() == "square":
            return square_id(cell[0], cell[1])
        return hex_id(cell[0], cell[1])

    def cell_centre(self, cell: tuple) -> tuple[float, float]:
        grid = self.project["grid"]
        size = float(grid["cellSizeM"])
        if self.grid_kind() == "square":
            return (
                grid["originE"] + (cell[0] + 0.5) * size,
                grid["originN"] + (cell[1] + 0.5) * size,
            )
        return hex_centre(cell[0], cell[1], size, grid["originE"], grid["originN"])

    def show_cell_info(self, easting: float, northing: float) -> None:
        self.commit_fields()
        self.info_cell = cell_of_point(self.project, easting, northing, self.grid_kind())
        self.rebuild_path_index()
        self.fill_cell_info(self.info_cell)
        self.show_context("info")
        self.app.redraw()

    def fill_cell_info(self, cell: tuple) -> None:
        cell_id = self.cell_id_for(cell)
        name = (self.project.get("cellNames") or {}).get(cell_id)
        centre = self.cell_centre(cell)
        lat, lon = utm_to_latlon(centre[0], centre[1])
        size = float(self.project["grid"]["cellSizeM"])
        rooms = []
        for room in self.project["rooms"]:
            if not room.get("position"):
                continue
            if cell_of_point(self.project, room["position"][0], room["position"][1], self.grid_kind()) == cell:
                rooms.append(room)
        filler = False
        if self.grid_kind() == "hex":
            filler = cell in derived_filler_cells(self.project)
        else:
            filler = any(
                cell_of_point(self.project, item["position"][0], item["position"][1], "square") == cell
                for item in self.project.get("filler", [])
            )
        if rooms:
            kind = "room"
        elif filler:
            kind = "filler"
        else:
            kind = "empty"
        lines = [
            f"{cell_id}" + (f"  {name}" if name else ""),
            f"State: {kind}",
            f"Centre: E {centre[0]:.1f}  N {centre[1]:.1f}",
            f"{lat:.6f}, {lon:.6f}",
            f"Cell size: {format_metres_feet(size)}",
        ]
        if self.app.contour_index is not None:
            elevation = self.app.contour_index.elevation_at(centre[0], centre[1])
            if elevation is None:
                lines.append("Elevation: outside contour coverage")
            else:
                from app.contours import metres_to_feet

                lines.append(f"Elevation: {elevation:.1f} m ({metres_to_feet(elevation):.0f} ft)")
        start = self.project.get("startRoom")
        for room in rooms:
            photos = {view["media"] for view in room.get("views", [])}
            area = room.get("area") or ""
            for item in self.project["areas"]:
                if item["id"] == room.get("area"):
                    area = item["name"]
            lines.append(
                f"{room['name']}: {area}, {room.get('fast_travel')}, "
                f"{'starting room, ' if room['id'] == start else ''}"
                f"{len(room.get('views', []))} views, {len(photos)} photos"
            )
        self.info_text.config(state=tk.NORMAL)
        self.info_text.delete("1.0", tk.END)
        self.info_text.insert("1.0", "\n".join(lines))
        self.info_text.config(state=tk.DISABLED)

        self.info_rooms.delete(0, tk.END)
        self._info_room_ids = []
        for child in self.info_convert.winfo_children():
            child.destroy()
        for room in rooms:
            self.info_rooms.insert(tk.END, f"Room  {room['id']}  {room['name']}")
            self._info_room_ids.append(room["id"])
            ttk.Button(
                self.info_convert,
                text=f"Convert {room['name']} to filler",
                command=lambda room_id=room["id"]: self.convert_named_room(room_id),
            ).pack(fill=tk.X)
        for room in self.project.get("inactiveRooms", []):
            if not room.get("position"):
                continue
            from app.project import cell_coords

            if cell_coords(self.project, room["position"][0], room["position"][1]) != cell:
                continue
            ttk.Button(
                self.info_convert,
                text=f"Restore {room['name']}",
                command=lambda room_id=room["id"]: self.restore_named_room(room_id),
            ).pack(fill=tk.X)

        self.info_paths.delete(0, tk.END)
        self._info_path_ids = []
        for path_id in self._path_cell_index.get(cell, []):
            path = find_path(self.project, path_id)
            if path is None:
                continue
            way = "two-way" if path.get("bidirectional") else "one-way"
            start_end = path.get("from") or "open"
            finish = path.get("to") or "open"
            self.info_paths.insert(tk.END, f"{path_id}  {path.get('type')}  {way}  {start_end}→{finish}")
            self._info_path_ids.append(path_id)

        self.info_photos.delete(0, tk.END)
        self._info_photo_ids = []
        for media in self.project["media"]:
            position = media_position(media)
            if not position:
                continue
            if cell_of_point(self.project, position[0], position[1], self.grid_kind()) != cell:
                continue
            self.info_photos.insert(tk.END, f"Photo  {media.get('label') or media['id']}")
            self._info_photo_ids.append(media["id"])

    def on_info_room(self, _event=None) -> None:
        selection = self.info_rooms.curselection()
        if not selection:
            return
        room = find_room(self.project, self._info_room_ids[selection[0]])
        if room:
            self.select_room(room)

    def on_info_path(self, _event=None) -> None:
        selection = self.info_paths.curselection()
        if selection:
            self.select_path(self._info_path_ids[selection[0]])

    def on_info_photo(self, _event=None) -> None:
        selection = self.info_photos.curselection()
        if selection:
            self.select_media(self._info_photo_ids[selection[0]], centre=False)

    def draw_info_cell(self) -> None:
        if self.info_cell is None or not self.project:
            return
        from app.grid import hex_corners, square_corners

        grid = self.project["grid"]
        size = float(grid["cellSizeM"])
        if self.grid_kind() == "square":
            corners = square_corners(self.info_cell[0], self.info_cell[1], size, grid["originE"], grid["originN"])
        else:
            corners = hex_corners(self.info_cell[0], self.info_cell[1], size, grid["originE"], grid["originN"])
        screen = [self.app.world_to_screen(point[0], point[1]) for point in corners]
        flat = [coord for point in screen for coord in point]
        self.app.canvas.create_polygon(*flat, outline="#9ad0ff", fill="", width=2)

    def run_validation(self) -> None:
        if not self.project:
            return
        extent = self.app.pyramid.extent if getattr(self.app, "pyramid", None) else None
        self._validation_issues = validate_project(
            self.project, self.project_path, extent, getattr(self.app, "contour_index", None)
        )
        self.validation_list.delete(0, tk.END)
        for issue in self._validation_issues:
            self.validation_list.insert(tk.END, f"{issue['severity']}: {issue['message']}")
        if not self._validation_issues:
            self.validation_list.insert(tk.END, "No problems found.")
        if getattr(self, "issue_label", None):
            self.issue_label.config(text=f"{len(self._validation_issues)} issues")

    def on_validation_select(self, _event=None) -> None:
        selection = self.validation_list.curselection()
        if not selection or selection[0] >= len(self._validation_issues):
            return
        issue = self._validation_issues[selection[0]]
        if issue.get("view") and issue.get("room"):
            room = find_room(self.project, issue["room"])
            if room:
                self.select_room(room)
                for index, view in enumerate(room.get("views", [])):
                    if view["id"] == issue["view"]:
                        self.views_list.selection_clear(0, tk.END)
                        self.views_list.selection_set(index)
                        self.on_view_select()
                        break
            return
        if issue.get("path"):
            self.select_path(issue["path"])
        elif issue.get("room"):
            room = find_room(self.project, issue["room"])
            if room:
                self.select_room(room)
        elif issue.get("media"):
            self.select_media(issue["media"], centre=False)

    def show_validation_results(self) -> None:
        self.run_validation()
        self.validation_list.pack(fill=tk.X, pady=2)
        self.validation_list.focus_set()
        if self._validation_issues:
            self.validation_list.selection_clear(0, tk.END)
            self.validation_list.selection_set(0)
            self.validation_list.see(0)

    def export_dialog(self) -> None:
        if not self.project or not self.project_path:
            messagebox.showinfo("Export", "Open a project first.")
            return
        if not self.commit_fields():
            return
        self.run_validation()
        if export_blocked(self._validation_issues):
            self.show_validation_results()
            return
        dialog = tk.Toplevel(self.app.root)
        dialog.title("Export game world")
        dialog.geometry("420x560")
        colours = tk.IntVar(value=16)
        blur = tk.DoubleVar(value=0.0)
        ttk.Label(dialog, text="Posterize colours").pack(anchor=tk.W, padx=8, pady=(8, 0))
        ttk.Scale(dialog, from_=2, to=64, variable=colours, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=8)
        ttk.Label(dialog, text="Blur").pack(anchor=tk.W, padx=8)
        ttk.Scale(dialog, from_=0, to=4, variable=blur, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=8)
        preview = ttk.Label(dialog, text="Preview")
        preview.pack(padx=8, pady=8)
        preview_photo = {"image": None}

        def refresh_preview() -> None:
            tiles = self.app.pyramid.folder if getattr(self.app, "pyramid", None) else None
            if not tiles:
                preview.config(text="Open a tile folder to preview the map.")
                return
            image, _extent = render_reference(tiles, long_side=360)
            poster = posterize_image(image, colours=int(float(colours.get())), blur=float(blur.get()))
            photo = ImageTk.PhotoImage(poster)
            preview_photo["image"] = photo
            preview.config(image=photo, text="")

        def do_export() -> None:
            exports = os.path.join(os.path.dirname(self.project_path), "exports")
            tiles = self.app.pyramid.folder if getattr(self.app, "pyramid", None) else None
            try:
                folder = export_world(
                    self.project,
                    self.project_path,
                    tiles,
                    exports,
                    colours=int(float(colours.get())),
                    blur=float(blur.get()),
                    contours_folder=getattr(self.app, "contour_folder", None),
                )
            except Exception as error:
                messagebox.showinfo("Export", str(error))
                return
            dialog.destroy()
            messagebox.showinfo("Export", f"Wrote {folder}")

        ttk.Button(dialog, text="Preview", command=refresh_preview).pack(fill=tk.X, padx=8, pady=2)
        ttk.Button(dialog, text="Export", command=do_export).pack(fill=tk.X, padx=8, pady=(2, 8))
        refresh_preview()

    def convert_named_room(self, room_id: str) -> None:
        if not self.project:
            return
        room = find_room(self.project, room_id)
        if room is None:
            return
        if self.project.get("startRoom") == room_id:
            messagebox.showinfo("Starting room", "Choose another starting room before converting this one to filler.")
            return
        self.push_undo()
        convert_room_to_filler(self.project, room_id)
        self.selected_room = None
        self.refresh()
        self.schedule_save()

    def restore_named_room(self, room_id: str) -> None:
        if not self.project:
            return
        room = next((item for item in self.project.get("inactiveRooms", []) if item["id"] == room_id), None)
        if room is None or not room.get("position"):
            return
        self.push_undo()
        convert_filler_to_room(self.project, list(room["position"]), room.get("area") or self.current_area())
        self.refresh()
        self.schedule_save()

    def restore_list_highlight(self) -> None:
        if not self.project:
            return
        if self.selected_room:
            for index, room in enumerate(self.project["rooms"]):
                if room["id"] == self.selected_room:
                    self.room_list.selection_clear(0, tk.END)
                    self.room_list.selection_set(index)
                    self.room_list.see(index)
                    break
        if self.selected_path:
            for index, path in enumerate(self.project.get("paths", [])):
                if path["id"] == self.selected_path:
                    self.path_list.selection_clear(0, tk.END)
                    self.path_list.selection_set(index)
                    break
        if self.pending_media:
            unassigned = unassigned_media(self.project)
            self.unassigned_list.selection_clear(0, tk.END)
            for index, media in enumerate(unassigned):
                if media["id"] in self.pending_media:
                    self.unassigned_list.selection_set(index)

    def show_details(self) -> None:
        if not getattr(self, "details_label", None):
            return
        if self.selected_view_id:
            self.details_label.config(text=f"View {self.selected_view_id}")
        elif self.selected_room:
            self.details_label.config(text=f"Room {self.selected_room}")
        elif self.selected_path:
            self.details_label.config(text=f"Path {self.selected_path}")
        elif self.selected_media:
            self.details_label.config(text=f"Photo {self.selected_media}")
        else:
            self.details_label.config(text="")

    def update_compass(self) -> None:
        if not getattr(self, "compass_label", None):
            return
        view = self.selected_view()
        if view is None or view.get("headingDeg") is None:
            self.compass_label.config(text="")
            return
        direction = view.get("direction") or heading_direction(view.get("headingDeg"))
        self.compass_label.config(text=f"{direction} · {view['headingDeg']:.0f}°")

    def frame_list_item(self, kind: str) -> None:
        if kind == "room":
            selection = self.room_list.curselection()
            if selection and self.project:
                self.select_room(self.project["rooms"][selection[0]])
        elif kind == "photo":
            selection = self.unassigned_list.curselection()
            if selection and self.project:
                media = unassigned_media(self.project)[selection[0]]
                self.select_media(media["id"], centre=False)
        elif kind == "path":
            selection = self.path_list.curselection()
            if selection and self.project:
                self.select_path(self.project["paths"][selection[0]]["id"])
        self.app.frame_selection()

    def _heading_anchor(self):
        if not self.project or not self.selected_view_id:
            return None
        media = find_media(self.project, self.selected_media) if self.selected_media else None
        position = media_position(media) if media else None
        if position is None and self.selected_room:
            room = find_room(self.project, self.selected_room)
            position = room.get("position") if room else None
        return position

    def begin_heading_drag(self, x: float, y: float) -> bool:
        if self.tool.get() not in ("pan", "assign"):
            return False
        position = self._heading_anchor()
        view = self.selected_view()
        if position is None or view is None:
            return False
        mx, my = self.app.world_to_screen(position[0], position[1])
        heading = view.get("headingDeg")
        if heading is None:
            dist = ((mx - x) ** 2 + (my - y) ** 2) ** 0.5
            if dist > 28:
                return False
        else:
            import math

            angle = math.radians(heading)
            tip_x = mx + 26 * math.sin(angle)
            tip_y = my - 26 * math.cos(angle)
            if ((tip_x - x) ** 2 + (tip_y - y) ** 2) ** 0.5 > 14:
                return False
        self._heading_drag = True
        self._drag_undo = False
        return True

    def drag_heading(self, x: float, y: float) -> bool:
        if not self._heading_drag:
            return False
        position = self._heading_anchor()
        view = self.selected_view()
        if position is None or view is None:
            return True
        if not self._drag_undo:
            self.push_undo()
            self._drag_undo = True
        mx, my = self.app.world_to_screen(position[0], position[1])
        import math

        heading = (math.degrees(math.atan2(x - mx, my - y)) + 360.0) % 360.0
        set_view_heading(view, heading)
        self.heading_var.set(f"{heading:.1f}")
        self.update_compass()
        self.app.schedule_redraw()
        return True

    def end_heading_drag(self) -> bool:
        if not self._heading_drag:
            return False
        self._heading_drag = False
        if self._drag_undo:
            self.schedule_save()
        self._drag_undo = False
        return True
