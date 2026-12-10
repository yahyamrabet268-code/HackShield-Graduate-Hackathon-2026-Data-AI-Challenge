"""Evaluate the CLIP photo analysis on real damage photos from VehiDE.

VehiDE (Kaggle, Apache 2.0) is not in Git. Download it first:

    kaggle datasets download -d hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection \
        -p data/vehide --unzip

Then (repository root, WSL, with torch + transformers + pillow installed):

    PYTHONPATH=src python3 scripts/evaluate_vision_vehide.py --limit 200

Every VehiDE photo shows damage, so the script measures:
- vehicle detection rate (should be close to 100%);
- damage detection rate = recall of "damaged" (no undamaged photos in VehiDE);
- damage-type accuracy on photos whose annotations have one dominant class;
- latency per photo.
Writes results/vision-vehide.json and results/vision-vehide.md.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# VehiDE class names (Vietnamese) -> our damage types.
CLASS_MAP = {
    "tray_son": "scratch",       # scratched paint
    "mop_lom": "dent",           # dent
    "vo_kinh": "broken_glass",   # broken glass
    "be_den": "broken_lamp",     # broken lamp
    "mat_bo_phan": "crushed",    # missing part
    "rach": "crushed",           # torn
    "thung": "crushed",          # punctured
}


def load_annotations(folder: Path) -> dict[str, list[str]]:
    """Return {image file name: [damage classes]} from the VIA JSON files."""
    found: dict[str, list[str]] = {}
    for path in sorted(folder.rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = data.values() if isinstance(data, dict) else data
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("filename")
            regions = item.get("regions") or []
            if isinstance(regions, dict):
                regions = list(regions.values())
            classes = []
            for region in regions:
                if not isinstance(region, dict):
                    continue
                label = region.get("class") or (region.get("region_attributes") or {}).get("class")
                if isinstance(label, str):
                    classes.append(label.strip())
            if name and classes:
                found[Path(name).name] = classes
    return found


def find_images(folder: Path) -> dict[str, Path]:
    return {p.name: p for p in folder.rglob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"}}


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate CLIP damage analysis on VehiDE.")
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "vehide")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    from PIL import Image

    from vericlaim import vision

    if not vision.available():
        sys.exit("Install torch and transformers first (pip install torch transformers).")
    annotations = load_annotations(args.data)
    images = find_images(args.data)
    names = sorted(set(annotations) & set(images))
    if not names:
        sys.exit(f"No annotated images found under {args.data}. Download VehiDE first (see docstring).")
    random.Random(args.seed).shuffle(names)
    names = names[: args.limit]

    vehicle = damaged = typed_total = typed_correct = 0
    latencies, confusion = [], Counter()
    for index, name in enumerate(names, 1):
        classes = Counter(CLASS_MAP.get(c, "other") for c in annotations[name])
        dominant, count = classes.most_common(1)[0]
        with Image.open(images[name]) as image:
            began = time.perf_counter()
            result = vision.analyse_photo(image)
            latencies.append((time.perf_counter() - began) * 1000)
        vehicle += result["is_vehicle"] >= 0.5
        damaged += result["damage_detected"]
        if dominant != "other" and count / sum(classes.values()) >= 0.6:
            predicted = max(result["damage_type_scores"], key=result["damage_type_scores"].get)
            typed_total += 1
            typed_correct += predicted == dominant
            confusion[(dominant, predicted)] += 1
        if index % 25 == 0:
            print(f"{index}/{len(names)} photos")

    report = {
        "dataset": "VehiDE (Kaggle, Apache 2.0)",
        "model": vision.MODEL_ID,
        "photos": len(names),
        "vehicle_detection_rate": round(vehicle / len(names), 3),
        "damage_recall": round(damaged / len(names), 3),
        "damage_type_accuracy": round(typed_correct / typed_total, 3) if typed_total else None,
        "damage_type_support": typed_total,
        "damage_type_confusion": {f"{t} -> {p}": n for (t, p), n in sorted(confusion.items())},
        "latency_ms": {"mean": round(statistics.mean(latencies), 1),
                       "p95": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 1)},
        "note": "VehiDE has no undamaged photos: damage precision / false-positive rate is not measured here.",
    }
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / "vision-vehide.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = ["# CLIP zero-shot photo analysis on VehiDE", ""] + [
        f"- **{k.replace('_', ' ')}**: {v}" for k, v in report.items() if k != "damage_type_confusion"]
    lines += ["", "| true -> predicted | photos |", "|---|---|"] + [
        f"| {k} | {v} |" for k, v in report["damage_type_confusion"].items()]
    (out / "vision-vehide.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "damage_type_confusion"}, indent=2))


if __name__ == "__main__":
    main()
