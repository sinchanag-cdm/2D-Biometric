"""scripts/check_image.py - run the face checks on one saved photo.
Usage (from the project root):  python scripts/check_image.py data/me.jpg
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
from face.detect import analyze_frame

if len(sys.argv) != 2:
    raise SystemExit("Usage: python scripts/check_image.py <image path>")

img = cv2.imread(sys.argv[1])
if img is None:
    raise SystemExit(f"Could not read the image: {sys.argv[1]}")

info = analyze_frame(img)
print("Result    :", info["message"])
print("Brightness:", info["brightness"])
print("Sharpness :", info["sharpness"])
print("Face box  :", info["box"])