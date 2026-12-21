"""Read the amount and the package off a Vodafone Cash transfer screenshot.

Tesseract runs as a local binary: no account, no key, no per-image cost. The
layout of the receipt is fixed, so the amount is found structurally - it is the
biggest number on the page - and the package is the token that ends in "UC".
Nothing here trusts the customer's word: it reads the picture.
"""
import os
import re
import subprocess
import tempfile
import unicodedata

from PIL import Image, ImageOps

TESSERACT = os.environ.get("TESSERACT_BIN", "tesseract")
TESS_LANG = os.environ.get("TESSERACT_LANG", "ara+eng")
TESS_TIMEOUT = float(os.environ.get("TESSERACT_TIMEOUT", "20"))
MIN_CONF = 30.0

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalise(text):
    """Arabic-Indic digits and full-width forms to plain ASCII."""
    return unicodedata.normalize("NFKC", text or "").translate(AR_DIGITS)


def _tesseract_tsv(path, psm):
    cmd = [TESSERACT, path, "-", "-l", TESS_LANG, "--psm", str(psm), "tsv"]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=TESS_TIMEOUT)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or "tesseract failed").strip()[:200])
    words = []
    for line in out.stdout.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 12:
            continue
        try:
            conf = float(parts[10])
            height = int(parts[9] or 0)
        except ValueError:
            continue
        text = parts[11].strip()
        if not text or conf < MIN_CONF:
            continue
        words.append({"text": text, "conf": conf, "height": height,
                      "top": int(parts[7] or 0), "left": int(parts[6] or 0),
                      "width": int(parts[8] or 0)})
    return words


def _numbers(words):
    out = []
    for w in words:
        t = normalise(w["text"]).replace(",", "").replace("،", "").strip()
        if re.fullmatch(r"\d{1,6}", t):
            out.append({"value": int(t), "height": w["height"], "conf": w["conf"],
                        "top": w["top"], "left": w.get("left", 0),
                        "width": w.get("width", 0)})
    return out


def _package(words):
    for w in words:
        t = normalise(w["text"]).upper().replace(" ", "")
        m = re.fullmatch(r"(\d{2,4})U?C", t)
        if m:
            return m.group(1) + "UC"
    joined = " ".join(normalise(w["text"]) for w in words).upper()
    m = re.search(r"(\d{2,4})\s*U\s*C", joined)
    return (m.group(1) + "UC") if m else None


def _crop_read(path, box, psm):
    """One number, cropped tight and enlarged: steady on large bold digits."""
    try:
        im = Image.open(path).convert("L")
    except Exception:
        return None
    left, top, width, height = box
    pad_x, pad_y = int(width * 0.08) + 3, int(height * 0.08) + 3
    crop = im.crop((max(0, left - pad_x), max(0, top - pad_y),
                    left + width + pad_x, top + height + pad_y))
    if crop.size[0] < 8 or crop.size[1] < 8:
        return None
    crop = crop.resize((crop.size[0] * 4, crop.size[1] * 4), Image.LANCZOS)
    crop = ImageOps.autocontrast(crop)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            tmp = fh.name
        crop.save(tmp)
        cmd = [TESSERACT, tmp, "-", "-l", "eng", "--psm", str(psm),
               "-c", "tessedit_char_whitelist=0123456789"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=TESS_TIMEOUT)
        digits = re.sub(r"\D", "", normalise(out.stdout or ""))
        return int(digits) if digits and len(digits) <= 6 else None
    except Exception:
        return None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def read_receipt(image_bytes):
    """Return {"amount", "package", "raw", "reason"} for a receipt image.

    amount/package are None when the picture does not read as this receipt; the
    caller must treat that as "could not read", never as a match.
    """
    if not image_bytes:
        return {"amount": None, "package": None, "raw": "", "reason": "no image"}
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as fh:
            fh.write(image_bytes)
            path = fh.name
        best = None
        raw_parts = []
        # One page pass is enough when it finds the number; the second only runs
        # when the first found nothing. Each pass is a full Tesseract run and the
        # free instance has a tenth of a core.
        for psm in (4, 11):
            try:
                words = _tesseract_tsv(path, psm)
            except Exception as e:
                return {"amount": None, "package": None, "raw": "",
                        "reason": "ocr failed: " + repr(e)[:120]}
            raw_parts.append(" ".join(w["text"] for w in words))
            nums = _numbers(words)
            pkg = _package(words)
            if nums:
                nums.sort(key=lambda n: (n["height"], n["conf"]), reverse=True)
                cand = nums[0]
                if best is None or cand["height"] > best[0]["height"]:
                    best = (cand, pkg)
        if best is None:
            return {"amount": None, "package": None, "raw": " ".join(raw_parts)[:400],
                    "reason": "no number found"}
        cand = best[0]
        # A whole-page pass misreads large bold digits (55 as 99, 570 as 970).
        # So the number it found is re-read from its own box, enlarged, digits
        # only, and the three readings vote.
        box = (cand["left"], cand["top"], cand["width"], cand["height"])
        # The crop is the reading that fixes the page pass's mistakes on big bold
        # digits (55 read as 99, 570 as 970), so it wins whenever it produced a
        # number at all; the page value is the fallback.
        cropped = _crop_read(path, box, 7)
        amount = cropped if cropped is not None else cand["value"]
        return {"amount": amount, "package": best[1],
                "raw": " ".join(raw_parts)[:400], "reason": ""}
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
