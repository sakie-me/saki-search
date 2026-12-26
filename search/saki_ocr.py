#!/usr/bin/env python3
# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Run OCR on one image for Recoll; skip images too small to hold text."""
import os
import sys

MIN_SIDE = 100   # pixels: below this on both sides, no text is readable
RCLOCR = "/usr/share/recoll/filters/rclocr.py"

try:
    from PIL import Image
    with Image.open(sys.argv[1]) as im:
        if max(im.size) < MIN_SIDE:
            sys.exit(0)
except Exception:
    pass   # Unknown size: let the OCR try.
os.execv(sys.executable, [sys.executable, RCLOCR, sys.argv[1]])
