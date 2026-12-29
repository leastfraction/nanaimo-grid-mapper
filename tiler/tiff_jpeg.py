# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Memory-safe reader for JPEG-compressed, internally tiled GeoTIFF orthophotos."""

from __future__ import annotations

import io
import os
import struct
from collections import OrderedDict

from PIL import Image

# Known Nanaimo sub-tiles are about 117 megapixels. Raise the limit only for
# these files if a fallback full-image decode is required.
KNOWN_MAX_PIXELS = 130_000_000

TAG_WIDTH = 256
TAG_HEIGHT = 257
TAG_COMPRESSION = 259
TAG_PHOTOMETRIC = 262
TAG_STRIP_OFFSETS = 273
TAG_SAMPLES = 277
TAG_STRIP_COUNTS = 279
TAG_TILE_WIDTH = 322
TAG_TILE_LENGTH = 323
TAG_TILE_OFFSETS = 324
TAG_TILE_COUNTS = 325
TAG_JPEG_TABLES = 347
TAG_MODEL_SCALE = 33550
TAG_MODEL_TIEPOINT = 33922
TAG_GEO_KEYS = 34735

COMPRESSION_JPEG = 7
PHOTOMETRIC_YCBCR = 6
GEOKEY_PROJECTED_CS = 3072
EPSG_3157 = 3157


class TiffError(RuntimeError):
    pass


def _read_world_file(path: str) -> tuple[float, float, float, float, float, float]:
    with open(path, "r", encoding="ascii") as handle:
        lines = [line.strip() for line in handle if line.strip()]
    if len(lines) < 6:
        raise TiffError(f"World file {path} does not have six lines.")
    values = tuple(float(line) for line in lines[:6])
    return values  # A, D, B, E, C, F


class TiledJpegSource:
    """One orthophoto sub-tile, placed with its TFW world file."""

    def __init__(self, tif_path: str, tfw_path: str | None = None):
        self.tif_path = tif_path
        self.tfw_path = tfw_path or _matching_tfw(tif_path)
        if not self.tfw_path or not os.path.isfile(self.tfw_path):
            raise TiffError(f"No world file for {tif_path}")

        self._fp = open(tif_path, "rb")
        self._tile_cache: OrderedDict[tuple[int, int], Image.Image] = OrderedDict()
        self._tile_cache_limit = 64
        self._parse_header()
        self._read_placement()
        self._check_crs_and_alignment()

    def close(self) -> None:
        self._tile_cache.clear()
        if self._fp:
            self._fp.close()
            self._fp = None

    def __enter__(self) -> "TiledJpegSource":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _parse_header(self) -> None:
        header = self._fp.read(8)
        if len(header) < 8:
            raise TiffError(f"{self.tif_path} is too small to be a TIFF.")
        if header[:2] == b"II":
            self.endian = "<"
        elif header[:2] == b"MM":
            self.endian = ">"
        else:
            raise TiffError(f"{self.tif_path} is not a TIFF.")
        magic = struct.unpack(self.endian + "H", header[2:4])[0]
        if magic == 43:
            raise TiffError(f"{self.tif_path} is BigTIFF, which this tiler does not read.")
        if magic != 42:
            raise TiffError(f"{self.tif_path} has an unexpected TIFF magic number.")
        ifd_offset = struct.unpack(self.endian + "I", header[4:8])[0]
        self.tags = self._read_ifd(ifd_offset)

        self.width = int(self._tag_scalar(TAG_WIDTH))
        self.height = int(self._tag_scalar(TAG_HEIGHT))
        self.compression = int(self._tag_scalar(TAG_COMPRESSION, 1))
        self.photometric = int(self._tag_scalar(TAG_PHOTOMETRIC, 2))
        self.tile_width = int(self._tag_scalar(TAG_TILE_WIDTH, 0) or 0)
        self.tile_length = int(self._tag_scalar(TAG_TILE_LENGTH, 0) or 0)
        self.tile_offsets = self._tag_sequence(TAG_TILE_OFFSETS)
        self.tile_counts = self._tag_sequence(TAG_TILE_COUNTS)
        tables = self.tags.get(TAG_JPEG_TABLES)
        self.jpeg_tables = bytes(tables) if tables is not None else b""
        self.tiled_jpeg = (
            self.compression == COMPRESSION_JPEG
            and self.tile_width > 0
            and self.tile_length > 0
            and self.tile_offsets is not None
            and self.tile_counts is not None
        )
        if self.tiled_jpeg:
            self.tiles_across = (self.width + self.tile_width - 1) // self.tile_width
            self.tiles_down = (self.height + self.tile_length - 1) // self.tile_length

    def _read_ifd(self, offset: int) -> dict:
        self._fp.seek(offset)
        count_bytes = self._fp.read(2)
        count = struct.unpack(self.endian + "H", count_bytes)[0]
        tags = {}
        type_size = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 12: 8}
        for _ in range(count):
            entry = self._fp.read(12)
            tag, typ, n = struct.unpack(self.endian + "HHI", entry[:8])
            value_field = entry[8:12]
            size = type_size.get(typ)
            if size is None:
                continue
            nbytes = size * n
            if nbytes <= 4:
                data = value_field[:nbytes]
            else:
                data_offset = struct.unpack(self.endian + "I", value_field)[0]
                here = self._fp.tell()
                self._fp.seek(data_offset)
                data = self._fp.read(nbytes)
                self._fp.seek(here)
            tags[tag] = self._decode_tag(typ, n, data)
        return tags

    def _decode_tag(self, typ: int, count: int, data: bytes):
        if typ == 2:
            return data.split(b"\x00", 1)[0].decode("ascii", "replace")
        if typ == 7:
            return data
        if typ == 1:
            values = list(data)
        elif typ == 3:
            values = list(struct.unpack(self.endian + "H" * count, data))
        elif typ == 4:
            values = list(struct.unpack(self.endian + "I" * count, data))
        elif typ == 5:
            values = []
            for i in range(count):
                num, den = struct.unpack(self.endian + "II", data[i * 8 : i * 8 + 8])
                values.append(num / den if den else 0.0)
        elif typ == 12:
            values = list(struct.unpack(self.endian + "d" * count, data))
        else:
            return data
        if count == 1:
            return values[0]
        return values

    def _tag_scalar(self, tag: int, default=None):
        if tag not in self.tags:
            return default
        value = self.tags[tag]
        if isinstance(value, list):
            return value[0]
        return value

    def _tag_sequence(self, tag: int):
        if tag not in self.tags:
            return None
        value = self.tags[tag]
        if isinstance(value, list):
            return value
        return [value]

    def _read_placement(self) -> None:
        a, d, b, e, c, f = _read_world_file(self.tfw_path)
        self.tfw = (a, d, b, e, c, f)
        # World file stores the centre of the top-left pixel.
        self.pixel_size_x = a
        self.pixel_size_y = e
        self.west = c - a / 2.0
        self.north = f - e / 2.0
        self.east = self.west + self.width * a
        self.south = self.north + self.height * e
        if self.south > self.north:
            self.south, self.north = self.north, self.south

    def _check_crs_and_alignment(self) -> None:
        a, d, b, e, _c, _f = self.tfw
        if abs(d) > 1e-8 or abs(b) > 1e-8:
            raise TiffError(f"{self.tif_path} is rotated; only north-up sheets are supported.")
        if a <= 0 or e >= 0:
            raise TiffError(f"{self.tif_path} is not a north-up world file.")

        keys = self.tags.get(TAG_GEO_KEYS)
        if keys:
            epsg = _projected_epsg(keys)
            if epsg is not None and epsg != EPSG_3157:
                raise TiffError(f"{self.tif_path} is EPSG:{epsg}, expected EPSG:3157.")

        scale = self.tags.get(TAG_MODEL_SCALE)
        tie = self.tags.get(TAG_MODEL_TIEPOINT)
        if scale and tie and len(scale) >= 2 and len(tie) >= 5:
            # PixelIsArea tiepoint is the outer corner of the first pixel.
            geo_west = float(tie[3])
            geo_north = float(tie[4])
            if abs(geo_west - self.west) > 0.05 or abs(geo_north - self.north) > 0.05:
                raise TiffError(
                    f"{self.tif_path} GeoTIFF tiepoint does not match the world file."
                )

    def bounds(self) -> tuple[float, float, float, float]:
        return self.west, self.south, self.east, self.north

    def read_window(self, left: int, top: int, right: int, bottom: int) -> Image.Image:
        """Return an RGB crop. Coordinates are pixel indices, right/bottom exclusive."""
        left = max(0, left)
        top = max(0, top)
        right = min(self.width, right)
        bottom = min(self.height, bottom)
        if right <= left or bottom <= top:
            return Image.new("RGB", (0, 0))
        if self.tiled_jpeg:
            return self._read_window_tiled(left, top, right, bottom)
        return self._read_window_fallback(left, top, right, bottom)

    def _read_window_tiled(self, left: int, top: int, right: int, bottom: int) -> Image.Image:
        out = Image.new("RGB", (right - left, bottom - top))
        tx0 = left // self.tile_width
        ty0 = top // self.tile_length
        tx1 = (right - 1) // self.tile_width
        ty1 = (bottom - 1) // self.tile_length
        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):
                tile = self._decode_tile(tx, ty)
                src_left = tx * self.tile_width
                src_top = ty * self.tile_length
                clip_left = max(left, src_left)
                clip_top = max(top, src_top)
                clip_right = min(right, src_left + self.tile_width, self.width)
                clip_bottom = min(bottom, src_top + self.tile_length, self.height)
                if clip_right <= clip_left or clip_bottom <= clip_top:
                    continue
                piece = tile.crop(
                    (
                        clip_left - src_left,
                        clip_top - src_top,
                        clip_right - src_left,
                        clip_bottom - src_top,
                    )
                )
                out.paste(piece, (clip_left - left, clip_top - top))
        return out

    def _decode_tile(self, tx: int, ty: int) -> Image.Image:
        key = (tx, ty)
        cached = self._tile_cache.get(key)
        if cached is not None:
            self._tile_cache.move_to_end(key)
            return cached
        index = ty * self.tiles_across + tx
        offset = int(self.tile_offsets[index])
        count = int(self.tile_counts[index])
        self._fp.seek(offset)
        payload = self._fp.read(count)
        jpeg = _assemble_jpeg(self.jpeg_tables, payload)
        tile = Image.open(io.BytesIO(jpeg)).convert("RGB")
        self._tile_cache[key] = tile
        if len(self._tile_cache) > self._tile_cache_limit:
            self._tile_cache.popitem(last=False)
        return tile

    def _read_window_fallback(self, left: int, top: int, right: int, bottom: int) -> Image.Image:
        previous = Image.MAX_IMAGE_PIXELS
        try:
            Image.MAX_IMAGE_PIXELS = max(previous or 0, KNOWN_MAX_PIXELS)
            with Image.open(self.tif_path) as image:
                return image.crop((left, top, right, bottom)).convert("RGB")
        finally:
            Image.MAX_IMAGE_PIXELS = previous


def _assemble_jpeg(tables: bytes, payload: bytes) -> bytes:
    if payload[:2] == b"\xff\xd8" and b"\xff\xda" in payload[:64] and not tables:
        return payload
    if payload[:2] == b"\xff\xd8" and tables:
        # libtiff abbreviated tile: SOI + SOF + SOS...
        if tables[-2:] == b"\xff\xd9":
            return tables[:-2] + payload[2:]
        return tables + payload[2:]
    if tables:
        if tables[-2:] == b"\xff\xd9":
            return tables[:-2] + payload
        return tables + payload
    if payload[:2] == b"\xff\xd8":
        return payload
    raise TiffError("JPEG tile is missing both a SOI marker and JPEGTables.")


def _projected_epsg(keys) -> int | None:
    values = list(keys)
    if len(values) < 4:
        return None
    key_count = int(values[3])
    for i in range(key_count):
        base = 4 + i * 4
        if base + 3 >= len(values):
            break
        key_id = int(values[base])
        location = int(values[base + 1])
        value = int(values[base + 3])
        if key_id == GEOKEY_PROJECTED_CS and location == 0:
            return value
    return None


def _matching_tfw(tif_path: str) -> str | None:
    root, _ext = os.path.splitext(tif_path)
    for candidate in (root + ".tfw", root + ".TFW", tif_path + ".tfw"):
        if os.path.isfile(candidate):
            return candidate
    folder = os.path.dirname(tif_path)
    stem = os.path.splitext(os.path.basename(tif_path))[0].lower()
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in names:
        lower = name.lower()
        if lower == stem + ".tfw":
            return os.path.join(folder, name)
    return None


def find_tiff_tfw_pairs(root: str) -> list[tuple[str, str]]:
    """Find TIFF+TFW pairs recursively. Ignore shapefiles, lidar, zips and indexes."""
    pairs = []
    for dirpath, _dirnames, filenames in os.walk(root):
        lower_map = {name.lower(): name for name in filenames}
        for name in filenames:
            lower = name.lower()
            if not (lower.endswith(".tif") or lower.endswith(".tiff")):
                continue
            tif_path = os.path.join(dirpath, name)
            if not os.path.isfile(tif_path):
                continue
            stem = os.path.splitext(lower)[0]
            tfw_name = lower_map.get(stem + ".tfw")
            if not tfw_name:
                continue
            pairs.append((tif_path, os.path.join(dirpath, tfw_name)))
    pairs.sort()
    return pairs
