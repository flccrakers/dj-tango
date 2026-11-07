"""Generate every icon from the master image packaging/assets/dj-tango.jpeg (square, >= 512 px).

The record is cut out of its white background (transparent corners).

Outputs:
  packaging/assets/dj-tango-1024.png   macOS iconset source (512x512@2x)
  packaging/assets/dj-tango.png        512x512, Linux menu icon and PyInstaller
  packaging/assets/dj-tango.ico        Windows, 16..256 px (PNG-compressed entries)
  src/dj_tango/ui/resources/dj-tango.png   window icon, bundled with the application

Run from the project root:  python packaging/make_icon.py
"""
import struct
import sys
from pathlib import Path

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "packaging" / "assets"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def cut_out_disc(img: QImage) -> QImage:
    """The master is a JPEG with a white square around the record: make everything outside the disc transparent.

    The disc is detected (non-white pixels) so the script keeps working if the artwork changes."""
    w = img.width()
    step = max(1, w // 256)
    dark = [(x, y) for y in range(0, w, step) for x in range(0, w, step) if img.pixelColor(x, y).lightness() < 200]
    if not dark:
        return img
    xs, ys = [x for x, _ in dark], [y for _, y in dark]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    radius = (max(xs) - min(xs) + max(ys) - min(ys)) / 4 + step
    out = QImage(img.size(), QImage.Format.Format_ARGB32)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addEllipse(QPointF(cx, cy), radius, radius)
    p.setClipPath(clip)
    p.drawImage(0, 0, img)
    p.end()
    # crop to the disc with a small margin, back to a square
    m = int(radius * 1.04)
    side = 2 * m
    sq = QImage(side, side, QImage.Format.Format_ARGB32)
    sq.fill(Qt.GlobalColor.transparent)
    q = QPainter(sq)
    q.drawImage(int(m - cx), int(m - cy), out)
    q.end()
    return sq


def scaled(img: QImage, size: int) -> QImage:
    return img.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


def png_bytes(img: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def write_ico(img: QImage, path: Path) -> None:
    images = [(s, png_bytes(scaled(img, s))) for s in ICO_SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for s, blob in images:
        entries += struct.pack("<BBBBHHII", 0 if s >= 256 else s, 0 if s >= 256 else s, 0, 0, 1, 32,
                               len(blob), offset)
        blobs += blob
        offset += len(blob)
    path.write_bytes(header + entries + blobs)


def main() -> None:
    app = QGuiApplication(sys.argv)  # noqa: F841  (Qt image plugins need an application object)
    src = QImage(str(ASSETS / "dj-tango.jpeg"))
    assert not src.isNull(), "cannot read packaging/assets/dj-tango.jpeg"
    assert src.width() == src.height() and src.width() >= 512, f"need a square image >= 512 px, got {src.size()}"
    src = cut_out_disc(src.convertToFormat(QImage.Format.Format_ARGB32))
    scaled(src, 1024).save(str(ASSETS / "dj-tango-1024.png"))
    icon512 = scaled(src, 512)
    icon512.save(str(ASSETS / "dj-tango.png"))
    res = ROOT / "src" / "dj_tango" / "ui" / "resources"
    res.mkdir(exist_ok=True)
    icon512.save(str(res / "dj-tango.png"))
    write_ico(src, ASSETS / "dj-tango.ico")
    for p in (ASSETS / "dj-tango-1024.png", ASSETS / "dj-tango.png", ASSETS / "dj-tango.ico", res / "dj-tango.png"):
        print(p.relative_to(ROOT), p.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
