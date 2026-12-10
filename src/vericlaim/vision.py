"""Optional photo analysis with a zero-shot vision-language model (CLIP).

CLIP compares the photo with short text descriptions ("a photo of a car with a
dent", "a photo of an undamaged car", ...) and returns probabilities. It needs
no training, which makes it usable on real photos before a VehiDE-trained
detector exists. It runs locally on CPU (no API, no cost per claim).

Enabled automatically when ``torch`` and ``transformers`` are installed.
Set ``VERICLAIM_VISION=off`` to disable it, or ``VERICLAIM_VISION_MODEL`` to
use another CLIP checkpoint. The first run downloads the model (~600 MB).
"""

from __future__ import annotations

import os
import threading
from functools import cache

MODEL_ID = os.environ.get("VERICLAIM_VISION_MODEL", "openai/clip-vit-base-patch32")

VEHICLE = ["a photo of a car", "a photo of a damaged car", "a close-up photo of a car body panel"]
NOT_VEHICLE = ["a photo of a document", "a photo of a person", "a photo of a landscape",
               "a screenshot of text", "a photo of an animal", "a photo of a building"]
DAMAGE = {
    "dent": "a photo of a car with a dent",
    "scratch": "a photo of a car with scratches on the paint",
    "broken_glass": "a photo of a car with a broken window",
    "broken_lamp": "a photo of a car with a broken headlight",
    "crushed": "a photo of a badly crushed car after a crash",
}
INTACT = ["a photo of an undamaged car", "a photo of a clean car in perfect condition"]
VIEWS = {"front": "a photo of the front of a car", "rear": "a photo of the back of a car",
         "side": "a photo of the side of a car"}
SEVERITY_BY_TYPE = {"scratch": "minor", "dent": "moderate", "broken_lamp": "moderate",
                    "broken_glass": "moderate", "crushed": "severe"}

_lock = threading.Lock()


def available() -> bool:
    if os.environ.get("VERICLAIM_VISION", "auto").lower() in {"off", "0", "false", "no"}:
        return False
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except ImportError:
        return False
    return True


@cache
def _model():
    from transformers import CLIPModel, CLIPProcessor

    model = CLIPModel.from_pretrained(MODEL_ID)
    model.eval()
    return model, CLIPProcessor.from_pretrained(MODEL_ID)


@cache
def _text_features(prompts: tuple[str, ...]):
    import torch

    model, processor = _model()
    inputs = processor(text=list(prompts), return_tensors="pt", padding=True)
    with torch.no_grad():
        features = model.get_text_features(**inputs)
    return features / features.norm(dim=-1, keepdim=True)


def _image_features(image):
    import torch

    model, processor = _model()
    inputs = processor(images=image, return_tensors="pt")
    with torch.no_grad():
        features = model.get_image_features(**inputs)
    return features / features.norm(dim=-1, keepdim=True)


def _probabilities(image_features, prompts: list[str]) -> list[float]:
    """Softmax over the prompts, like CLIP's own logits_per_image."""
    model, _ = _model()
    logits = model.logit_scale.exp() * image_features @ _text_features(tuple(prompts)).T
    return logits[0].softmax(dim=0).tolist()


def analyse_photo(image) -> dict:
    """Return vehicle check, damage probability, damage type, view and severity."""
    import torch

    with _lock, torch.no_grad():  # one model, shared by the parallel specialists
        features = _image_features(image.convert("RGB"))
        vehicle_p = _probabilities(features, VEHICLE + NOT_VEHICLE)
        damage_p = _probabilities(features, list(DAMAGE.values()) + INTACT)
        view_scores = _probabilities(features, list(VIEWS.values()))
    is_vehicle = sum(vehicle_p[: len(VEHICLE)])

    damaged_total = sum(damage_p[: len(DAMAGE)])
    types = dict(zip(DAMAGE, damage_p[: len(DAMAGE)]))
    damage_type = max(types, key=types.get)

    view_p = dict(zip(VIEWS, view_scores))
    view = max(view_p, key=view_p.get)

    damaged = damaged_total >= 0.5
    return {
        "is_vehicle": round(is_vehicle, 3),
        "damage_probability": round(damaged_total, 3),
        "damage_detected": damaged,
        "damage_type": damage_type if damaged else None,
        "damage_type_scores": {k: round(v, 3) for k, v in types.items()},
        "severity": SEVERITY_BY_TYPE[damage_type] if damaged else "none",
        "view": view,
        "view_confidence": round(view_p[view], 3),
        "model": MODEL_ID,
    }
