"""Between the eye machines and the EHR. Runs on one computer inside the clinic:  python bridge.py bridge.json

Machines speak DICOM: they ask who is here today (modality worklist), and they send their pictures (C-STORE). This program passes both on and decides nothing: whose a picture is, is
worked out by the EHR (backend/app/machine_pictures.py). It keeps no picture and writes no patient's name anywhere. A machine hears "stored" only after the EHR has stored the file for good; on
everything else it hears "failed", keeps the picture, and can send it again.

It answers only machines that stand in bridge.json, with their name AND their address, and only on an address inside the clinic: DICOM itself has neither password nor encryption."""
import ipaddress
import json
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

from pydicom.dataset import Dataset
from pynetdicom import AE, AllStoragePresentationContexts, evt
from pynetdicom.presentation import build_context
from pydicom.uid import AllTransferSyntaxes

ECHO, WORKLIST = "1.2.840.10008.1.1", "1.2.840.10008.5.1.4.31"
OK, TRY_AGAIN, NOT_THIS, NOT_YOU = 0x0000, 0xA700, 0xC000, 0x0124      # DICOM's answers: stored | out of resources | cannot be understood | not allowed


def settings(path: str) -> dict:
    """bridge.json, or a sentence that says what is wrong with it."""
    at = pathlib.Path(path).resolve()
    c = json.loads(at.read_text(encoding="utf-8"))
    listen = ipaddress.ip_address(c.get("listen", "127.0.0.1"))
    if listen.is_unspecified or not listen.is_private:
        raise SystemExit("listen: give this computer's own address inside the clinic's network (not 0.0.0.0, and never a public address).")
    url = urllib.parse.urlsplit(c["ehr"])
    if url.scheme != "https" and url.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("ehr: pictures leave this computer, so the address has to begin with https://")
    machines = {}
    for m in c["machines"]:
        machines[m["ae_title"].strip()] = {"name": m["name"], "address": str(ipaddress.ip_address(m["address"])), "makes": m.get("makes")}
    if not machines:
        raise SystemExit("machines: none is named, so nobody could send anything.")
    return {"ehr": c["ehr"].rstrip("/"), "key": (at.parent / c["key_file"]).read_text().strip(), "listen": str(listen), "port": int(c.get("port", 11112)), "ae_title": c.get("ae_title", "AETHERIS"), "machines": machines}


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):      # the key goes to the EHR's address and nowhere else
        return None


class Bridge:
    def __init__(self, c: dict, say=print):
        self.c, self.say = c, say
        self.web = urllib.request.build_opener(urllib.request.ProxyHandler({}), Stay)

    def ask(self, path: str, machine: dict, data: bytes | None = None, seconds=60):
        """(HTTP status, answer); status 0 = no answer."""
        heads = {"Authorization": "Bearer " + self.c["key"], "X-Machine": urllib.parse.quote(machine["name"]), "Content-Type": "application/dicom"}
        if machine["makes"]:
            heads["X-Makes"] = machine["makes"]
        try:
            with self.web.open(urllib.request.Request(self.c["ehr"] + path, data=data, headers=heads), timeout=seconds) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as exc:
            return exc.code, None
        except (OSError, ValueError):
            return 0, None

    def who(self, event) -> dict | None:
        asks = event.assoc.requestor
        m = self.c["machines"].get(str(asks.ae_title).strip())
        if m and m["address"] == str(ipaddress.ip_address(asks.address)):
            return m
        self.say(f"refused: {asks.ae_title!s} at {asks.address} does not stand in the settings")
        return None

    def store(self, event):
        m = self.who(event)
        if not m:
            return NOT_YOU
        status, answer = self.ask("/machine/pictures", m, event.encoded_dataset())      # byte for byte as it was sent
        if status == 201 and answer and answer.get("status") in ("filed", "held", "already"):
            self.say(f"{m['name']}: {answer['status']}")
            return OK
        self.say(f"{m['name']}: NOT stored ({status or 'the EHR does not answer'})")
        return NOT_THIS if status in (413, 415, 422) else TRY_AGAIN

    def find(self, event):
        m = self.who(event)
        if not m:
            yield 0xA700, None
            return
        status, people = self.ask("/machine/worklist", m, seconds=15)
        if status != 200:
            self.say(f"{m['name']}: no list ({status or 'the EHR does not answer'})")
            yield 0xA700, None
            return
        q = event.identifier
        for p in people:
            if fits(q, p):
                if event.is_cancelled:
                    yield 0xFE00, None
                    return
                yield 0xFF00, entry(q, p, str(event.assoc.requestor.ae_title).strip())

    def start(self, block=True):
        ae = AE(ae_title=self.c["ae_title"])
        ae.require_calling_aet = list(self.c["machines"])      # others are turned away before they have said anything
        ae.supported_contexts = [build_context(x.abstract_syntax, AllTransferSyntaxes) for x in AllStoragePresentationContexts]
        ae.add_supported_context(ECHO)
        ae.add_supported_context(WORKLIST)
        ae.maximum_associations = 20
        return ae.start_server((self.c["listen"], self.c["port"]), block=block, evt_handlers=[
            (evt.EVT_C_STORE, self.store), (evt.EVT_C_FIND, self.find), (evt.EVT_C_ECHO, lambda e: OK if self.who(e) else NOT_YOU)])


def fits(q: Dataset, p: dict) -> bool:
    """A technician typed the beginning of a name, or a number. Nothing typed = everybody who is here."""
    name = str(q.get("PatientName") or "").strip().casefold().rstrip("*")
    if name:
        parts = name.replace(",", "^").replace("*", "").split("^")
        if not p["family"].casefold().startswith(parts[0].strip()) or len(parts) > 1 and not p["given"].casefold().startswith(parts[1].strip()):
            return False
    number = str(q.get("PatientID") or "").strip().strip("*")
    return not number or p["number"] == number


def entry(q: Dataset, p: dict, machine: str) -> Dataset:
    ds, step = Dataset(), Dataset()
    ds.SpecificCharacterSet = "ISO_IR 192"
    ds.PatientName, ds.PatientID, ds.PatientBirthDate, ds.PatientSex = f"{p['family']}^{p['given']}", p["number"], p["dob"].replace("-", ""), p["sex"]
    ds.StudyInstanceUID, ds.AccessionNumber, ds.ReferringPhysicianName = p["study_uid"], "", ""
    ds.RequestedProcedureID, ds.RequestedProcedureDescription = p["number"][2:18], "Eye imaging"
    asked = (q.get("ScheduledProcedureStepSequence") or [Dataset()])[0]
    step.Modality = str(asked.get("Modality") or "") or "OP"
    step.ScheduledStationAETitle, step.ScheduledPerformingPhysicianName = machine, ""
    step.ScheduledProcedureStepStartDate, step.ScheduledProcedureStepStartTime = p["since"][:10].replace("-", ""), p["since"][11:19].replace(":", "")
    step.ScheduledProcedureStepID, step.ScheduledProcedureStepDescription = p["number"][2:18], "Eye imaging"
    ds.ScheduledProcedureStepSequence = [step]
    return ds


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    c = settings(sys.argv[1])
    print(f"waiting for {', '.join(m['name'] for m in c['machines'].values())} on {c['listen']}:{c['port']}", flush=True)
    Bridge(c, lambda s: print(s, flush=True)).start()
