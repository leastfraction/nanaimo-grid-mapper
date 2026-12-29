# Copyright (c) 2026 Jason Donnelly (leastfraction)
# SPDX-License-Identifier: MIT
"""Write a small orthophoto folder that matches the Nanaimo sheet layout."""

from __future__ import annotations

import argparse
import io
import os
import struct

from PIL import Image, ImageDraw, ImageFont

# Small stand-ins for 12,500 x 9,375 sub-tiles. Same 4 cm pixels, JPEG tiles,
# world files and GeoTIFF tags. Two sheets sit side by side; a third sits south
# of the first, leaving an empty corner so placement errors are obvious.
PIXEL_M = 0.04
TILE_PX = 256
SUB_W = 512
SUB_H = 384
QUALITY = 90

# Place the synthetic block on the real map origin so the viewer and tiler
# share the same northwest corner.
SHEETS = {
    "552B": {
        "tiles": {
            "552B1A": (429000.0, 5447500.0, (196, 64, 64), "552B1A NW"),
            "552B1B": (429000.0 + SUB_W * PIXEL_M, 5447500.0, (64, 148, 72), "552B1B NE"),
            "552B1C": (429000.0, 5447500.0 - SUB_H * PIXEL_M, (64, 96, 188), "552B1C SW"),
        }
    },
    "553A": {
        "tiles": {
            "553A1A": (
                429000.0 + 2 * SUB_W * PIXEL_M,
                5447500.0,
                (196, 164, 48),
                "553A1A EAST",
            ),
        }
    },
}


def write_synthetic_dataset(root: str) -> dict:
    os.makedirs(root, exist_ok=True)
    written = []
    for sheet, info in SHEETS.items():
        sheet_dir = os.path.join(root, f"{sheet}.tif")
        os.makedirs(sheet_dir, exist_ok=True)
        # Distractors the tiler must ignore.
        os.makedirs(os.path.join(root, f"{sheet}SHP"), exist_ok=True)
        with open(os.path.join(root, f"{sheet}SHP", f"{sheet}.shp"), "wb") as handle:
            handle.write(b"not-a-shapefile")
        for name, (west, north, colour, label) in info["tiles"].items():
            image = _pattern(colour, label)
            tif_path = os.path.join(sheet_dir, f"{name}.tif")
            tfw_path = os.path.join(sheet_dir, f"{name}.tfw")
            write_jpeg_tiled_geotiff(tif_path, image, west, north, PIXEL_M)
            write_tfw(tfw_path, west, north, PIXEL_M)
            written.append(
                {
                    "name": name,
                    "tif": tif_path,
                    "tfw": tfw_path,
                    "west": west,
                    "north": north,
                    "east": west + SUB_W * PIXEL_M,
                    "south": north - SUB_H * PIXEL_M,
                    "colour": colour,
                    "label": label,
                }
            )
    os.makedirs(os.path.join(root, "552B"), exist_ok=True)
    with open(os.path.join(root, "552B", "readme.txt"), "w", encoding="utf-8") as handle:
        handle.write("lidar folder placeholder\n")
    with open(os.path.join(root, "Remote Sensing Downloads.csv"), "w", encoding="utf-8") as handle:
        handle.write("sheet,note\n552B,index\n")
    with open(os.path.join(root, "Remote Sensing Downloads.json"), "w", encoding="utf-8") as handle:
        handle.write("{}\n")
    with open(os.path.join(root, "552B_lidar.zip"), "wb") as handle:
        handle.write(b"PK\x03\x04fake")
    return {
        "root": root,
        "tiles": written,
        "origin": (429000.0, 5450500.0),
        "pixel_m": PIXEL_M,
        "sub_size": (SUB_W, SUB_H),
    }


def _pattern(colour: tuple[int, int, int], label: str) -> Image.Image:
    image = Image.new("RGB", (SUB_W, SUB_H), colour)
    draw = ImageDraw.Draw(image)
    # Corner marks: north-west is white, north-east is black, so a flipped
    # or shifted tile is obvious.
    draw.rectangle((0, 0, 23, 23), fill=(255, 255, 255))
    draw.rectangle((SUB_W - 24, 0, SUB_W - 1, 23), fill=(0, 0, 0))
    draw.rectangle((0, SUB_H - 24, 23, SUB_H - 1), fill=(255, 0, 255))
    draw.rectangle((SUB_W - 24, SUB_H - 24, SUB_W - 1, SUB_H - 1), fill=(0, 255, 255))
    draw.line((0, 0, SUB_W - 1, SUB_H - 1), fill=(255, 255, 255), width=2)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    draw.text((32, SUB_H // 2 - 8), label, fill=(255, 255, 255), font=font)
    return image


def write_tfw(path: str, west: float, north: float, pixel_m: float) -> None:
    # Centre of the top-left pixel.
    centre_x = west + pixel_m / 2.0
    centre_y = north - pixel_m / 2.0
    with open(path, "w", encoding="ascii") as handle:
        handle.write(f"{pixel_m:.10f}\n0.0\n0.0\n{-pixel_m:.10f}\n{centre_x:.10f}\n{centre_y:.10f}\n")


def write_jpeg_tiled_geotiff(
    path: str,
    image: Image.Image,
    west: float,
    north: float,
    pixel_m: float,
    tile_px: int = TILE_PX,
    quality: int = QUALITY,
) -> None:
    image = image.convert("RGB")
    width, height = image.size
    tiles_x = (width + tile_px - 1) // tile_px
    tiles_y = (height + tile_px - 1) // tile_px
    tables = None
    payloads = []
    for ty in range(tiles_y):
        for tx in range(tiles_x):
            tile = Image.new("RGB", (tile_px, tile_px), (0, 0, 0))
            box = (
                tx * tile_px,
                ty * tile_px,
                min(width, (tx + 1) * tile_px),
                min(height, (ty + 1) * tile_px),
            )
            tile.paste(image.crop(box), (0, 0))
            jpeg = _jpeg_bytes(tile, quality)
            tile_tables, abbrev = _split_libtiff_jpeg(jpeg)
            if tables is None:
                tables = tile_tables
            payloads.append(abbrev)
    _write_tiff(path, width, height, tile_px, tables, payloads, west, north, pixel_m)


def _jpeg_bytes(image: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


def _split_libtiff_jpeg(jpeg: bytes) -> tuple[bytes, bytes]:
    """Return (JPEGTables, abbreviated tile) in the libtiff layout."""
    if jpeg[:2] != b"\xff\xd8":
        raise ValueError("Not a JPEG.")
    tables = bytearray(b"\xff\xd8")
    tile = bytearray(b"\xff\xd8")
    i = 2
    while i < len(jpeg) - 1:
        if jpeg[i] != 0xFF:
            i += 1
            continue
        marker = jpeg[i + 1]
        if marker == 0xDA:
            tile.extend(jpeg[i:])
            tables.extend(b"\xff\xd9")
            return bytes(tables), bytes(tile)
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            i += 2
            continue
        seglen = struct.unpack(">H", jpeg[i + 2 : i + 4])[0]
        block = jpeg[i : i + 2 + seglen]
        # Tables keep DQT/DHT/DRI; the tile keeps SOF and the scan.
        if marker in (0xDB, 0xC4, 0xDD):
            tables.extend(block)
        elif marker == 0xC0 or marker == 0xC2:
            tile.extend(block)
        i += 2 + seglen
    raise ValueError("JPEG has no SOS marker.")


def _write_tiff(
    path: str,
    width: int,
    height: int,
    tile_px: int,
    tables: bytes,
    payloads: list[bytes],
    west: float,
    north: float,
    pixel_m: float,
) -> None:
    def shorts(*values: int) -> bytes:
        return struct.pack("<" + "H" * len(values), *values)

    def longs(*values: int) -> bytes:
        return struct.pack("<" + "I" * len(values), *values)

    def doubles(*values: float) -> bytes:
        return struct.pack("<" + "d" * len(values), *values)

    geokeys = [
        1, 1, 0, 4,
        1024, 0, 1, 1,
        1025, 0, 1, 1,
        3072, 0, 1, 3157,
        3076, 0, 1, 9001,
    ]
    n = len(payloads)
    entries = [
        (256, 4, 1, longs(width)),
        (257, 4, 1, longs(height)),
        (258, 3, 3, shorts(8, 8, 8)),
        (259, 3, 1, shorts(7)),
        (262, 3, 1, shorts(6)),
        (277, 3, 1, shorts(3)),
        (284, 3, 1, shorts(1)),
        (322, 3, 1, shorts(tile_px)),
        (323, 3, 1, shorts(tile_px)),
        (324, 4, n, b"\x00" * (4 * n)),
        (325, 4, n, longs(*[len(p) for p in payloads])),
        (347, 7, len(tables), tables),
        (530, 3, 2, shorts(1, 1)),
        (33550, 12, 3, doubles(pixel_m, pixel_m, 0.0)),
        (33922, 12, 6, doubles(0.0, 0.0, 0.0, west, north, 0.0)),
        (34735, 3, len(geokeys), shorts(*geokeys)),
    ]
    entries.sort(key=lambda item: item[0])

    header_size = 8
    ifd_size = 2 + 12 * len(entries) + 4
    extra_size = 0
    for _tag, _typ, _count, data in entries:
        if len(data) > 4:
            extra_size += len(data)
            if extra_size % 2:
                extra_size += 1
    tiles_start = header_size + ifd_size + extra_size
    offsets = []
    pos = tiles_start
    for payload in payloads:
        offsets.append(pos)
        pos += len(payload)
    entries = [
        (tag, typ, count, longs(*offsets) if tag == 324 else data)
        for tag, typ, count, data in entries
    ]

    out = io.BytesIO()
    out.write(b"II" + struct.pack("<H", 42) + struct.pack("<I", 8))
    out.write(struct.pack("<H", len(entries)))
    extra_offsets = []
    cursor = header_size + ifd_size
    for _tag, _typ, _count, data in entries:
        if len(data) <= 4:
            extra_offsets.append(None)
        else:
            extra_offsets.append(cursor)
            cursor += len(data)
            if cursor % 2:
                cursor += 1
    if cursor != tiles_start:
        raise RuntimeError("TIFF layout mismatch.")
    for (tag, typ, count, data), extra in zip(entries, extra_offsets):
        out.write(struct.pack("<HHI", tag, typ, count))
        if extra is None:
            out.write(data + b"\x00" * (4 - len(data)))
        else:
            out.write(struct.pack("<I", extra))
    out.write(struct.pack("<I", 0))
    for (_tag, _typ, _count, data), extra in zip(entries, extra_offsets):
        if extra is not None:
            out.write(data)
            if out.tell() % 2:
                out.write(b"\x00")
    for payload in payloads:
        out.write(payload)
    with open(path, "wb") as handle:
        handle.write(out.getvalue())


def main() -> None:
    parser = argparse.ArgumentParser(description="Write a synthetic Nanaimo orthophoto folder.")
    parser.add_argument("root", help="Output folder, laid out like the real orthophoto root.")
    args = parser.parse_args()
    info = write_synthetic_dataset(args.root)
    print(f"Wrote {len(info['tiles'])} synthetic sub-tiles under {args.root}")


if __name__ == "__main__":
    main()
