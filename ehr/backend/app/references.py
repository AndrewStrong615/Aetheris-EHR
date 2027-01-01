"""The medical references the assistant may look things up in: a small library that lies in this folder (reference_library/library.jsonl, made by build.py), published reviews and guidelines whose
licence lets anybody use them (CC BY, CC0). Nothing is asked of a website: what a doctor looks for stays here.

  POST /assistant/references  {"words": "hydroxychloroquine screening interval"}  -> the passages that hold these words best

General knowledge about a disease, never about this patient, and never mixed with the chart: the page shows it under its own heading with title, journal, year, licence and link (CC BY asks for that).
It is a search for words (BM25), so it finds what was written in similar words and says nothing about what the library lacks."""
import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import auth
from .main import app

LIBRARY = Path(__file__).parent / "reference_library" / "library.jsonl"
MOST, PER_ARTICLE = 6, 3
SMALL = frozenset("a an and are as at be been by can do does for from has have how i if in is it its may not of on or our should that the their there these this to was we were what when which who will with you patient patients eye eyes".split())
# how a doctor says it -> the words of the articles
SHORT = {"plaquenil": "hydroxychloroquine", "hcq": "hydroxychloroquine", "crao": "central retinal artery occlusion", "gca": "giant cell arteritis", "iih": "idiopathic intracranial hypertension", "pvd": "posterior vitreous detachment",
         "rd": "retinal detachment", "rrd": "rhegmatogenous retinal detachment", "slt": "selective laser trabeculoplasty", "amd": "age-related macular degeneration", "namd": "neovascular age-related macular degeneration", "ga": "geographic atrophy",
         "rvo": "retinal vein occlusion", "crvo": "central retinal vein occlusion", "brvo": "branch retinal vein occlusion", "dr": "diabetic retinopathy", "npdr": "nonproliferative diabetic retinopathy", "pdr": "proliferative diabetic retinopathy",
         "dme": "diabetic macular edema", "cme": "cystoid macular edema", "ded": "dry eye disease", "mgd": "meibomian gland dysfunction", "cxl": "cross-linking", "hzo": "herpes zoster ophthalmicus", "shingles": "herpes zoster", "poag": "primary open-angle glaucoma",
         "ekc": "epidemic keratoconjunctivitis", "pink": "conjunctivitis", "ulcer": "ulcer keratitis", "lazy": "amblyopia", "nearsightedness": "myopia", "ozurdex": "dexamethasone implant", "vabysmo": "faricimab", "eylea": "aflibercept", "lucentis": "ranibizumab",
         "avastin": "bevacizumab", "syfovre": "pegcetacoplan", "izervay": "avacincaptad", "oedema": "edema", "glaucomatous": "glaucoma", "papilloedema": "papilledema", "ischaemic": "ischemic"}


def _stem(w: str) -> str:
    for end in ("ies", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 4 and not w.endswith(("ss", "itis", "osis", "asis", "us")):
            return w[:-len(end)] + ("y" if end == "ies" else "")
    return w


def _tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+(?:\.\d+)?", text.lower()):
        out += [_stem(x) for x in re.findall(r"[a-z0-9.]+", SHORT.get(w, w)) if x not in SMALL]
    return out


@lru_cache(maxsize=1)
def _index():
    rows, where = [], {}
    for line in LIBRARY.read_text(encoding="utf-8").splitlines():
        a = json.loads(line)
        src = {k: a[k] for k in ("id", "title", "authors", "journal", "year", "licence", "url")}
        for p in a["passages"]:
            n = Counter(_tokens(p["t"]))
            n.update(_tokens(p["h"]))
            n.update(set(_tokens(a["title"])))      # every passage of an article about CRAO is about CRAO, also where it says "the disease"
            for w, k in n.items():
                where.setdefault(w, []).append((len(rows), k))
            rows.append((src, p["h"], p["t"], sum(n.values())))
    return rows, where, sum(r[3] for r in rows) / len(rows)


def search(words: str, most: int = MOST) -> list[dict]:
    rows, where, mean = _index()
    asked, score, hit = list(dict.fromkeys(_tokens(words))), Counter(), Counter()
    for w in asked:
        found = where.get(w, [])
        rare = math.log(1 + (len(rows) - len(found) + 0.5) / (len(found) + 0.5))
        for i, k in found:
            score[i] += rare * k * 2.2 / (k + 1.2 * (0.25 + 0.75 * rows[i][3] / mean))
            hit[i] += rare
    whole = sum(math.log(1 + (len(rows) - len(where.get(w, [])) + 0.5) / (len(where.get(w, [])) + 0.5)) for w in asked if w in where) or 1      # a word the library does not know at all is named beside the answer (`unknown`)
    out, per = [], Counter()
    for i, _ in sorted(score.items(), key=lambda x: (-x[1], x[0])):
        src, head, text, _ = rows[i]
        if hit[i] < whole * 0.5 or per[src["id"]] >= PER_ARTICLE:      # a passage that shares one everyday word with the question is no answer to it
            continue
        per[src["id"]] += 1
        out.append({**src, "part": head, "text": text})
        if len(out) == most:
            break
    return out


class Look(BaseModel):
    model_config = ConfigDict(extra="forbid")
    words: str = Field(min_length=2, max_length=300)


@app.post("/assistant/references")
def look(b: Look, _=Depends(auth.require_role("provider", "technician", "frontdesk", "biller", "admin"))):
    where = _index()[1]
    return {"passages": search(b.words), "unknown": [w for w in dict.fromkeys(_tokens(b.words)) if w not in where]}
