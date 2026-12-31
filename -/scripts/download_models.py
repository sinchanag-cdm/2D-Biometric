"""scripts/download_models.py - download model files once into models/.
Run from the project root:  python scripts/download_models.py
"""
import urllib.request
from pathlib import Path

MODELS = {
    "face_landmarker.task": (
        "https://storage.googleapis.com/mediapipe-models/"
        "face_landmarker/face_landmarker/float16/1/face_landmarker.task"
    ),
    "selfie_segmenter.tflite": (          # only used by eval/simulated_light_test.py
        "https://storage.googleapis.com/mediapipe-models/"
        "image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite"
    ),
}


def main():
    out_dir = Path(__file__).resolve().parent.parent / "models"
    out_dir.mkdir(exist_ok=True)
    for name, url in MODELS.items():
        dest = out_dir / name
        if dest.exists():
            print(f"Already present: {dest}")
            continue
        print(f"Downloading {name} ...")
        urllib.request.urlretrieve(url, dest)
        print(f"Saved to {dest}")


if __name__ == "__main__":
    main()