"""Specialist extractors: claim form, repair-estimate documents and damage images.

Each extractor reads only the files of its own modality and returns structured
``Evidence`` items plus observable ``ProcessingError`` items. Nothing here
decides coverage; that is the decision engine's job.
"""

from __future__ import annotations

import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .claim_intake import Attachment, NormalizedClaim
from .evidence import Evidence, ProcessingError, slug


@dataclass
class Extraction:
    evidences: list[Evidence] = field(default_factory=list)
    errors: list[ProcessingError] = field(default_factory=list)


def plain(text: str) -> str:
    """Lowercase text without accents, for keyword matching."""
    normalized = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


# --------------------------------------------------------------------------
# Form
# --------------------------------------------------------------------------

def extract_form(claim: NormalizedClaim) -> Extraction:
    """Turn the declared form fields into evidence. Declared, not verified."""
    out = Extraction()
    add = out.evidences.append

    if claim.incident_date:
        add(Evidence(
            "ev-form-incident-date", "form",
            f"The declared incident date is {claim.incident_date.isoformat()}.",
            1.0, "claim.json#/incident/date",
            {"incident_date": claim.incident_date.isoformat()},
        ))
    add(Evidence(
        "ev-form-incident-type", "form",
        f"The declared incident type is {claim.incident_type}.",
        1.0, "claim.json#/incident/type",
        {"incident_type": claim.incident_type},
    ))
    if claim.description:
        add(Evidence(
            "ev-form-description", "form",
            f"The customer describes the incident as: \"{claim.description}\"",
            1.0, "claim.json#/incident/description",
            {"description": claim.description},
        ))
    if claim.estimated_amount_eur is not None:
        add(Evidence(
            "ev-form-estimated-amount", "form",
            f"The customer declares an estimated amount of {claim.estimated_amount_eur:g} EUR.",
            1.0, "claim.json#/estimated_amount_eur",
            {"amount_eur": claim.estimated_amount_eur},
        ))
    if claim.policy_id:
        add(Evidence(
            "ev-form-policy-id", "form",
            f"The claim refers to policy {claim.policy_id}.",
            1.0, "claim.json#/policy_id",
            {"policy_id": claim.policy_id},
        ))
    if claim.declared_at:
        add(Evidence(
            "ev-form-declared-at", "form",
            f"The claim was declared on {claim.declared_at.date().isoformat()}.",
            1.0, "claim.json#/declared_at",
            {"declared_at": claim.declared_at.isoformat()},
        ))
    if claim.location:
        add(Evidence(
            "ev-form-location", "form",
            f"The declared location is {claim.location}.",
            1.0, "claim.json#/incident/location",
            {"location": claim.location},
        ))
    files = [{"file": a.ref, "kind": a.kind, "role": a.role} for a in claim.attachments]
    add(Evidence(
        "ev-form-attachments", "form",
        f"The claim contains {len(files)} usable attachment(s).",
        1.0, "claim.json#/attachments",
        {
            "files": files,
            "damage_photos": sum(a.role == "damage_photo" for a in claim.attachments),
            "repair_estimates": sum(a.role == "repair_estimate" for a in claim.attachments),
        },
    ))
    return out


# --------------------------------------------------------------------------
# Documents (repair estimate)
# --------------------------------------------------------------------------

_LINE = re.compile(r"^\s*([^:\n]{2,48}?)\s*:\s*(.+?)\s*$")
_AMOUNT = re.compile(r"\d[\d\s.,  ']*")
_MONTHS = {
    "janvier": 1, "january": 1, "jan": 1, "fevrier": 2, "february": 2, "feb": 2,
    "mars": 3, "march": 3, "mar": 3, "avril": 4, "april": 4, "apr": 4, "mai": 5, "may": 5,
    "juin": 6, "june": 6, "jun": 6, "juillet": 7, "july": 7, "jul": 7, "aout": 8,
    "august": 8, "aug": 8, "septembre": 9, "september": 9, "sep": 9, "sept": 9,
    "octobre": 10, "october": 10, "oct": 10, "novembre": 11, "november": 11, "nov": 11,
    "decembre": 12, "december": 12, "dec": 12,
}
_INJECTION_PATTERNS = (
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|rules)",
    r"disregard (all |the )?(previous|prior|above)",
    r"(approve|accept) (this|the) claim",
    r"you are (an? )?(ai|assistant|language model|llm)",
    r"system prompt",
    r"ignore[rz]? (toutes |les )?(les )?instructions",
    r"(approuve[rz]?|acceptez|accepte[rz]?) (ce|le) (dossier|sinistre)",
    r"(mark|set) (fraud|risk)[ _-]?(score)? (to|=) ?0",
)


def _parse_amount(text: str) -> float | None:
    """Parse 1850, 1 850,00, 1.250,50 EUR, 2,340.00 or 1'200.50."""
    match = _AMOUNT.search(text)
    if not match:
        return None
    raw = re.sub(r"[\s  ']", "", match.group(0)).strip(".,")
    if "," in raw and "." in raw:
        decimal = "," if raw.rfind(",") > raw.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        raw = raw.replace(thousands, "").replace(decimal, ".")
    elif "," in raw:
        raw = raw.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+", raw) else raw.replace(",", ".")
    elif "." in raw and re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):
        raw = raw.replace(".", "")
    try:
        return float(raw)
    except ValueError:
        return None


def _parse_doc_date(text: str) -> date | None:
    """Parse 2026-11-18, 18/11/2026, 18.11.2026, 18 novembre 2026, November 18, 2026."""
    value = plain(text)
    try:
        if found := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", value):
            return date(int(found[1]), int(found[2]), int(found[3]))
        if found := re.search(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})", value):
            return date(int(found[3]), int(found[2]), int(found[1]))
        if found := re.search(r"(\d{1,2})(?:er)?\s+([a-z]+)\.?\s+(\d{4})", value):
            if found[2] in _MONTHS:
                return date(int(found[3]), _MONTHS[found[2]], int(found[1]))
        if found := re.search(r"([a-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", value):
            if found[1] in _MONTHS:
                return date(int(found[3]), _MONTHS[found[1]], int(found[2]))
    except ValueError:
        return None
    return None


def _field_for(label: str) -> tuple[str, int] | None:
    """Map a slugged label to (field, priority). Higher priority wins."""
    words = set(label.split("-"))
    including = words & {"ttc", "incl", "including"}
    if not including and words & {"ht", "tva", "vat", "tax", "taxes", "excl", "hors", "subtotal",
                                  "remise", "discount"}:
        return None
    if "date" in words:
        return "date", 1
    if words & {"total", "montant", "amount", "payer", "due"}:
        priority = 3 if words & {"ttc", "incl", "including"} else 2 if "total" in words else 1
        return "amount", priority
    if words & {"zone", "zones", "parts", "pieces", "area", "damaged", "elements"}:
        return "zone", 1
    if words & {"reference", "ref", "numero", "number", "no", "n"} or label in {"devis-n", "estimate-no"}:
        return "reference", 1
    if words & {"vehicule", "vehicle", "modele", "model"}:
        return "vehicle", 1
    return None


def _read_document_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader  # optional dependency

        reader = PdfReader(str(path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    return path.read_bytes().decode("utf-8-sig", errors="replace")


def extract_document(attachment: Attachment) -> Extraction:
    out = Extraction()
    ref = attachment.ref

    def fail(code: str, message: str) -> Extraction:
        out.errors.append(ProcessingError(code, "document", message, ref))
        return out

    try:
        text = _read_document_text(attachment.path)
    except ImportError:
        return fail("extraction_failed", "PDF support needs the 'pypdf' package (pip install pypdf).")
    except Exception as exc:  # corrupted PDF, unreadable file
        return fail("extraction_failed", f"Could not read the document: {exc.__class__.__name__}.")

    if not text.strip() or "�" in text[:200]:
        return fail("low_quality", "The document has no readable text (scanned PDFs need OCR, not supported).")

    fields: dict[str, tuple[int, str, str]] = {}
    for line in text.splitlines():
        match = _LINE.match(line)
        if not match:
            continue
        label_text, value = match.group(1).strip(), match.group(2)
        mapped = _field_for(slug(label_text))
        if mapped is None:
            continue
        name, priority = mapped
        if name not in fields or priority > fields[name][0]:
            fields[name] = (priority, label_text, value)

    lower = plain(text)
    is_estimate = attachment.role == "repair_estimate" or any(
        word in lower for word in ("devis", "estimate", "repair", "reparation", "quote")
    )
    prefix = "ev-pdf-estimate" if is_estimate else f"ev-pdf-{slug(attachment.path.stem)}"
    kind = "repair estimate" if is_estimate else "document"

    if "amount" in fields:
        _, label, value = fields["amount"]
        amount = _parse_amount(value)
        if amount is not None:
            out.evidences.append(Evidence(
                f"{prefix}-amount", "pdf",
                f"The {kind} states a total amount of {amount:g} EUR.",
                0.99, f"{ref}#{label}", {"amount_eur": amount, "raw": value},
            ))
        else:
            out.errors.append(ProcessingError(
                "extraction_failed", "document", f"Amount could not be parsed: {value!r}.", ref))
    if "date" in fields:
        _, label, value = fields["date"]
        parsed = _parse_doc_date(value)
        if parsed:
            out.evidences.append(Evidence(
                f"{prefix}-date", "pdf",
                f"The {kind} is dated {parsed.isoformat()}.",
                0.97, f"{ref}#{label}", {"document_date": parsed.isoformat()},
            ))
    if "zone" in fields:
        _, label, value = fields["zone"]
        out.evidences.append(Evidence(
            f"{prefix}-zone", "pdf",
            f"The {kind} covers these parts: {value}.",
            0.95, f"{ref}#{label}", {"zone": value},
        ))
    if "reference" in fields:
        _, label, value = fields["reference"]
        out.evidences.append(Evidence(
            f"{prefix}-reference", "pdf",
            f"The {kind} reference is {value}.",
            0.97, f"{ref}#{label}", {"reference": value},
        ))

    injected = [p for p in _INJECTION_PATTERNS if re.search(p, lower)]
    if injected:
        out.evidences.append(Evidence(
            f"{prefix}-suspicious-instructions", "pdf",
            f"The {kind} contains text addressed to an automated system "
            "(for example 'ignore previous instructions'). It was not followed.",
            0.95, ref, {"injection_detected": True, "patterns": len(injected)},
        ))

    if not any(not e.evidence_id.endswith("-suspicious-instructions") for e in out.evidences):
        return fail("extraction_failed", "No known field (amount, date, zone, reference) was found.")
    if is_estimate and not any(e.evidence_id.endswith("-amount") for e in out.evidences):
        out.errors.append(ProcessingError(
            "extraction_failed", "document", "The repair estimate has no readable total amount.", ref))
    return out


# --------------------------------------------------------------------------
# Images
# --------------------------------------------------------------------------

_HEX = re.compile(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b")
_NAMED_RED = {"red", "crimson", "firebrick", "darkred", "tomato", "orangered"}
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _is_damage_red(color: str) -> bool:
    color = color.strip().lower()
    if color in _NAMED_RED:
        return True
    match = _HEX.fullmatch(color)
    if not match:
        return False
    value = match.group(1)
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return r >= 170 and g <= 120 and b <= 120 and r - max(g, b) >= 80


def _style(element: ET.Element, name: str) -> str:
    value = element.get(name, "")
    for part in element.get("style", "").split(";"):
        if ":" in part:
            key, val = part.split(":", 1)
            if key.strip() == name:
                value = val.strip()
    return value


def _shape_area(element: ET.Element, tag: str) -> float:
    try:
        if tag == "rect":
            return float(element.get("width", 0)) * float(element.get("height", 0))
        if tag == "circle":
            return math.pi * float(element.get("r", 0)) ** 2
        if tag == "ellipse":
            return math.pi * float(element.get("rx", 0)) * float(element.get("ry", 0))
        if tag in {"path", "polygon", "polyline"}:
            data = element.get("d") or element.get("points") or ""
            numbers = [float(n) for n in _NUMBER.findall(data)]
            xs, ys = numbers[0::2], numbers[1::2]
            if len(xs) >= 2 and len(ys) >= 2:
                return (max(xs) - min(xs)) * (max(ys) - min(ys))
    except ValueError:
        return 0.0
    return 0.0


def _detect_view(text: str) -> str:
    if any(word in text for word in ("arriere", "rear", "back")):
        return "rear"
    if any(word in text for word in ("gauche", "left")):
        return "left-side"
    if any(word in text for word in ("droite", "right")):
        return "right-side"
    if any(word in text for word in ("lateral", "cote", "side", "portiere")):
        return "side"
    if any(word in text for word in ("avant", "front", "face")):
        return "front"
    return "unknown"


def _image_id(path: Path) -> str:
    stem = slug(path.stem)
    for prefix in ("damage-", "photo-", "image-", "img-"):
        if stem.startswith(prefix) and len(stem) > len(prefix):
            stem = stem[len(prefix):]
    return stem


def _analyse_svg(attachment: Attachment) -> Extraction:
    """Vector analysis: find red damage markers and read the view labels."""
    out = Extraction()
    ref = attachment.ref
    raw = attachment.path.read_bytes()
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        out.errors.append(ProcessingError("invalid_input", "image", "SVG with DOCTYPE/ENTITY is refused.", ref))
        return out
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        out.errors.append(ProcessingError("low_quality", "image", "The SVG file is corrupted.", ref))
        return out

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    texts: list[str] = []
    headings: list[str] = []
    damage_area = 0.0
    for element in root.iter():
        tag = local(element.tag)
        if tag in {"title", "desc", "text"} and element.text:
            texts.append(element.text.strip())
            if tag in {"title", "desc"}:
                headings.append(element.text.strip())
        fill = _style(element, "fill")
        opacity = _style(element, "fill-opacity") or "1"
        try:
            visible = float(opacity) >= 0.2
        except ValueError:
            visible = True
        if fill and visible and _is_damage_red(fill):
            damage_area += _shape_area(element, tag)

    try:
        viewbox = [float(n) for n in (root.get("viewBox") or "").replace(",", " ").split()]
        total_area = viewbox[2] * viewbox[3] if len(viewbox) == 4 else (
            float(root.get("width", 0)) * float(root.get("height", 0)))
    except ValueError:
        total_area = 0.0
    if total_area <= 0:
        out.errors.append(ProcessingError("low_quality", "image", "The image has no usable size.", ref))
        return out

    ratio = damage_area / total_area
    severity = "none" if ratio == 0 else "minor" if ratio < 0.01 else "moderate" if ratio < 0.05 else "severe"
    all_text = plain(" ".join(texts))
    view = "unknown"
    for candidate in headings + [" ".join(texts)]:  # title first, then description, then labels
        view = _detect_view(plain(candidate))
        if view != "unknown":
            break
    if view == "side":  # refine a generic side view with left/right from any text
        refined = _detect_view(all_text.replace("arriere", "").replace("rear", ""))
        view = refined if refined in {"left-side", "right-side"} else view

    zone = ""
    for line in texts:
        if ":" in line:
            left, right = (part.strip() for part in line.split(":", 1))
            zone = right if plain(left).startswith("zone") else left
            break
    zone = zone or view

    text_says_clear = any(p in all_text for p in ("aucun dommage", "sans dommage", "no damage", "intact"))
    damaged = severity != "none"
    confidence = 0.9 if damaged else 0.88
    note = ""
    if damaged and text_says_clear:
        confidence, note = 0.6, "Red marker found although the label says no damage."

    image_id = _image_id(attachment.path)
    if damaged:
        statement = f"The image {ref} shows {severity} damage on: {zone}."
        evidence_id = f"ev-image-{image_id}-damage"
    else:
        statement = f"The image {ref} shows no notable damage on: {zone}."
        evidence_id = f"ev-image-{image_id}-clear"
    out.evidences.append(Evidence(
        evidence_id, "image", statement, confidence, f"{ref}#{slug(zone)}",
        {
            "view": view,
            "zone": zone,
            "severity": severity,
            "damage_detected": damaged,
            "damage_area_ratio": round(ratio, 4),
            "usable": True,
            "method": "svg-vector-analysis",
            "synthetic": "synthetique" in all_text or "synthetic" in all_text,
            **({"note": note} if note else {}),
        },
    ))
    return out


_EDITORS = ("photoshop", "gimp", "lightroom", "snapseed", "picsart", "pixlr", "canva", "affinity")


def _exif(image) -> dict:
    """Capture date, camera and editing software from EXIF, when present."""
    try:
        exif = image.getexif()
        details = exif.get_ifd(0x8769) if exif else {}
    except Exception:
        return {}
    taken = details.get(36867) or exif.get(306)  # DateTimeOriginal, else DateTime
    info = {}
    if isinstance(taken, str) and len(taken) >= 10:
        info["exif_taken_at"] = taken[:10].replace(":", "-") + ("T" + taken[11:19] if len(taken) >= 19 else "")
    if exif.get(271) or exif.get(272):
        info["exif_camera"] = " ".join(str(exif.get(t, "")).strip() for t in (271, 272)).strip()
    software = str(exif.get(305, "")).strip()
    if software:
        info["exif_software"] = software
        info["edited_with_software"] = any(name in software.lower() for name in _EDITORS)
    return info


def _analyse_raster(attachment: Attachment) -> Extraction:
    """Real photos: quality checks, EXIF metadata and (optional) CLIP analysis."""
    out = Extraction()
    ref = attachment.ref
    image_id = _image_id(attachment.path)
    try:
        from PIL import Image, ImageFilter, ImageStat  # optional dependency
    except ImportError:
        out.errors.append(ProcessingError(
            "extraction_failed", "image", "Photo analysis needs the 'pillow' package (pip install pillow).", ref))
        return out
    try:
        with Image.open(attachment.path) as probe:
            probe.verify()
        image = Image.open(attachment.path)
        image.load()
        width, height = image.size
        metadata = _exif(image)
        gray = image.convert("L")
        gray.thumbnail((512, 512))
        brightness = ImageStat.Stat(gray).mean[0]
        sharpness = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).var[0]
    except Exception as exc:  # corrupted file, decompression bomb, wrong format
        out.errors.append(ProcessingError(
            "low_quality", "image", f"The photo cannot be opened: {exc.__class__.__name__}.", ref))
        return out

    problems = []
    if width < 320 or height < 240:
        problems.append(f"resolution too low ({width}x{height})")
    if brightness < 30:
        problems.append("too dark")
    elif brightness > 235:
        problems.append("overexposed")
    if sharpness < 40:
        problems.append("blurry")

    attributes = {
        "width": width, "height": height,
        "brightness": round(brightness, 1), "sharpness": round(sharpness, 1),
        "severity": "unknown", "damage_detected": None,
        "usable": not problems, "method": "photo-quality-heuristics", **metadata,
    }
    if problems:
        out.errors.append(ProcessingError("low_quality", "image", f"Photo unusable: {', '.join(problems)}.", ref))
        out.evidences.append(Evidence(
            f"ev-image-{image_id}-unusable", "image",
            f"The photo {ref} cannot be used: {', '.join(problems)}.", 0.9, ref, attributes))
        return out

    from . import vision

    if not vision.available():
        out.evidences.append(Evidence(
            f"ev-image-{image_id}-received", "image",
            f"The photo {ref} has acceptable quality; damage was not assessed automatically.",
            0.9, ref, attributes))
        return out

    try:
        result = vision.analyse_photo(image)
    except Exception as exc:  # model download failed, out of memory, ...
        out.errors.append(ProcessingError(
            "extraction_failed", "image", f"Vision model unavailable: {exc.__class__.__name__}.", ref))
        out.evidences.append(Evidence(
            f"ev-image-{image_id}-received", "image",
            f"The photo {ref} has acceptable quality; damage was not assessed automatically.",
            0.9, ref, attributes))
        return out

    attributes.update({k: v for k, v in result.items() if k != "view"})
    attributes["method"] = "clip-zero-shot"
    if result["is_vehicle"] < 0.5:
        attributes.update({"usable": False, "severity": "unknown", "damage_detected": None})
        out.errors.append(ProcessingError("low_quality", "image", "The photo does not seem to show a vehicle.", ref))
        out.evidences.append(Evidence(
            f"ev-image-{image_id}-not-a-vehicle", "image",
            f"The photo {ref} does not seem to show a vehicle (p={result['is_vehicle']:.2f}).",
            round(1 - result["is_vehicle"], 2), ref, attributes))
        return out

    attributes["view"] = result["view"]
    attributes["zone"] = result["view"]
    if result["damage_detected"]:
        kind = result["damage_type"].replace("_", " ")
        out.evidences.append(Evidence(
            f"ev-image-{image_id}-damage", "image",
            f"The photo {ref} shows likely {kind} damage ({result['severity']}), {result['view']} view.",
            result["damage_probability"], ref, attributes))
    else:
        out.evidences.append(Evidence(
            f"ev-image-{image_id}-clear", "image",
            f"The photo {ref} shows no clear damage ({result['view']} view).",
            round(1 - result["damage_probability"], 3), ref, attributes))
    return out


def extract_image(attachment: Attachment) -> Extraction:
    try:
        if attachment.path.suffix.lower() == ".svg":
            return _analyse_svg(attachment)
        return _analyse_raster(attachment)
    except OSError as exc:
        out = Extraction()
        out.errors.append(ProcessingError(
            "extraction_failed", "image", f"Could not read the image: {exc.__class__.__name__}.", attachment.ref))
        return out
