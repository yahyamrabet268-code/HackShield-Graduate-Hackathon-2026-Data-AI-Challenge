"""Validation-only CLIP smoke test. No training or threshold tuning.

Top-1 label membership is not full multilabel accuracy, localization, or mAP.
This positive-only set cannot measure damage precision or false positives.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from vericlaim import vision  # noqa: E402

CLASS_MAP = {
    "tray_son": "scratch", "mop_lom": "dent", "vo_kinh": "broken_glass",
    "be_den": "broken_lamp", "mat_bo_phan": "missing_part",
    "rach": "torn", "thung": "punctured",
}


def load_validation(data_dir: Path):
    data = json.loads((data_dir / "0Val_via_annos.json").read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected the VehiDE validation annotation dictionary.")
    labels = {}
    for item in data.values():
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise ValueError("Invalid validation image record.")
        name = item["name"]
        if Path(name).name != name or name in labels:
            raise ValueError(f"Invalid or duplicate image filename: {name}")
        regions = item.get("regions")
        if not isinstance(regions, list) or not regions:
            raise ValueError(f"Missing damage annotations: {name}")
        classes = set()
        for region in regions:
            raw_class = region.get("class") if isinstance(region, dict) else None
            if raw_class not in CLASS_MAP:
                raise ValueError(f"Unknown damage label in {name}: {raw_class!r}")
            classes.add(CLASS_MAP[raw_class])
        labels[name] = sorted(classes)

    folder = data_dir / "validation"
    if not folder.is_dir():
        raise ValueError("Missing validation image folder.")
    images = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            if path.name in images:
                raise ValueError(f"Duplicate validation image basename: {path.name}")
            images[path.name] = path
    missing = sorted(set(labels) - set(images))
    if missing:
        raise ValueError(f"{len(missing)} annotated validation images missing; first: {missing[0]}")
    if not labels:
        raise ValueError("No annotated validation images found.")
    return labels, images


def select_sample(labels, limit, seed):
    if limit < 1 or limit > len(labels):
        raise ValueError(f"--limit must be between 1 and {len(labels)}.")
    return random.Random(seed).sample(sorted(labels), limit)


def score_result(result, truth):
    """Validate an inference result and score image-level top-1 membership."""
    scores = result["damage_type_scores"]
    if not isinstance(scores, dict) or set(scores) != set(CLASS_MAP.values()):
        raise ValueError("Damage scores must contain all seven distinct labels.")
    for value in [result["is_vehicle"], result["damage_probability"], *scores.values()]:
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Invalid CLIP score.")
    if type(result["damage_detected"]) is not bool:
        raise ValueError("damage_detected must be a boolean.")
    predicted = max(scores, key=scores.get)
    vehicle = result["is_vehicle"] > 0.5
    detected = vehicle and result["damage_probability"] > 0.5 and result["damage_detected"]
    membership = predicted in truth
    return {
        "predicted_type": predicted, "vehicle_accepted": vehicle,
        "damage_detected": detected, "classification_only_match": membership,
        "end_to_end_match": detected and membership,
    }


def summarize(rows, initialization_ms):
    attempted = len(rows)
    if not attempted:
        raise ValueError("No images were attempted.")
    successful = [row for row in rows if "error" not in row]
    latencies = sorted(row["inference_ms"] for row in successful)
    conditional_hits = sum(row["classification_only_match"] for row in successful)
    end_to_end_hits = sum(row["end_to_end_match"] for row in successful)
    return {
        "attempted": attempted, "successful": len(successful),
        "failed": attempted - len(successful),
        "vehicle_acceptance_rate": sum(row["vehicle_accepted"] for row in successful) / attempted,
        "end_to_end_damage_recall": sum(row["damage_detected"] for row in successful) / attempted,
        "end_to_end_top1_label_membership_rate": end_to_end_hits / attempted,
        "classification_only_top1_membership_rate": conditional_hits / len(successful) if successful else None,
        "classification_only_denominator": len(successful),
        "damage_precision": None, "false_positive_rate": None,
        "initialization_download_and_warmup_ms": round(initialization_ms, 1),
        "inference_latency_ms": {
            "mean": round(statistics.mean(latencies), 1) if latencies else None,
            "p95": round(latencies[math.ceil(0.95 * len(latencies)) - 1], 1) if latencies else None,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/vehide")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--check-data", action="store_true", help="Check sampling without loading CLIP.")
    parser.add_argument("--out", type=Path, default=ROOT / "results/vision-vehide-validation.json")
    args = parser.parse_args()
    try:
        labels, images = load_validation(args.data)
        names = select_sample(labels, args.limit, args.seed)
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(2, f"Dataset check failed: {exc}\n")
    metadata = {
        "dataset": "VehiDE", "split": "validation",
        "annotation_file": "0Val_via_annos.json",
        "available_validation_images": len(labels), "sample_size": len(names),
        "seed": args.seed, "model": vision.MODEL_ID,
        "scoring_version": "group_mean_v1", "threshold": 0.5,
        "selected_files": names,
        "sample_label_image_counts": dict(Counter(label for name in names for label in labels[name])),
    }
    if args.check_data:
        print(json.dumps(metadata, indent=2))
        return
    if not vision.available():
        parser.exit(2, "CLIP is disabled or torch/transformers/Pillow is unavailable.\n")

    from PIL import Image

    print(f"Loading {vision.MODEL_ID} on CPU; first run may download weights...", flush=True)
    began = time.perf_counter()
    try:
        vision.analyse_photo(Image.new("RGB", (224, 224), (128, 128, 128)))
    except Exception as exc:
        parser.exit(2, f"Model initialization failed: {type(exc).__name__}: {exc}\n")
    initialization_ms = (time.perf_counter() - began) * 1000
    rows = []
    for index, name in enumerate(names, 1):
        row = {"file": name, "ground_truth_labels": labels[name]}
        try:
            with Image.open(images[name]) as source:
                image = source.convert("RGB")
            began = time.perf_counter()
            result = vision.analyse_photo(image)
            elapsed = (time.perf_counter() - began) * 1000
            row.update(score_result(result, labels[name]))
            row.update({"inference_ms": elapsed, "vehicle_score": result["is_vehicle"],
                        "damage_score": result["damage_probability"],
                        "damage_type_scores": result["damage_type_scores"]})
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
        rows.append(row)
        print(f"{index}/{len(names)}: {name} -> {row.get('predicted_type', row.get('error'))}", flush=True)

    summary = summarize(rows, initialization_ms)
    report = {
        **metadata, "summary": summary,
        "limits": [
            "Small-sample smoke test; not a reliable estimate of deployment accuracy.",
            "All evaluated images have annotated damage; precision and false positives are unmeasured.",
            "Top-1 membership matches any annotated image label; not full multilabel accuracy or mAP.",
            "Classification-only membership ignores vehicle/damage gates; its denominator is successful inference.",
            "End-to-end denominators include every selected image, including inference failures.",
            "CLIP scores are uncalibrated; severity is a heuristic, not measured damage severity.",
        ],
        "per_image": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Saved: {args.out}")
    if summary["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
