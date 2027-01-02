"""Download the three face models and check that every part loads. Uses no camera."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
os.environ["DEEPFACE_HOME"] = str(ROOT)
(ROOT / ".deepface" / "weights").mkdir(parents=True, exist_ok=True)
os.chdir(APP)
sys.path.insert(0, str(APP))

import numpy as np

from scripts import download_models

download_models.main()

import cv2
import streamlit
import tkinter  # the Browse buttons need it
import pypdfium2  # shows PDFs

from face import detect, embed, fuzzy, match_model

assert detect.get_landmarks(np.zeros((480, 640, 3), np.uint8)) is None
assert embed.embed_crop(np.zeros((160, 160, 3), np.uint8)).shape == (128,)
print("Fastest way to compare faces here:", match_model.tune())
match_model.warm_up()
fuzzy.warmup()
print("All parts are working.")
