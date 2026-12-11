"""CPU CLIP baseline. Scores are uncalibrated relative similarities.

Binary damage scoring is separate from the seven damage-type labels.
Legacy output keys remain compatible with the claim intake code.
"""

from __future__ import annotations

import math
import os
import threading
from functools import cache

MODEL_ID = os.environ.get("VERICLAIM_VISION_MODEL", "openai/clip-vit-base-patch32")
VEHICLE = (
    "a photo of a car", "a photo of a damaged car",
    "a close-up photo of a car body panel",
)
NOT_VEHICLE = (
    "a photo of a document", "a photo of a person", "a photo of a landscape",
    "a screenshot of text", "a photo of an animal", "a photo of a building",
)
DAMAGED = ("a photo of a damaged car", "a photo of a car with visible damage")
INTACT = ("a photo of an undamaged car", "a photo of a clean car in perfect condition")
DAMAGE = {
    "scratch": "a photo of scratches on the paint of a car",
    "dent": "a photo of a dent in a car body panel",
    "broken_glass": "a photo of a car with a broken window",
    "broken_lamp": "a photo of a car with a broken headlight or taillight",
    "missing_part": "a photo of a car with a missing body part",
    "torn": "a photo of a torn or ripped car body panel",
    "punctured": "a photo of a hole or puncture in a car body panel",
}
VIEWS = {
    "front": "a photo of the front of a car",
    "rear": "a photo of the back of a car",
    "side": "a photo of the side of a car",
}
# Compatibility heuristic only; CLIP does not measure repair severity.
SEVERITY_BY_TYPE = {
    "scratch": "minor", "dent": "moderate", "broken_glass": "moderate",
    "broken_lamp": "moderate", "missing_part": "moderate",
    "torn": "moderate", "punctured": "moderate",
}
_lock = threading.Lock()


def available() -> bool:
    if os.environ.get("VERICLAIM_VISION", "auto").lower() in {"off", "0", "false", "no"}:
        return False
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


@cache
def _model():
    from transformers import CLIPModel, CLIPProcessor

    model = CLIPModel.from_pretrained(MODEL_ID).to("cpu")
    model.eval()
    return model, CLIPProcessor.from_pretrained(MODEL_ID)


@cache
def _text_features(prompts: tuple[str, ...]):
    import torch

    model, processor = _model()
    inputs = processor(text=list(prompts), return_tensors="pt", padding=True)
    with torch.no_grad():
        features = model.get_text_features(**inputs)
    return features / features.norm(dim=-1, keepdim=True).clamp_min(1e-12)


def _image_features(image):
    import torch

    model, processor = _model()
    inputs = processor(images=image.convert("RGB"), return_tensors="pt")
    with torch.no_grad():
        features = model.get_image_features(**inputs)
    return features / features.norm(dim=-1, keepdim=True).clamp_min(1e-12)


def _probabilities(image_features, prompts: list[str]) -> list[float]:
    """Relative softmax scores among prompts; not calibrated confidence."""
    model, _ = _model()
    logits = model.logit_scale.exp() * image_features @ _text_features(tuple(prompts)).T
    return logits[0].softmax(dim=0).tolist()


def _group_probabilities(image_features, groups) -> list[float]:
    """Average prompt mass per group, removing the larger-group count advantage."""
    if not groups or any(not group for group in groups):
        raise ValueError("Prompt groups must be non-empty.")
    prompts = [prompt for group in groups for prompt in group]
    scores = _probabilities(image_features, prompts)
    if len(scores) != len(prompts) or any(not math.isfinite(p) or p < 0 for p in scores):
        raise ValueError("CLIP returned invalid prompt scores.")
    means, offset = [], 0
    for group in groups:
        means.append(sum(scores[offset:offset + len(group)]) / len(group))
        offset += len(group)
    total = sum(means)
    if not math.isfinite(total) or total <= 0:
        raise ValueError("CLIP returned unusable group scores.")
    return [value / total for value in means]


def analyse_photo(image) -> dict:
    """Return independent vehicle/damage scores and seven damage-type scores."""
    import torch

    with _lock, torch.no_grad():
        features = _image_features(image)
        vehicle_score = _group_probabilities(features, (VEHICLE, NOT_VEHICLE))[0]
        damage_score = _group_probabilities(features, (DAMAGED, INTACT))[0]
        types = dict(zip(DAMAGE, _probabilities(features, list(DAMAGE.values()))))
        views = dict(zip(VIEWS, _probabilities(features, list(VIEWS.values()))))
    top_type = max(types, key=types.get)
    view = max(views, key=views.get)
    detected = vehicle_score > 0.5 and damage_score > 0.5
    return {
        "is_vehicle": vehicle_score,
        "damage_probability": damage_score,  # Legacy name: uncalibrated score.
        "damage_detected": detected,
        "damage_type": top_type if detected else None,
        "damage_type_scores": types,
        "severity": SEVERITY_BY_TYPE[top_type] if detected else "none",
        "severity_basis": "heuristic_from_damage_type_not_measured",
        "view": view,
        "view_confidence": views[view],
        "model": MODEL_ID,
        "score_kind": "uncalibrated_clip_relative_softmax",
        "scoring_version": "group_mean_v1",
    }
