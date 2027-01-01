"""Makes library.jsonl: the medical references the assistant may look things up in (references.py). Run by hand, never by the EHR:

    python app/reference_library/build.py

ONLY ARTICLES ANYBODY MAY USE, ALSO IN A PRODUCT: the licence is read from PubMed Central's own record and must be exactly CC BY or CC0. "NC" (not for business), "ND" (not to be cut into pieces), author
manuscripts and everything else are refused here, also when somebody adds them to ARTICLES. The well known guidelines of the American Academy of Ophthalmology, StatPearls, UpToDate or NICE are
copyrighted and must not be added. Retracted articles are refused. Every passage keeps title, journal, year, licence and link, because CC BY asks for the source to be named wherever the words are shown.

These are published reviews and guidelines, chosen by us and read by no eye doctor: BEFORE REAL USE one must go through the list."""
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"      # PubMed Central's open-access files
FREE = {"CC BY": "CC BY", "CC0": "CC0"}
ARTICLES = """
PMC10838429 PMC13862931
PMC12558968 PMC11395781
PMC8760882 PMC8781865 PMC13857403 PMC13282031
PMC10267834
PMC12460366 PMC9267824 PMC13666129 PMC13604911 PMC8602385 PMC8862628
PMC10920725 PMC5710136 PMC5444028 PMC11036595
PMC12429233 PMC11921248 PMC11051457
PMC12942910 PMC8876683
PMC13073282 PMC11921250
PMC12388293 PMC10217501
PMC6410624 PMC8470573
PMC11899953
PMC11306586 PMC10999893
PMC9927059 PMC11182101
PMC6166610 PMC11306398
PMC6098904
PMC13528843
PMC13048887 PMC13204035 PMC11608889
PMC10629503 PMC6390520
""".split()
LONG = 1100      # characters of a passage: about one paragraph, short enough to be quoted beside an answer
LEAVE_OUT = re.compile(r"reference|acknowledg|funding|conflict|competing|author contribution|supplement|data availab|abbreviation|ethic|disclosure|disclaimer|consent|search strateg|literature search|^methods?$|methodology|materials and methods", re.I)


def fetch(pmcid: str, kind: str) -> tuple[bytes, int]:
    for v in range(6, 0, -1):      # the newest version
        try:
            with urllib.request.urlopen(f"{BUCKET}/{pmcid}.{v}/{pmcid}.{v}.{kind}", timeout=40) as r:
                return r.read(), v
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
    raise SystemExit(f"{pmcid}: not in PubMed Central's open files")


def words(el) -> str:
    """The text of a paragraph without its tables, pictures, formulas and the numbers that point to the literature."""
    out = [el.text or ""]
    for x in el:
        if x.tag not in ("table-wrap", "fig", "disp-formula", "boxed-text", "supplementary-material") and not (x.tag == "xref" and x.get("ref-type") in ("bibr", "fn")):
            out.append(words(x))
        out.append(x.tail or "")
    return "".join(out)


def tidy(s: str) -> str:
    s = " ".join(s.split())
    s = re.sub(r"[\[(][\s,;–—-]*[\])]", "", s)                       # what is left of "[12, 13]"
    return " ".join(re.sub(r"\s+([.,;:)])", r"\1", s).split())


def passages(body):
    """(heading, text): paragraphs of one section joined until they are LONG."""
    def walk(sec, path):
        t = sec.find("title")
        name = tidy(words(t)) if t is not None else ""
        if name and LEAVE_OUT.search(name):
            return
        path = [*path, re.sub(r"^[\d.]+\s*", "", name)] if name else path
        have = ""
        for x in sec:
            if x.tag == "sec":
                if have:
                    yield path, have
                    have = ""
                yield from walk(x, path)
            elif x.tag in ("p", "list"):
                for part in ([x] if x.tag == "p" else x.iter("p")):
                    text = tidy(words(part))
                    if not text:
                        continue
                    if have and len(have) + len(text) > LONG:
                        yield path, have
                        have = ""
                    have = f"{have} {text}".strip()
        if have:
            yield path, have
    yield from walk(body, [])


def split(text: str):
    """A long paragraph in pieces that end with a sentence."""
    now = ""
    for s in re.split(r"(?<=[a-z0-9)%]\.)\s+(?=[A-Z])", text):
        if now and len(now) + len(s) > LONG * 1.4:
            yield now
            now = ""
        now = f"{now} {s}".strip()
    yield now


def main():
    out, n = [], 0
    for pmcid in dict.fromkeys(ARTICLES):
        about, _ = fetch(pmcid, "json")
        d = json.loads(about)
        if d.get("license_code") not in FREE or d.get("is_retracted") or d.get("is_manuscript"):
            raise SystemExit(f"{pmcid}: licence {d.get('license_code')!r}, retracted {d.get('is_retracted')}: must not be used")
        xml, _ = fetch(pmcid, "xml")
        root = ET.fromstring(xml)
        art = root if root.tag == "article" else root.find(".//article")
        names = [tidy(words(x)) for x in art.findall("./front/article-meta/contrib-group/contrib[@contrib-type='author']/name/surname")]
        src = {"id": pmcid, "title": tidy(d["title"]), "authors": (names[0] + " et al.") if len(names) > 1 else "".join(names) or "",
               "journal": d["citation"].split(".")[0], "year": int(re.search(r"\b(20\d\d)\b", d["citation"])[1]), "licence": FREE[d["license_code"]], "url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"}
        got = []
        abstract = art.find("./front/article-meta/abstract")
        for path, text in [*([(["Abstract"], tidy(" ".join(words(p) for p in abstract.iter("p"))))] if abstract is not None else []), *passages(art.find("body"))]:
            got += [{"h": " / ".join(p for p in path if p)[-160:], "t": x} for x in split(text) if len(x) > 120]
        out.append(json.dumps({**src, "passages": got}, ensure_ascii=False, separators=(",", ":")))
        n += len(got)
        print(f"{pmcid} {src['licence']:5} {src['year']} {len(got):4} {src['authors']} {src['title'][:70]}", file=sys.stderr)
    Path(__file__).with_name("library.jsonl").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(out)} articles, {n} passages", file=sys.stderr)


if __name__ == "__main__":
    main()
