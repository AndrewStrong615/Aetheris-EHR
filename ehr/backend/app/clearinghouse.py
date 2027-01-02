"""Where 837 files go. One small interface so a real clearinghouse can replace the stub.

CLEARINGHOUSE=stub (default): writes the file to OUTBOX_DIR and answers "accepted", nothing leaves
the machine; eligibility (270/271), prior auth and remittance (835) answer from simple
made-up rules. A real client (e.g. Waystar) needs a signed contract and BAA, enrolment with each payer,
API credentials and the vendor's API spec; it then also has to read 999 / 277CA acknowledgements.
"""
import datetime as dt
import os
import pathlib
from dataclasses import dataclass, field

from . import x12
from .x12 import medicare


class NotSent(Exception):
    """The submission certainly did not reach the clearinghouse (e.g. connection refused, HTTP 503 before upload).
    An adapter raises it only when it KNOWS nothing was received: the worker then retries later by itself.
    Any other exception from submit() is treated as "may have been received", so a person checks before resending."""


@dataclass
class Result:
    status: str          # submitted | accepted | rejected
    reference: str
    detail: str = ""
    ack_999: str | None = None     # syntax acknowledgement of the file (A accepted, R rejected)
    ack_277ca: str | None = None   # claim-level acknowledgement from the payer side


@dataclass
class Eligibility:            # what a 271 response boils down to for the front desk
    active: bool
    plan_name: str = ""
    copay: float | None = None
    deductible_remaining: float | None = None
    detail: str = ""
    coinsurance: int | None = None      # percent the patient pays after the deductible; None: the answer does not say


@dataclass
class Remittance:             # one claim's line in an 835: paid, or denied with a CARC reason code
    status: str               # paid | denied
    paid_amount: float = 0.0
    patient_responsibility: float = 0.0
    adjustment: float = 0.0
    denial_code: str | None = None
    payer_claim_number: str | None = None   # CLP07: how the payer knows this claim (a correction must name it)
    detail: str = ""
    forwarded_to: str | None = None   # the payer passed the claim on to this insurer itself (CLP02 = 19, remark MA18 or N89): sending it again would be a duplicate


@dataclass
class ClaimStatus:            # a 276/277 question about one claim that got no answer
    known: bool               # False: the insurer says that it has no such claim
    detail: str = ""


class StubClearinghouse:
    def __init__(self, outbox=None):
        self.outbox = pathlib.Path(outbox or os.environ.get("OUTBOX_DIR", "outbox"))

    def submit(self, claim_id: str, edi: str) -> Result:
        self.outbox.mkdir(parents=True, exist_ok=True)
        path = self.outbox / f"{claim_id}.837"
        path.write_text(edi)
        ref = f"STUB-{claim_id[:8]}"
        nm1 = next((seg.split("*") for seg in edi.split("~") if seg.startswith("NM1*IL*")), [])
        member = nm1[9] if len(nm1) > 9 else ""
        if not member.strip():   # what a real 277CA does with a claim that names no subscriber ID
            return Result("rejected", ref, "stub 277CA: A7:164 entity's contract/member number missing",
                          ack_999="A (stub)", ack_277ca="A7:164 rejected (stub)")
        return Result("accepted", ref, f"stub: written to {path}, not sent anywhere",
                      ack_999="A (stub)", ack_277ca="A1:20 accepted for processing (stub)")

    def eligibility(self, patient_id: str, edi270: str, member_id: str | None) -> Eligibility:
        """Pretend payer: coverage is active unless the member ID is missing or starts with X."""
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / f"elig-{patient_id}.270").write_text(edi270)
        if not member_id or member_id.upper().startswith("X"):
            return Eligibility(False, detail="stub 271: no active coverage found for this member ID")
        return Eligibility(True, "DEMO PPO (stub)", 40.0, 250.0, "stub 271: not a real payer response", 20)

    def prior_auth(self, cpt_code: str, drug: str | None) -> tuple[str, str | None]:
        """Pretend payer portal: approves everything except 'step therapy' brand drugs tried first."""
        if drug and drug.lower() in {"eylea hd", "vabysmo"}:
            return "denied", None   # many plans want bevacizumab (Avastin) tried first
        return "approved", f"PA-STUB-{cpt_code}-{dt.date.today():%m%d}"

    def can_ask(self, payer: str) -> bool:
        """Does this insurer take requests for an approval electronically (278)? The pretend one does, whatever it is called."""
        return True

    def ask(self, trace: str, edi278: str, facts: str) -> str:
        """Hand over a request and its sheet of facts; the insurer's answer (a 278) comes back at once, or says that it is being looked at. The same trace number twice is the same request."""
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / f"auth-{trace}.278").write_text(edi278)
        (self.outbox / f"auth-{trace}.txt").write_text(facts)
        return self._decide(trace)

    def answer(self, trace: str) -> str | None:
        """What the insurer says now. None: it never got a request with this number."""
        return self._decide(trace, again=True) if (self.outbox / f"auth-{trace}.278").exists() else None

    def _decide(self, trace: str, again=False) -> str:
        """The pretend insurer's made-up rules, so that every answer can be seen. Member number missing or X...: not known. A Medicare number: no approval needed. W...: takes a while (approved when asked again).
        S...: never answers. D...: wants the read of an OCT when the facts hold none. Eylea HD or Vabysmo without bevacizumab (Avastin) in the facts: refused, step therapy. Everything else: one year, 12 treatments."""
        segs, facts = x12.segments((self.outbox / f"auth-{trace}.278").read_text()), (self.outbox / f"auth-{trace}.txt").read_text().lower()
        nm1 = next(s for s in segs if s[:2] == ["NM1", "IL"])
        member, lines = nm1[9] if len(nm1) > 9 else "", [s for s in segs if s[0] == "SV1"]
        codes = {s[1].split(x12.COMP)[1] for s in lines}
        today = dt.datetime.strptime(next(s for s in segs if s[:2] == ["DTP", "AAH"])[3], "%Y%m%d").date()
        hcr, more, said = None, [], ""
        if not member.strip() or member.upper().startswith("X"):
            more, said = [["AAA", "N", "", "75", "C"]], "Member number not found. Check the number on the card and send the request again."      # 75: subscriber not found
        elif medicare(member):
            hcr, said = ["HCR", "NA"], "No approval is required for this service."
        elif member.upper().startswith("S") or member.upper().startswith("W") and not again:
            hcr, said = ["HCR", "A4", "", "0U"], "The request is being looked at."
        elif codes & {"J0177", "J2777"} and not any(x in facts for x in ("bevacizumab", "avastin")):
            hcr, said = ["HCR", "A3", "", "0M"], "Step therapy: bevacizumab (Avastin) has to be tried first, and the record sent shows no treatment with it."
        elif member.upper().startswith("D") and "oct of the macula" not in facts:
            hcr, more, said = ["HCR", "A4", "", "0U"], [["PWK", "77", "EL"]], "Please send the read of an OCT of the macula."
        else:
            hcr = ["HCR", "A1", f"PA-TEST-{trace[:8].upper()}"]
            more = [["DTP", "472", "RD8", f"{today:%Y%m%d}-{today + dt.timedelta(days=364):%Y%m%d}"], ["HSD", "VS", "12"]]
        body = [["BHT", "0007", "11", trace, f"{today:%Y%m%d}", "1200"], ["HL", "1", "", "20", "1"], next(s for s in segs if s[:2] == ["NM1", "X3"]), ["HL", "2", "1", "21", "1"],
                next(s for s in segs if s[:2] == ["NM1", "1P"]), ["HL", "3", "2", "22", "1"], nm1, ["HL", "4", "3", "EV", "1"], ["TRN", "2", trace, "9AETHERISEHR"], hcr, *more, ["MSG", said] if said else None]
        for i, s in enumerate(lines):
            body += [["HL", str(5 + i), "4", "SS", "0"], s]
        return x12._wrap("278", "HI", "005010X217", body, 1, "TESTINSURER", "AETHERISEHR", dt.datetime.now(dt.timezone.utc))

    def remit(self, claim: dict) -> Remittance:
        """Pretend 835: injections (67028) without an approved prior auth are denied CO-197
        (precertification absent); everything else pays 80% of charges minus the copay. Medicare forwards to the second
        insurer (`second`), as it does in real life. A second insurer (`share` = what the first one left) pays 80% of that; a member ID with X is not covered.
        None: no answer yet (a member ID that starts with SLOW or LOST, so that both can be tried)."""
        if (claim.get("member_id") or "").upper().startswith(("SLOW", "LOST")):
            return None
        codes = {c["code"] for c in claim["cpt_codes"]}
        number = f"STUB-PCN-{str(claim['claim_id'])[:8].upper()}"
        if "share" in claim:
            if (claim["member_id"] or "").upper().startswith("X"):
                return Remittance("denied", denial_code="CO-27", payer_claim_number=number, detail="stub 835: no coverage on that day")
            paid = round(float(claim["share"]) * 0.8, 2)
            return Remittance("paid", paid, round(float(claim["share"]) - paid, 2), payer_claim_number=number, detail="stub 835: not a real payment")
        if claim["frequency_code"] == "8":   # everything it paid is taken back, and the patient owes nothing for the visit
            return Remittance("paid", payer_claim_number=number, detail="stub 835: claim taken back, the earlier payment is reversed")
        if "67028" in codes and "67028" not in claim["authorized_cpts"]:
            return Remittance("denied", denial_code="CO-197", payer_claim_number=number,
                              detail="stub 835: precertification/authorization absent for 67028")
        total = float(claim["total_charges"])
        pr = min(float(claim.get("copay") or 0), total)
        paid = round(total * 0.8 - pr, 2) if total * 0.8 > pr else 0.0
        return Remittance("paid", paid, pr, round(total - paid - pr, 2), payer_claim_number=number,
                          detail="stub 835: not a real payment", forwarded_to=claim["second"]["payer"] if claim.get("second") and medicare(claim["member_id"]) else None)

    def claim_status(self, claim: dict) -> ClaimStatus:
        """Pretend 277: LOST claims are not known there, every other one is still being worked on."""
        lost = (claim.get("member_id") or "").upper().startswith("LOST")
        return ClaimStatus(not lost, "stub 277: no claim found" if lost else "received, still being decided")


class WaystarClient:
    def submit(self, claim_id: str, edi: str) -> Result:
        raise NotImplementedError("Waystar needs a contract, BAA, payer enrolment and API credentials first")

    eligibility = prior_auth = remit = claim_status = ask = answer = submit

    def can_ask(self, payer: str) -> bool:
        return False


ADAPTERS = {"stub": StubClearinghouse, "waystar": WaystarClient}


def name():
    n = os.environ.get("CLEARINGHOUSE", "stub")
    if n not in ADAPTERS:
        raise ValueError(f"CLEARINGHOUSE={n!r}: use one of {sorted(ADAPTERS)}")
    return n


def environment():
    """'test' for the stub: its claims are files in an outbox, never a submission to a payer."""
    return "test" if name() == "stub" else "production"


def can_ask(payer: str | None) -> bool:
    """Can this insurer be asked for an approval electronically here? If not, the sheet of facts is printed, as before."""
    try:
        return bool(payer) and get().can_ask(payer)
    except RuntimeError:                                       # no test insurer in production
        return False


def get():
    from . import config
    if name() == "stub" and config.mode() == "production":   # second lock behind config.problems
        raise RuntimeError("the stub clearinghouse is refused in production")
    return ADAPTERS[name()]()
