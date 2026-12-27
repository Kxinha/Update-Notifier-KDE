#!/usr/bin/env python3
# Copyright (C) 2026 Kxinha. This credit must be kept, see the end of LICENSE.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Write the application icon out as PNG and SVG, from the same painter the
tray uses. Run it after changing the mark:

    python3 assets/gen_icons.py

The PNGs go into the hicolor theme at install time; the SVG is the scalable
one. Nothing at runtime reads these files - the tray paints its own icon - so
they exist purely for the desktop menu and the window manager.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

from updatetray import icons  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "update-notifier-tray"
SIZES = (48, 64, 128, 256, 512)

for size in SIZES:
    pm = icons.render_pixmap(size, "arrow_tile", icons.ACCENT, "none", 0.0,
                             icons.RenderCtx(padding=0.02, scale=1.0))
    path = os.path.join(HERE, f"{NAME}-{size}.png")
    pm.save(path)
    print("wrote", path)

# A hand-written SVG of the same mark: an arrow dropping into a tray, on the
# accent tile. Kept in step with icons._draw_mark by eye, since the point of
# it is only the desktop menu.
SVG = f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
  <rect x="1" y="1" width="126" height="126" rx="28" ry="28" fill="{icons.ACCENT}"/>
  <g fill="#0d1117" stroke="#0d1117" stroke-linecap="round" stroke-linejoin="round">
    <path d="M 55 30 L 73 30 L 73 66 L 87 66 L 64 92 L 41 66 L 55 66 Z"/>
    <path d="M 34 88 L 34 100 L 94 100 L 94 88" fill="none" stroke-width="9"/>
  </g>
</svg>
"""
svg_path = os.path.join(HERE, f"{NAME}.svg")
with open(svg_path, "w", encoding="utf-8") as fh:
    fh.write(SVG)
print("wrote", svg_path)
