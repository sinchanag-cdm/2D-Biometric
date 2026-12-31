"""scripts/compare_faces.py - compare faces in several photos.
Usage (from the project root):
    python scripts/compare_faces.py data/me.jpeg data/me2.jpeg data/friend.jpeg
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
from face.detect import analyze_frame
from face.embed import get_embedding, cosine_similarity

paths = sys.argv[1:]
if len(paths) < 2:
    raise SystemExit("Give at least two image paths.")

names, embeddings = [], []
for p in paths:
    img = cv2.imread(p)
    if img is None:
        print(f"Skipping {p}: could not read the image")
        continue
    emb = get_embedding(img)
    if emb is None:
        print(f"Skipping {p}: {analyze_frame(img)['message']}")
        continue
    names.append(Path(p).name)
    embeddings.append(emb)

if len(embeddings) < 2:
    raise SystemExit("Need at least two usable photos to compare.")

print(f"\nEmbedding length: {len(embeddings[0])}")
print("\nCosine similarity (1.0 = same):\n")
width = max(len(n) for n in names) + 2
print(" " * width + "".join(f"{n:>{width}}" for n in names))
for i, a in enumerate(names):
    row = "".join(f"{cosine_similarity(embeddings[i], embeddings[j]):>{width}.3f}" for j in range(len(names)))
    print(f"{a:<{width}}" + row)