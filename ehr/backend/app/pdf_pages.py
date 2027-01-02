"""One paper file -> its pages, as pictures and as the words on them. Runs as a program of its own (documents.pages), because the file comes from outside: a PDF made to crash or to eat the memory
takes this process down and not the server. In: the file (PDF, JPEG or PNG). Out: JSON {"pages": [{"png": base64, "text": str}]} or {"refused": why}."""
import base64
import io
import json
import shutil
import subprocess
import sys

MOST = 60            # pages
DOTS = 170           # per inch: a fax has 200 x 100 to 200 x 200, and small print stays readable
WIDEST = 2600        # dots
MANY = 20000         # letters of one page; a longer one is marked, because a second patient may stand further down
CUT = "\n\u241e not read to its end"      # document_reading.CUT


def _png(img) -> bytes:
    img = img.convert("L") if _grey(img) else img.convert("RGB")
    img.thumbnail((WIDEST, WIDEST))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def _grey(img) -> bool:
    small = img.convert("RGB").resize((64, 64))
    return all(max(c) - min(c) < 24 for c in small.get_flattened_data())


def _pictured(page, w: float, h: float) -> bool:
    """Pictures cover a third of the page or more."""
    from pypdfium2 import raw
    area = 0
    for o in page.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,), max_depth=4):
        x0, y0, x1, y1 = o.get_bounds() if hasattr(o, "get_bounds") else o.get_pos()
        area += max(0, min(x1, w) - max(x0, 0)) * max(0, min(y1, h) - max(y0, 0))
    return area > w * h / 3


def _read(png: bytes) -> str:
    """The words of a page that holds none (a fax is a picture): with Tesseract, if this computer has it. Without it the paper waits without a name, and a person reads it."""
    if not (tool := shutil.which("tesseract")):
        return ""
    try:
        return subprocess.run([tool, "-", "-", "--dpi", str(DOTS)], input=png, capture_output=True, timeout=25, check=True).stdout.decode("utf-8", "replace")
    except (subprocess.SubprocessError, OSError):
        return ""


def main(data: bytes) -> dict:
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 60_000_000
    pages = []
    if data.startswith(b"%PDF-"):
        import pypdfium2 as pdfium
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError:
            return {"refused": "this PDF cannot be opened (damaged, or locked with a password)"}
        if not 1 <= len(pdf) <= MOST:
            return {"refused": f"a paper has 1 to {MOST} pages, this one has {len(pdf)}"}
        pdf.init_forms()      # what was typed into the boxes of a form is drawn too
        for page in pdf:
            w, h = page.get_size()
            text = page.get_textpage().get_text_bounded()
            if len(text.split()) < 40 and w * h and _pictured(page, w, h):      # a fax: one picture, and above it only the stamp of the fax line. Those words must not look like all that stands there
                stamp, text = text, None
                pages.append((page.render(scale=min(DOTS / 72, WIDEST / max(w, h, 1))).to_pil(), text, stamp))
                continue
            pages.append((page.render(scale=min(DOTS / 72, WIDEST / max(w, h, 1))).to_pil(), text, ""))
    elif data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n")):
        try:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data), formats=("JPEG", "PNG")))
            img.load()
        except Exception:      # noqa: BLE001   whatever is wrong with it
            return {"refused": "this picture cannot be opened"}
        pages.append((img, None, ""))
    else:
        return {"refused": "only PDF, JPEG and PNG"}
    out = []
    for img, text, stamp in pages:
        png = _png(img)
        if not (text or "").strip():
            text = f"{stamp}\n{seen}" if (seen := _read(png)).strip() else ""
        out.append({"png": base64.b64encode(png).decode(), "text": clean if len(clean := "".join(c if c >= " " or c in "\n\t" else " " if c != "\r" else "" for c in text)) <= MANY else clean[:MANY] + CUT})
    return {"pages": out}


if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
        resource.setrlimit(resource.RLIMIT_CPU, (90, 90))
    except (ImportError, ValueError, OSError):
        pass      # not on this system: the time limit of the caller stands
    sys.stdout.write(json.dumps(main(sys.stdin.buffer.read())))
