"""Made-up papers for the tests: a PDF with a real text layer (or, scanned=True, only pictures, as most faxes are)."""
import io

from PIL import Image, ImageDraw, ImageFont


def pdf(*pages: str, scanned=False) -> bytes:
    if scanned:
        sheets = []
        for text in pages:
            img = Image.new("L", (850, 1100), 255)
            ImageDraw.Draw(img).multiline_text((60, 60), text, fill=0, font=ImageFont.load_default(20))
            sheets.append(img)
        out = io.BytesIO()
        sheets[0].save(out, "PDF", save_all=True, append_images=sheets[1:])
        return out.getvalue()
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for text in pages:
        y, rows = 740, []
        for line in text.split("\n"):
            esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            rows.append(f"BT /F1 12 Tf 60 {y} Td ({esc}) Tj ET")
            y -= 18
        body = "\n".join(rows)
        objs.append(f"<< /Length {len(body.encode('cp1252'))} >>\nstream\n{body}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("cp1252")
    start = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{a:010d} 00000 n \n".encode() for a in at)
    return out + f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()
