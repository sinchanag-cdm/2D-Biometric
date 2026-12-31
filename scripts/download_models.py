"""scripts/download_models.py - download model files once into models/.
Run from the project root:  python scripts/download_models.py
"""
import sys
import urllib.request
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install import download, sha256      # noqa: E402  continues after a dropped connection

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


# The face model lies inside a 289 MB zip from InsightFace. Only its own 160 MB are fetched.
# Its licence allows NON-COMMERCIAL RESEARCH use only.
FACE_MODEL = "w600k_r50.onnx"
FACE_ZIP = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
FACE_START, FACE_SIZE = 128360048, 160260914
FACE_PACKED = "2ab14e3cae7e156c805e04bb241ae6780aa98cafd29182cf5e209ef4ffb615e1"
FACE_SHA256 = "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43"


def get_face_model(out_dir):
    dest = out_dir / FACE_MODEL
    if dest.exists() and sha256(dest) == FACE_SHA256:
        print(f"Already present: {dest}")
        return dest
    print(f"Downloading {FACE_MODEL} (160 MB) ...")
    packed = download(FACE_ZIP, FACE_SIZE, FACE_PACKED, out_dir / (FACE_MODEL + ".packed"), start=FACE_START)
    unpack, unfinished = zlib.decompressobj(-15), dest.with_suffix(".tmp")
    with open(packed, "rb") as src, open(unfinished, "wb") as out:
        while block := src.read(1 << 20):
            out.write(unpack.decompress(block))
        out.write(unpack.flush())
    if sha256(unfinished) != FACE_SHA256:
        raise SystemExit("The face model is damaged. Run this again.")
    unfinished.replace(dest)
    packed.unlink()
    print(f"Saved to {dest}")
    return dest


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
    get_face_model(out_dir)


if __name__ == "__main__":
    main()