"""Makes the sentences the small reading model is taught with: what somebody may say to the assistant -> the same thing in the assistant's own wording.

Every name, birthday and complaint is invented here by chance; nothing comes from a clinic. The right-hand side is always one of the wordings the EHR understands
already (web/lib/assistant/commands.ts, talk.ts; app/kinds.py, who.py ...), or "none". So the model can only ever say things the EHR's own rules know, and those
rules, not the model, decide what happens (web/lib/assistant/reader.ts checks its answer word by word).

  python sentences.py 60000 > data.jsonl        (SEED=1 is another set)

To teach it a new way of saying something: add a line to the right list below, train again (README.md)."""
import json
import os
import random
import re
import sys
from pathlib import Path

R = random.Random(int(os.environ.get("SEED", "0")))
TESTS = Path(__file__).parent.parent / "backend/tests"
pick = R.choice
chance = lambda p: R.random() < p

# ---------- what stands in the gaps ----------
FIRST = """Nora Omar Ada Ben Maria Otto Lena Sam Ivy Hugo Rosa Karl Mia Leo Anna Paul Ruth Carlos Elena Victor Grace Henry Alice Frank Judith Pedro Sofia Ahmed Fatima Wei Mei Ravi Priya Kofi Amara Olga Ivan Marta Luis Carmen Diego
Hannah Isaac Jacob Leah Martin Nadia Oscar Petra Quentin Rachel Simon Tara Ursula Vera Walter Xavier Yusuf Zoe April June Mark Rose Will Grant Hope Faith Joy Dawn Art Bill Drew Skip Sandy Rich Pat Chris Alex Jordan Terry Deshawn
Keisha Tyrone Latoya Siobhan Niamh Bjorn Ingrid Anh Linh Minh Hiroshi Yuki Soo-Jin Jae Mohammed Aisha Abdul Zainab Dmitri Svetlana Giovanni Francesca Jean-Pierre Amelie Wolfgang Helga Agnieszka Piotr Thandiwe Sipho Kwame Esi
Gertrude Ernest Mabel Clarence Dolores Eugene Florence Gilbert Hazel Irving Jerome Lucille Maurice Norma Opal Percy Roscoe Stella Thelma Vernon Wanda Bob Jim Tom Joe Sue Peggy Betty Barb Deb Tim Dan Ron Ken Jeff Greg Steve""".split()
LAST = """Examplewood Testwell Synthetic Placeholder Garcia Beispiel Kim Lopez Long Field Moss Smith Johnson Nguyen Tran Patel Singh Khan Chen Wang Li Park Lee Okafor Mensah Diallo Kowalski Nowak Novak Ivanov Petrov Schmidt Mueller Weber Fischer
Rossi Bianchi Silva Santos Fernandez Rodriguez Martinez Hernandez Gonzalez O'Brien O'Neill McDonald MacLeod Van-Dyke DeLuca St.-James Brown Green White Black Gray King Bishop Young Wood Stone Rivers Banks Hill Brooks Walker Baker Cook
Carter Mason Fisher Hunter Porter Wright Day Winter Summers May March English French Holland Washington Jefferson Lincoln Haddad Nasser Aziz Yilmaz Demir Papadopoulos Andersson Hansen Larsen Virtanen Tanaka Suzuki Yamamoto Choi""".split()
SURE_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
MONTHS = "January February March April May June July August September October November December".split()
COUNT = ["a", "two", "three", "four", "six", "2", "3", "4", "5", "6", "8"]


def person():
    """(as it is said, as it is written back)"""
    f, l = pick(FIRST), pick(LAST).replace("-", " ") if chance(.3) else pick(LAST)
    n = f if chance(.5) else f"{f} {l}" if chance(.75) else f"{pick(['Mr.', 'Mrs.', 'Ms.', 'Mr', 'Mrs'])} {l}"
    return n


def day():
    k = R.random()
    if k < .3: return pick(["", "next ", "this "]) + pick(SURE_DAYS)
    if k < .48: return pick(["tomorrow", "tomorrow", "today", "next week"])
    if k < .72: return f"in {pick(COUNT[1:])} {pick(['weeks', 'weeks', 'days', 'months'])}" if chance(.8) else f"in a {pick(['week', 'month'])}"
    if k < .86: return f"{pick(MONTHS)} {R.randint(1, 28)}" + (pick(["st", "nd", "rd", "th"]) if chance(.1) else "")
    if k < .94: return f"{R.randint(1, 12)}/{R.randint(1, 28)}"
    return f"the {R.randint(4, 20)}th"


on = lambda d: d if re.match(r"(?:next|this|tomorrow|today|in )", d) else f"on {d}"


def clock():
    """(as it is said, as it is written back)"""
    h = R.randint(1, 12); t = f"{h}:{pick(['15', '30', '45'])}" if chance(.35) else str(h); half = pick(["", "", " am", " pm", " pm"])
    if chance(.05): return "at noon", "at noon"
    return pick(["at ", "at ", "at ", "around ", "about ", "for "]) + t + half + (" o'clock" if not half and ":" not in t and chance(.1) else ""), f"at {t}{half}"


REASONS = ["pressure check", "eye pain", "red eye", "blurry vision", "cataract evaluation", "visual field", "glasses check", "dry eye", "floaters", "injection", "Eylea injection", "post op check", "dilated exam", "contact lens fitting", "stye", "itchy eyes", "double vision",
           "OCT", "yearly exam", "diabetic eye exam", "follow-up", "laser", "headaches", "foreign body", "watery eyes", "glaucoma check", "suture removal", "flashes", "corneal ulcer check", "second opinion", "glare at night", "tearing", "swollen lid", "field test", "pressure recheck"]
ACHES = [("{pos} eye hurts", "eye pain"), ("{sub} sees flashes", "flashes"), ("{pos} eye is red", "red eye"), ("{sub} has a red eye", "red eye"), ("{sub} needs new glasses", "new glasses"), ("{sub} needs a visual field", "visual field"), ("{sub} needs a pressure check", "pressure check"),
         ("{pos} pressure has to be checked", "pressure"), ("{sub} is complaining of floaters", "floaters"), ("{sub} is due for an injection", "injection"), ("{pos} eyes itch", "itchy eyes"), ("{sub} has double vision", "double vision"), ("{sub} keeps getting headaches", "headaches")]
# the word that is written back must stand in what was said (reader.ts): "her eye hurts" -> "eye hurts"
ACHES = [(a, {"eye pain": "eye hurts", "red eye": "eye is red" if "is red" in a else "red eye", "itchy eyes": "eyes itch"}.get(b, b)) for a, b in ACHES]
SUBSTANCE = ["sulfa", "penicillin", "latex", "codeine", "aspirin", "iodine", "adhesive tape", "brimonidine", "timolol", "neomycin", "erythromycin", "amoxicillin", "cephalexin", "ibuprofen", "shellfish", "peanuts", "eggs", "morphine", "lidocaine", "dorzolamide", "latanoprost", "preservatives", "bee stings", "contrast dye",
             "tobramycin", "Keflex", "Bactrim", "Combigan", "nickel", "fluorescein", "Diamox", "tape", "vancomycin", "ciprofloxacin", "naproxen", "betadine", "pollen", "cats", "prednisolone", "gentamicin"]
REACTION = ["hives", "rash", "itching", "swelling", "nausea", "anaphylaxis", "throat swelling", "red eyes", "vomiting", "wheezing", "burning", "blisters", "trouble breathing", "dizziness"]
MEDICINE = ["latanoprost", "timolol", "dorzolamide", "brimonidine", "metformin", "lisinopril", "aspirin", "warfarin", "Eliquis", "atorvastatin", "Restasis", "Xiidra", "prednisolone", "artificial tears", "Cosopt", "Combigan", "Lumigan", "Rhopressa", "Plaquenil", "hydroxychloroquine", "amlodipine", "levothyroxine", "insulin",
            "Flomax", "tamsulosin", "gabapentin", "omeprazole", "losartan", "Alphagan", "Travatan", "Pataday", "doxycycline", "acetazolamide", "Ozempic", "methotrexate", "sertraline", "metoprolol", "furosemide", "prednisone", "ketorolac"]
EYEDROPS = {"latanoprost", "timolol", "dorzolamide", "brimonidine", "Restasis", "Xiidra", "prednisolone", "artificial tears", "Cosopt", "Combigan", "Lumigan", "Rhopressa", "Alphagan", "Travatan", "Pataday", "ketorolac"}
SIG = ["once a day", "twice a day", "at bedtime", "every morning", "three times a day", "four times a day", "every night", "daily", "in the evening", "as needed", "in the morning"]
EYE = [("in the right eye", "right eye"), ("in the left eye", "left eye"), ("in both eyes", "both eyes"), ("right eye", "right eye"), ("left eye", "left eye"), ("both eyes", "both eyes"), ("in both", "both")]
EYES = EYE[:-1]
PROBLEM = ["glaucoma", "cataract", "dry eye", "macular degeneration", "diabetic retinopathy", "asthma", "diabetes", "high blood pressure", "COPD", "uveitis", "keratoconus", "ocular hypertension", "amblyopia", "blepharitis", "rosacea", "kidney disease", "heart failure", "arthritis", "ptosis", "epiretinal membrane", "migraine",
           "sleep apnea", "lupus", "strabismus", "optic neuritis", "narrow angles", "macular edema", "retinal detachment", "pterygium", "corneal scar", "thyroid eye disease", "Parkinson's"]
SYSTEMIC = {"asthma", "diabetes", "high blood pressure", "COPD", "rosacea", "kidney disease", "heart failure", "arthritis", "migraine", "sleep apnea", "lupus", "Parkinson's", "thyroid eye disease"}
TEST = ["OCT", "visual field", "fundus photos", "macular OCT", "fluorescein angiogram", "topography"]
THING = ["insurance", "medications", "allergies", "problems", "images", "visits", "treatments", "measurements", "phone calls", "contact details", "follow-ups"]
THING_SAID = {"insurance": ["insurance", "insurance", "insurance details", "coverage"], "medications": ["medications", "meds", "medication list", "drops", "drugs"], "allergies": ["allergies", "allergy list"], "problems": ["problems", "problem list", "diagnoses", "conditions"],
              "images": ["images", "scans", "pictures", "photos"], "visits": ["visits", "old visits", "past visits", "visit history"], "treatments": ["treatments", "injections", "lasers"], "measurements": ["measurements", "numbers", "pressures"], "phone calls": ["phone calls", "calls"],
              "contact details": ["contact details", "address", "contact info"], "follow-ups": ["follow-ups", "recalls"]}
JOB = [("call {P} about {pos} glasses", "call {P} about {pos} glasses"), ("call {P} back", "call {P} back"), ("remind {P} of {pos} appointment", "remind {P} of {pos} appointment"), ("ask {P} for {pos} insurance card", "ask {P} for {pos} insurance card"), ("order more gloves", "order more gloves"),
       ("fax the letter to Dr. Shah", "fax the letter to Dr. Shah"), ("send the records to the retina clinic", "send the records to the retina clinic"), ("get {P} an interpreter", "get {P} an interpreter"), ("check the prior authorization for {P}", "check the prior authorization for {P}"), ("call the pharmacy", "call the pharmacy"),
       ("get the old records from {P}'s last doctor", "get the old records from {P}'s last doctor"), ("find out when {P} can come", "find out when {P} can come"), ("print the instructions for {P}", "print the instructions for {P}"), ("collect the copay from {P}", "collect the copay from {P}"), ("schedule {P} for surgery", "schedule {P} for surgery")]
TECHJOB = [("repeat the field for {P}", "repeat the field for {P}"), ("dilate {P}", "dilate {P}"), ("recheck {pos} pressure", "recheck {pos} pressure"), ("take fundus photos of {P}", "take fundus photos of {P}"), ("redo the OCT", "redo the OCT"), ("clean the slit lamp", "clean the slit lamp"), ("do a refraction on {P}", "do a refraction on {P}"),
           ("get {P} ready", "get {P} ready"), ("set up the laser", "set up the laser"), ("measure the vision again", "measure the vision again"), ("bring {P} to room 2", "bring {P} to room 2"), ("check the angle before dilating {P}", "check the angle before dilating {P}")]
BILLJOB = [("look at {pos} claim again", "look at {pos} claim again"), ("send {P} a statement", "send {P} a statement"), ("call the insurance about {P}", "call the insurance about {P}"), ("correct the code for {pos} visit", "correct the code for {pos} visit"), ("check why the claim was denied", "check why the claim was denied"), ("refund the copay", "refund the copay")]
STAFF = {"front desk": ["front desk", "front desk", "reception", "receptionist", "desk", "front office"], "technician": ["technician", "tech", "technician", "tech"], "biller": ["biller", "biller", "billing"]}

AHEAD = ["please ", "can you ", "could you ", "could you please ", "can you please ", "I need you to ", "I'd like you to ", "hey, ", "ok ", "okay, ", "would you ", "would you mind and ", "go ahead and ", "let's ", "quickly ", "just ", "now ", "alright, ", "um, ", "uh ", "so ", "I want you to ", "help me ", "do me a favor and "]
AFTER = [" please", " for me", " for me please", ", thanks", " now", " real quick", " when you get a chance", ", thank you", " if you can", " quickly", " then", " right now"]


def who(pronoun=.35):
    """sub / obj / pos as said, and as written back. Without a name the answer always says she / her; the page puts in what was said."""
    if chance(pronoun):
        a = pick([("she", "her", "her"), ("he", "him", "his"), ("she", "her", "her"), ("he", "him", "his"), ("the patient", "the patient", "the patient's"), ("this patient", "this patient", "this patient's")])
        return dict(sub=a[0], obj=a[1], pos=a[2], P=a[1]), dict(sub="she", obj="her", pos="her", P="her")
    n = person(); s = dict(sub=n, obj=n, pos=n + "'s", P=n); return s, dict(s)


OUT = []


def say(inp, out, w=None, ask=False, polite=.35, **fill):
    """One pair. inp and out hold {sub} {obj} {pos} {P} and what is in fill."""
    a, b = w or ({}, {}); x = inp.format(**a, **{k: v[0] if isinstance(v, tuple) else v for k, v in fill.items()}); y = out.format(**b, **{k: v[1] if isinstance(v, tuple) else v for k, v in fill.items()})
    y = re.sub(r"\bher's\b", "her", re.sub(r"^open her$", "open her chart", y)); x = re.sub(r"\bher's\b", "her", re.sub(r"\bhim's\b", "his", x))
    x = x.replace("the patient's's", "the patient's")
    if chance(polite) and re.match(r"(?:open|show|get|bring|pull|book|put|move|cancel|add|tell|ask|check|take|find|let|give|mark|write|note|make|have|set|register|enter|schedule|squeeze|fit|push|go|jump|switch|remind|look)\b", x): x = pick(AHEAD) + x
    if chance(polite * .5) and not x.endswith("?"): x += pick(AFTER)
    OUT.append((x, ("ask: " if ask else "") + y))


def noise(x):
    if chance(.35): x = x.lower()
    elif chance(.7): x = x[0].upper() + x[1:]
    if chance(.3): x = x.replace("'", "")
    if chance(.45) and x[-1] not in "?.!": x += "." if not re.match(r"(?i)(?:who|what|when|where|why|how|which|is|are|does|do|did|has|have|can|any)\b", x) else "?"
    elif chance(.3): x = x.rstrip("?.!")
    if chance(.08):      # a slip of the finger, never inside a name or a number
        w = x.split(); i = R.randrange(len(w))
        if len(w[i]) > 4 and w[i].isalpha() and w[i].islower(): k = R.randrange(1, len(w[i]) - 1); w[i] = pick([w[i][:k] + w[i][k + 1:], w[i][:k] + w[i][k + 1] + w[i][k] + w[i][k + 2:]]); x = " ".join(w)
    return x


# ---------- what is said, and what it means ----------
OPEN = """open {pos} chart|get {pos} chart in front of me|let me see {pos} chart|I need {pos} chart|I want to look at {pos} chart|bring {pos} chart up|can I have {pos} chart|put {pos} chart on the screen|{pos} chart, please|let me into {pos} chart|jump into {pos} chart|where is {pos} chart, open it|I have to check something in {pos} chart|time to look at {pos} chart|let's go through {pos} chart|get me into {pos} record|I need to be in {pos} chart|flip to {pos} chart|fetch {pos} chart|fetch me {pos} record|pop {pos} chart open|let's get into {pos} file|give me {pos} chart|get into {pos} file|I want into {pos} record""".split("|")
OPENP = """open {P}|bring {P} up|bring {P} up on the screen|bring {P} onto the screen for me|put {P} up on screen|get me {P}|get {P} up|let me have {P}|let me see {P}|I need to see {P}|I need to look at {P}|I'd like to look at {P} now|I want to go to {P}|show me {P}|pull {P} up|pull up {P} on the screen|switch over to {P}|move on to {P}|let's look at {P}|let's do {P} next|find {P} for me|search {P}|could we go to {P}|I'm looking for {P}|take me over to {P}|load {P}|look {P} up|get {P} on screen|I need to look at {pos} stuff|I need {pos} file|have you got {P} in there, open it|now {P}|go over to {P}|bring me to {P}|I'm ready for {P}|next up is {P}, bring that up|give me {P}|who's {P}, open it|{P} is my next one, open that|flip to {P}|jump to {P}|can we have {P}|time for {P}|I'm seeing {P} now, open that|pop {P} open|fetch {P}|I have to get to {P}""".split("|")
LASTV = """open {pos} last visit|let me see {pos} last visit|I'd love to see what happened at {pos} last visit|show me the note from {pos} last visit|what did I write at {pos} last visit, open it|pull up {pos} previous visit|bring up {pos} last note|I want to read {pos} last note|get me {pos} most recent visit|open the note from last time {sub} was here|I need to read the last visit of {P}|take me to {pos} last visit|let me read what I wrote when {sub} was last here|show what we wrote about {P} the last time|open what I wrote last time {sub} was in""".split("|")
VISIT = """open {pos} visit|get me into {pos} visit|take me to {pos} visit for today|I want to work on {pos} visit|continue with {pos} visit|let's do {pos} visit|bring up {pos} visit from today|go into {pos} note""".split("|")
PAGE = {"open today": """who do we have in the waiting room, open that list|take me to the list of who's here|show me my list for today|bring up my worklist|back to my patients of today|let me see today's list|open the list of today|go to the work list|take me home|back to the start page|get me to the main page|I want my list for the day|open up the today page|bring me back to my list|I need the worklist|put my list of patients for today up""",
        "open the schedule": """open the calendar|bring me over to the calendar|let me see the appointment book|I want to look at the schedule|get the schedule up|show the schedule|take me to the appointments|I need the calendar|pull the calendar up|bring up the booking page|go to the appointment calendar|let's have a look at the schedule""",
        "open tasks": """I want to look at my to dos|what's on my to do list, open it|take me to my tasks|bring up the task list|I need my tasks|let me work on my tasks|show me the task page|get my to do list up|open the to do list|go over to the tasks|let's do the tasks|I want to do my tasks now|bring me to the things I have to do|pull up my to dos|go through my open jobs|let me see my jobs|what's on my list of jobs, open it|show me my open tasks""",
        "open patients": """get me out of here and back to the list of patients|open the patient list|take me to all the patients|I want the patient search|go to the page where I find patients|show me the patients page|back to the patients|bring up the list of all patients|let me search the patients|I need the patient list""",
        "open claims": """where are all the insurance claims|bring up the claims|I need to work on claims|take me to billing|show me the claims page|let me look at the claims|get me to the claims|open up billing|I want to see the insurance claims|go to the billing claims|let's do the claims now""",
        "open balances": """can we have a look at who owes us money|who still has to pay us, open that|take me to the balances|show me the page with the balances|I want to see the unpaid balances|bring up what patients owe|open the list of who owes money|let me see the outstanding balances|get me to patient balances|I need to see who hasn't paid""",
        "open reports": """show me the statistics|bring up the reports|I want to see the numbers of the clinic|take me to the reports page|let me see the clinic's reports|get the reports up|I need the statistics|how are we doing, open the reports|open the report page"""}
SCHED = """open the schedule for {D}|I need the schedule for {D}|show me the calendar for {D}|bring me over to the calendar for {D}|let me see the appointments for {D}|what does the calendar look like {on}, open it|take me to the schedule of {D}|pull up the appointments for {D}|get the schedule for {D} up|can I see the calendar for {D}|I want to see the bookings for {D}|bring up {D} on the schedule""".split("|")
BOOK = """book {P} {on} {T} for {W}|book {P} {on} {T}|get {P} in {on} {T} for {W}|could you get {P} in {on} {T}, {ache}|{sub} needs to come back {on} for {W}|{sub} has to come back {on} {T}|{sub} should come back {on} for a {W}|squeeze {P} in {on} {T}|fit {P} in {on} {T} for {W}|find a slot for {P} {on} {T} for {W}|find {P} a slot {on}|put {P} on the schedule {on} {T}|put {P} down for {on} {T} for {W}|make an appointment for {P} {on} {T}|set {P} up {on} {T} for {W}|I want to see {P} again {on}|I'd like to see {P} back {on} for {W}|schedule {P} {on} {T} because {ache}|{sub} wants an appointment {on} {T}|{sub} would like to come in {on} {T} for {W}|get {P} an appointment {on}, {ache}|give {P} an appointment {on} {T}|have {P} come in {on} {T} for {W}|have {P} come back {on}|bring {P} back {on} for {W}|let's see {P} {on} {T}|let's get {P} back in {on}|{sub} needs an appointment {on} for {W}|see if you can get {P} in {on} {T}|we need to see {P} {on} {T}, {ache}|reserve {on} {T} for {P}|{P} {on} {T} for {W}, please book it|slot {P} in {on} {T}|pencil {P} in {on} {T}|{sub} is supposed to come back {on} {T} because {ache}|make {P} an appointment for {W} {on} {T}|I need {P} back here {on} {T}|please give {P} the {T} spot {on}""".split("|")
MOVE = """move {P} to {D} {T}|move {pos} appointment to {D}|push {pos} appointment back to {D}|push {P} to {D} {T}|{sub} can't make it, {sub2} would rather come {on} {T}|{sub} can't come, put {obj2} on {D} instead|{sub} wants to come {on} instead|{sub} can only make it {on}|{sub} can only come {on} {T}|reschedule {P} for {D} {T}|reschedule {pos} appointment to {D}|change {pos} appointment to {D} {T}|shift {P} to {D}|switch {pos} appointment to {D} {T}|{sub} needs to change {pos2} appointment to {D}|can we make {pos} appointment {D} instead|{sub} asked to be moved to {D} {T}|{sub} would prefer {D} {T}, change it|bring {pos} appointment forward to {D}|{pos} appointment should be {on} {T} instead|let {P} come {on} instead|postpone {P} to {D}|postpone {pos} visit until {D}|{sub} has to work, move {obj2} to {D} {T}|swap {P} to {D} {T}|swap {pos} appointment to {D}|{D} {T} works better for {obj2}, move it|{sub} has a conflict, {D} {T} works better|{D} would be better for {P}, move {obj2}|{sub} has something else going on, make it {D} {T}|{sub} can't do that day, do {D} {T}|make {pos} appointment {D} {T}|{sub} would do better {on} {T}, change that|have {P} come {on} {T} instead|put {pos} appointment on {D} instead|{pos} appointment has to go to {D}|{pos} appointment needs to move to {D} {T}""".split("|")
CANCEL = """cancel {P}|cancel {pos} appointment|take {P} off the schedule|{sub} won't be coming, take {obj2} off the schedule|{sub} isn't coming, cancel it|{sub} doesn't want {pos2} appointment any more|{sub} just called to say {sub2} isn't coming|{sub} called, {sub2} can't make it, cancel {pos2} appointment|remove {P} from the schedule|drop {pos} appointment|{sub} is not coming any more, cancel the appointment|get rid of {pos} appointment|scratch {pos} appointment|delete {pos} appointment|{sub} wants to cancel|{sub} has to cancel {pos2} appointment|we have to cancel {P}|{sub} cancelled|{sub} canceled {pos2} appointment|call off {pos} appointment|{pos} appointment is off, take it out|{sub} is out, take that booking away|take {pos} booking out|{sub} dropped out, cancel the appointment|{sub} backed out|{sub} won't make it, take {pos2} booking off|clear {pos} appointment|remove {pos} booking|{sub} isn't going to come after all, cancel that""".split("|")
CANCELD = """cancel {P} {on}|cancel {pos} appointment {on}|{sub} just called to say {sub2} isn't coming {on}|{sub} won't make it {on}, cancel that|take {P} off the schedule {on}|{sub} can't come {on}, take {obj2} off|{sub} isn't coming {on}|{sub} wants to cancel {pos2} appointment {on}|remove {P} from the list {on}|{sub} is out {on}, cancel that|{sub} is out for {D}, take that booking away|clear {pos} appointment {on}|{sub} dropped out {on}|remove {pos} booking {on}|{sub} backed out {on}, take it off""".split("|")
CHECKIN = """check in {P}|check {P} in|{sub} just walked in for {pos2} appointment|{sub} has arrived|{sub} is here|{sub} is here for {pos2} appointment|{sub} just got here|{sub} showed up|{sub} is at the desk|{sub} is at the front|{sub} just came through the door|{sub} just came in|mark {P} as arrived|mark {P} as here|mark {P} arrived|{sub} is in the waiting room now, check {obj2} in|{sub} made it, check {obj2} in|sign {P} in|{sub} is standing in front of me|{sub} arrived|{sub} just arrived for {pos2} visit|put {P} down as here|get {P} checked in|{sub} is sitting in the waiting room""".split("|")
REGISTER = """we have somebody new, {N}, born {B}|put a brand new patient in the system: {N}, {B}|register {N}, {B}|add a new patient {N} born {B}|there's a new patient, {N}, {B}|new patient at the desk, {N}, date of birth {B}|create a chart for {N}, {B}|make a new chart for {N}, born {B}|{N} is new here, born {B}|I have a new patient named {N}, {B}|we got a new one, {N}, {B}|enter {N} as a new patient, birthday {B}|set up a chart for a new patient, {N}, {B}|sign up {N} as a new patient, {B}|{N} has never been here before, {B}, make a chart""".split("|")
ALLERGY = """add an allergy to {A} for {P}|please note that {sub} can't have {A}|{sub} can't take {A}|note that {sub} is allergic to {A}|{sub} reacted badly to {A}, put that in {pos2} allergies|make sure {pos} chart says {sub2} is allergic to {A}|put {A} on {pos} allergy list|{sub} is allergic to {A}|{sub} told me {sub2} is allergic to {A}|{sub} says {sub2} has an allergy to {A}|{sub} can't tolerate {A}, add it to the allergies|write down that {sub} is allergic to {A}|{pos} allergies should include {A}|add {A} to {pos} allergies|{sub} had a bad reaction to {A}, put it on the list|{A} is something {sub} is allergic to|enter an allergy to {A} for {P}|{sub} must never get {A}, {sub2} is allergic|there's an allergy to {A} we need to put in for {P}|{sub} has a {A} allergy|{sub} mentioned a {A} allergy, please add it|record that {sub} has a {A} allergy|mark {P} as allergic to {A}|{sub} reacts to {A}, get that in the chart|{A} and {sub} don't mix, {sub2} is allergic|keep {P} away from {A}, {sub2} is allergic|get an allergy to {A} into {pos} chart|{A} allergy for {P}, please enter it""".split("|")
ALLERGYX = """{sub} gets {X} from {A}|{sub} gets {X} when {sub2} takes {A}|please note that {sub} can't have {A}, it gives {obj2} {X}|{A} gives {P} {X}, add that|{sub} is allergic to {A}, it causes {X}|{sub} is allergic to {A} and gets {X}|write down that {sub} gets {X} from {A}|add {A} to {pos} allergies, {sub2} got {X}|{sub} broke out in {X} after {A}, put that on the allergy list|{sub} had {X} from {A}, add it as an allergy|put {A} with {X} on {pos} allergy list|{A} caused {X} last time, note that for {P}|{sub} has an allergy to {A}, reaction is {X}|{sub} breaks out in {X} if {sub2} takes {A}|{sub} breaks out in {X} when you give {obj2} {A}|{sub} gets {X} whenever {sub2} has {A}|{A} makes {obj} get {X}, add it|don't give {P} {A}, {sub2} gets {X}|{sub} came out in {X} with {A}, note it""".split("|")
TAKES = """{sub} told me {sub2} is on {M}|{sub} takes {M}|{sub} is taking {M} {S}|{sub} has been using {M} {S}, add it to {pos2} list|{sub} has been taking {M} {S}|add {M} {S} to {pos} medications|put {M} on {pos} medication list|{sub} is on {M} {S}|{sub} also takes {M}|{sub} mentioned {sub2} takes {M} {S}|write down that {sub} uses {M} {S}|{pos} med list should have {M} {S}|{M} should be on {pos} medication list|{sub} started taking {M} {S} from another doctor|note that {sub} takes {M} {S}|enter {M} {S} for {P} as a current medication|{sub} says {sub2} takes {M} {S}|another doctor put {P} on {M} {S}|include {M} in {pos} meds""".split("|")
TAKESE = """{sub} has been using {M} {S} {E}, add it to {pos2} list|{sub} uses {M} {E} {S}|{sub} puts {M} {E} {S}|add {M} {E} {S} to {pos} medications|{sub} is on {M} {S} {E}|{sub} told me {sub2} uses {M} {E} {S}|put {M} {S} {E} on {pos} medication list|{sub} is using {M} {E}|note that {sub} takes {M} {S} {E}""".split("|")
HAS = """write down that {sub} has {B}|{B} should be on {pos} problem list|add {B} to {pos} problems|put {B} on {pos} problem list|{sub} was diagnosed with {B}, add it to the problems|note that {sub} has {B}|{sub} has {B}, put it on the problem list|{sub} told me {sub2} has {B}, add it|enter {B} as a problem for {P}|add {B} as a diagnosis for {P}|make {B} one of {pos} problems|{pos} problem list is missing {B}|record {B} for {P}|{sub} also has {B}, add that to the list""".split("|")
TELL = """tell the {W} to {K}|have the {W} {K}|let the {W} know to {K}|can somebody at the {W} {K}|ask the {W} to {K}|get the {W} to {K}|the {W} should {K}|the {W} needs to {K}|the {W} has to {K}|I need the {W} to {K}|send a message to the {W} to {K}|leave a note for the {W} to {K}|make a task for the {W} to {K}|could the {W} {K}|the {W} please {K}|remind the {W} to {K}|I want the {W} to {K}|make sure the {W} knows to {K}|give the {W} a task: {K}|let the {W} {K}|the {W} ought to {K}|I'd like the {W} to {K}|somebody from the {W} should {K}|{K}, that's for the {W}|pass on to the {W} to {K}""".split("|")
CALLED = """{sub} called, {C}|{sub} was on the phone, {C}|{sub} just called and said {C}|I have {P} on the phone, {C}|{sub} is on the line, {C}|{sub} phoned, {C}|{sub} rang, {C}|{sub} just called. {C}|got a call from {P}, {C}|{sub} called in to say {C}|{sub} called because {C}|on the phone with {P}, {C}|{sub} is calling, {C}""".split("|")
PHONE = """what number can I reach {P} at|what's {pos} phone number|how do I reach {P}|how can I call {P}|do we have a number for {P}|I need {pos} phone number|give me {pos} number|what is the best number for {P}|where can I reach {P}|can I get {pos} phone number|I have to call {P}, what's the number|do you have {pos} telephone number|which number do we have for {P}|{pos} cell phone number""".split("|")
GOTO = """take me to where {pos} {Z} is|scroll to the part with {pos} {Z}|scroll to {pos} {Z}|go to the {Z}|jump to {pos} {Z}|I want to get to {pos} {Z}|bring me to {pos} {Z}|get me to the {Z} section|move down to the {Z}|scroll down to the {Z}|where do I see {pos} {Z}|where do I find {pos} {Z}|take me to the {Z} part|open the {Z} part of {pos} chart|skip to {pos} {Z}|go down to {pos} {Z}|which part has {pos} {Z}, go there""".split("|")
PLACES = {"go to opening hours": """I want to change the hours we're open|where do I set our hours|take me to where the clinic hours are|I need to change our opening hours|our hours are wrong, where do I fix that|show me where the opening hours are set|get me to the office hours""",
          "go to closed days": """we're closed on Monday, where do I put that|where do I enter holidays|I need to enter a holiday|take me to the closed days|where do I say that the doctor is on vacation|Dr. Kim is away next week, where do I enter that""",
          "change my password": """I need a new password|I want to change my password|where can I change my password|let me set a new password|my password needs changing""",
          "add a staff member": """we hired a new technician, where do I add them|I want to add someone to the staff|we have a new colleague, set them up|I need to give a new employee access|where do I add a new user"""}

# questions about one patient. The answer always stands in the wording the record's own rules know
ASK = {
    "what was {pos} last pressure?": """what was {pos} pressure last time|what was the pressure when {sub} was here last|tell me {pos} last pressure|how high was {pos} pressure at the last visit|what did {pos} pressure measure last time|do you know {pos} last pressure|what were {pos} last pressures|what did we get for the pressure last time {sub} came|{pos} most recent pressure|give me {pos} latest pressure|what was the IOP last visit for {P}|what was {pos} last eye pressure|where was {pos} pressure last time""",
    "what was {pos} last pressure {E}?": """what was the pressure {E} when {sub} was here last|what was {pos} pressure {E} last time|last pressure {E} for {P}|how high was the pressure {E} at {pos} last visit|what did we measure for the pressure {E} last time for {P}|tell me the last pressure {E} of {P}""",
    "show {pos} pressure history": """how has {pos} eye pressure been doing|how have {pos} pressures been|what have {pos} pressures been like|let me see how {pos} pressure went over the years|how did {pos} pressure develop|show me all of {pos} pressures|has {pos} pressure been stable|have {pos} pressures been going up|graph {pos} pressures|I want to see {pos} pressures over time|is {pos} pressure getting worse|what's the trend in {pos} pressure""",
    "what was {pos} highest pressure?": """how high did {pos} pressure ever get|what's the highest {pos} pressure has been|what was the worst pressure {sub} ever had|{pos} peak pressure|what is the maximum pressure {sub} had|how bad did {pos} pressure get""",
    "what was {pos} last vision?": """how well did {sub} see last time|what was {pos} vision last time|what was the vision when {sub} was here last|how good was {pos} vision at the last visit|{pos} most recent acuity|what did {sub} read on the chart last time|tell me {pos} last visual acuity|what vision did {sub} have last visit""",
    "show {pos} vision history": """how has {pos} vision been over the years|is {pos} vision getting worse|show me how {pos} vision changed|has {pos} sight gone down over time|how did {pos} vision develop|let me see all of {pos} visions over time|is {sub} seeing worse than before|{pos} vision over time""",
    "what is {pos} target pressure?": """what pressure are we aiming for with {P}|what's {pos} goal pressure|where do we want {pos} pressure to be|what's the target for {pos} pressure|which target pressure did I set for {P}|how low should {pos} pressure be according to the chart""",
    "why was {M} stopped?": """do we know why {sub} came off {M}|why did {sub} stop {M}|what made {obj} stop the {M}|why isn't {sub} on {M} any more|what happened with the {M}|how come {sub} is not taking {M} any more|why did we stop {M}|what was the reason for stopping {M}|why did we take {P} off {M}|what was wrong with the {M}|what was the problem with {M}""",
    "when did {sub} start {M}?": """since when has {sub} been on {M}|how long has {sub} been taking {M}|when did we put {P} on {M}|when was {M} started for {P}|how long has {sub} been using {M}|when did {sub} begin with {M}""",
    "is {sub} on {M}?": """does {sub} still use {M}|is {sub} still taking {M}|is {sub} using {M}|does {sub} take {M}|is {M} on {pos} list|did we put {P} on {M}|has {sub} been on {M}|did {sub} ever take {M}|has {sub} tried {M}|have we tried {M} with {P}""",
    "what medications is {sub} on?": """which drops is {sub} using these days|what is {sub} taking|what does {sub} take|what drops is {sub} on at the moment|what medicines does {sub} use|tell me what {sub} takes|what's {sub} on right now|which medicines is {sub} taking|what do we have {P} on|what is {sub} putting in {pos2} eyes|go over {pos} medications with me|list {pos} current meds""",
    "what drops has {sub} failed?": """which drops didn't work for {P}|what have we tried already that didn't work for {P}|which drops did {sub} not tolerate|what drops did we have to stop for {P}|what did {sub} not get along with|which medicines were stopped for {P}""",
    "what is {sub} allergic to?": """anything {sub} is allergic to|does {sub} have any allergies|what can't {sub} have because of allergies|are there any allergies for {P}|is {sub} allergic to anything|what allergies does {sub} have|which medicines is {sub} allergic to|remind me what {sub} is allergic to|any allergies I should know about with {P}|tell me {pos} allergies""",
    "when is {pos} next appointment?": """when's {sub} supposed to come back|when does {sub} come back|when will I see {P} again|when is {sub} coming in next|do we have {P} booked again|is {sub} booked for another visit|when is {pos} next visit|has {sub} got a follow-up|does {sub} have another appointment|when do we expect {P} back|when are we seeing {P} again|is there a follow-up for {P}""",
    "what was {pos} last plan?": """remind me what we decided last time for {P}|what did we decide last time with {P}|what was the plan for {P}|what did I plan for {P} last time|what did I want to do with {P}|what did we say we'd do at {pos} last visit|what was the plan from {pos} last visit|what were we going to do for {P}|what did I write in {pos} plan last time|what was I going to do with {P}|what did my last note say to do for {P}|what was next for {P} according to my last note""",
    "show {pos} last OCT": """what did {pos} last OCT look like|let me see {pos} last OCT|what does {pos} retina scan show|bring up {pos} most recent OCT|I want to see {pos} OCT|{pos} newest OCT|show me the last scan of {pos} retina|what did the OCT show for {P}|can I see the OCT from last time for {P}""",
    "show {pos} last visual field": """what did {pos} last field look like|let me see {pos} last visual field|how was {pos} last field test|bring up {pos} most recent field|I want to look at {pos} visual field|what did the field show for {P}|show me the last field of {P}""",
    "show {pos} last fundus photos": """let me see the pictures of {pos} retina|show me {pos} last photos|do we have photos of the back of {pos} eye|bring up {pos} fundus photos|I want to see {pos} retina pictures""",
    "when was {pos} last injection?": """how long ago was {pos} last shot|when did {sub} last get an injection|when did we last inject {P}|how long has it been since {pos} last injection|when was the last time {sub} got a shot|what was {pos} last injection|when did {sub} have {pos2} last Eylea""",
    "has {sub} had a laser?": """has {sub} ever had a laser done|did we ever laser {P}|did {sub} get laser at some point|was there ever a laser for {P}|has anyone done a laser on {P}|did {sub} have any laser treatment|which laser treatments did {sub} have|what laser has {sub} been through|which lasers were done on {P}""",
    "what surgeries has {sub} had?": """what operations did {sub} have|has {sub} been operated on|did {sub} have surgery before|what eye surgery has {sub} had|which operations has {sub} had|has {sub} had any eye operations|what has {sub} had done""",
    "what is on {pos} problem list?": """what does {sub} have|what's wrong with {P}|which diseases does {sub} have|what conditions does {sub} have|what are {pos} diagnoses|what eye problems does {sub} have|tell me {pos} diagnoses|what is {sub} being treated for""",
    "does {sub} have {B}?": """do we know if {sub} has {B}|has {sub} got {B}|is there {B} in {pos} chart|was {sub} ever diagnosed with {B}|is {B} on {pos} problem list|any {B} in {pos} history|has {sub} ever had {B}|did {sub} have {B}""",
    "catch me up on {P}": """give me the short version of {pos} history|give me the quick rundown on {P}|tell me {pos} story|summarize {P} for me|what do I need to know about {P}|give me a summary of {P}|who is this again, fill me in|bring me up to speed on {P}|what's the story with {P}|run me through {pos} history|I forgot who {sub} is, remind me|go over {pos} history with me|quick overview of {P}""",
    "what is still open for {P}?": """what's the next thing I still need to do for {P}|what do I still have to do for {P}|is there anything left to do for {P}|what's outstanding for {P}|what's still pending with {P}|did we forget anything for {P}|any loose ends with {P}|what are we still waiting on for {P}|is anything still open with {P}|what is still missing for {P}""",
    "what changed since {pos} last visit?": """what's new with {P}|anything new since {sub} was here|has anything changed since last time for {P}|what happened since {pos} last visit|what's different from last time with {P}|any changes since we last saw {P}|did anything change for {P} since the last visit""",
    "compare {pos} exam with last time": """compare {pos} exam to the one before|how does {pos} exam compare to the last one|put today's exam next to the last one for {P}|is {pos} exam different from last time|what's different in {pos} exam|show me {pos} exam side by side with last time""",
    "did {sub} call?": """did anyone phone about {P} this week|has {sub} called us|were there any calls from {P}|did we get a call from {P}|did {sub} phone in|any calls about {P}|what did {sub} call about|has {sub} been in touch by phone|did {sub} ring us|did {sub} ring|did {sub} or somebody for {obj} ring|has {P} phoned""",
    "how old is {sub}?": """how old is {sub} again|what's {pos} age|tell me {pos} age|when was {sub} born|what is {pos} birthday|how old would {sub} be now|what year was {sub} born|remind me how old {sub} is""",
    "who is {pos} primary care doctor?": """who's {pos} family doctor|who is {pos} regular doctor|which PCP does {sub} have|who does {sub} see for {pos2} general health|what's the name of {pos} family doctor|who's {pos} GP|do we know {pos} primary care doctor|who looks after {pos} general health|which doctor takes care of {P} otherwise""",
    "does {sub} need an interpreter?": """what language does {sub} speak|do we need a translator for {P}|does {sub} speak English|will {sub} need somebody to translate|do I need an interpreter for {P}|is {sub} an English speaker""",
    "what insurance does {sub} have?": """who is {sub} insured with|what's {pos} insurance|is {sub} insured|which insurance does {sub} have|who covers {P}|what plan is {sub} on|does {sub} have insurance""",
    "who saw {P} last?": """who did {sub} see last time|which doctor saw {P} last|who examined {P} last time|which of us saw {P} last|who was {pos} doctor last visit|who saw {obj} the last time""",
    "what did we order for {P}?": """what tests did we order for {P}|did we order anything for {P}|what did I order for {P} last time|which tests are ordered for {P}|did the results come back for {P}|are {pos} results back|what orders does {sub} have""",
    "can I dilate {obj}?": """is it ok to dilate {P}|is it safe to dilate {P}|any reason I shouldn't dilate {P}|can we put drops in to dilate {P}|does {sub} have narrow angles|would dilating {P} be a problem""",
    "when was {pos} last dilated exam?": """when did we last dilate {P}|when was {sub} dilated the last time|how long since {sub} was dilated|when did {sub} last have a dilated exam|was {sub} dilated last time""",
    "what is {pos} glasses prescription?": """what glasses does {sub} have|what are {pos} glasses numbers|what was {pos} last refraction|what's the prescription of {pos} glasses|do we have a glasses prescription for {P}|which glasses did we prescribe for {P}""",
    "can {sub} take {M}?": """is {M} ok for {P}|is it safe to give {P} {M}|would {M} be a problem for {P}|anything against {M} for {P}|any reason not to use {M} for {P}|could I give {P} {M}|is there anything in the chart against {M} for {P}""",
    "why did {sub} come in today?": """what brings {P} in today|why is {sub} here|what is {sub} here for|what's {pos} complaint today|what does {sub} want today|what's the reason for {pos} visit""",
}
ASKC = {
    "who is next?": """who comes next|who do I see next|which patient is next|who's up next|is there anybody after this one|who's after this|next one is who|who should I see now|who am I seeing after this|is there anybody after her|who comes after him|who am I seeing when I'm done here|who's up once I finish here""",
    "who is waiting?": """who's sitting in the waiting room|is anybody waiting|who is here already|who's been waiting|are there people waiting for me|which patients are waiting|how many are waiting|is someone waiting for me""",
    "how many patients are left today?": """who still has to be seen today|how many more do I have today|how many patients are still coming today|who's left today|how many to go|am I almost done for today|how many are still on my list|how many more patients today|who else do I have to see today""",
    "do I have unsigned notes?": """which notes do I still have to sign|did I sign everything|are there notes I haven't signed|any notes left to sign|what do I still need to sign|have I forgotten to sign anything|which visits are not signed yet""",
    "which scans have I not read?": """what scans do I still have to read|are there scans waiting for me|any images I haven't looked at|which images need reading|do I have scans to read|are there any unread images|what still needs to be read""",
    "who called today?": """did any patients call today|who phoned today|which patients called|did we get any calls today|who do I need to call back|any calls I need to answer|are there calls waiting for me""",
    "who missed their appointment today?": """who didn't show up today|did anybody not come today|any no shows today|which patients didn't come today|who stood us up today|who skipped their appointment today""",
    "is anything urgent?": """is there anybody I should see first|anything urgent today|is there an emergency|which patient is the most urgent|does anybody need me right away|any emergencies""",
    "what are my tasks?": """what do I still have to do today|what's on my plate|do I have any tasks|what tasks are waiting for me|which tasks are open for me|do I have anything to do""",
    "is there an opening {D}?": """do we have a free slot {on}|do I have any space {on}|is anything free {on}|could we fit someone in {on}|is there room on the schedule {on}|when am I free {on}|any openings {on}""",
    "who do I have {D}?": """what does my day look like {on}|who's coming {on}|which patients do I have {on}|how busy am I {on}|what's on my schedule {on}|how many patients do I have {on}|who am I seeing {on}""",
    "which patients missed their injection?": """who hasn't come back for their injection|who's overdue for a shot|which patients skipped their injection|who is late for an injection|anybody who should have had an injection and didn't""",
    "who is above their target pressure?": """which of my patients are over their target pressure|whose pressure is too high for their target|which patients are above target|who has a pressure over their goal|which of my patients aren't at their target pressure""",
    "which patients need a return visit?": """who still needs a follow-up booked|who hasn't been booked to come back|which patients have no follow-up|who fell through the cracks|which patients still have to be scheduled to come back""",
    "which patients have {B}?": """who has {B}|show me everybody with {B}|list all patients with {B}|how many patients have {B}|which of my patients have {B}|who among my patients has {B}|give me all the {B} patients""",
    "which patients are on {M}?": """who takes {M}|show me everybody on {M}|list all patients on {M}|how many patients are on {M}|which of my patients use {M}|who do we have on {M}|give me everyone who uses {M}""",
}
TALK = {"thank you": """thanks a bunch|you're a big help|that helped a lot, thanks|I appreciate it|perfect, that's what I needed|great work, thank you|lovely, thanks|much appreciated|thanks, that's everything""", "hello": """hi there, how's it going|hey buddy|hello computer|good morning to you|hey, are you there|hello, anybody home|hi, you awake""",
        "what can you do?": """what are you good for|how can you help me|what kind of things can I ask you|what do you know how to do|I don't know what to say to you|give me some examples of what you can do|what are my options here|how does this thing work|what should I say to you""",
        "go back": """take me back to where I was|back to the page before|no, go to the one before|return to the previous screen|I want to go back|let's go back to the last page|one page back|one screen back please|back one screen|back up one""", "undo": """oops, take that back|that was wrong, undo it|I didn't mean that, undo|no no, undo that|reverse that please|that's not what I wanted, take it back|that wasn't right, reverse it|wrong one, put it back how it was"""}

# never something to do: a doubt, a refusal, somebody else, advice, an opinion, what this computer cannot do, what is said to the patient or dictated
NONE = """look up for me|look down and to the left|look at my ear|chin on the rest please|rest your forehead here|open both eyes wide|now blink|cover your left eye|read the smallest line you can|this may sting a little|hold still for me|you are doing great|keep looking at the green light|how long does {B} take to heal|how long do {M} drops work|which drug works for {B}|which germs does {M} cover|what is the normal pressure|what does OCT stand for|what's for dinner|when is my lunch break|where did I put my keys|who is the president|{pos} visit went well|{pos} appointment went fine|{sub} was late today|{sub} is nice|{sub} looks better|I like {P}|{sub} is my favorite patient|don't open {P}, I was talking to my colleague|do not open {pos} chart|{sub} is not allergic to {A} any more|{sub} is not allergic to {A}|{sub} isn't allergic to {A}, that was a mistake|{sub} tolerates {A} fine|{sub} had no problem with {A}|{pos} mother is allergic to {A}|{pos} sister is allergic to {A}|{pos} brother has {B}|{pos} father had {B}|{pos} mother takes {M}|{pos} husband uses {M}|I'm not sure whether {sub} is allergic to {A}|{sub} might be allergic to {A}|{sub} may have {B}|maybe {sub} has {B}|{sub} thinks {sub2} may be allergic to {A} but is not sure|if {sub} is allergic to {A} we need something else|do you think {sub} needs surgery|does {sub} need surgery|should I give {P} {M}|should I increase the {M}|should we stop the {M}|should I stop {M}|would you switch {P} to {M}|what would you do with {P}|what's the best drop for {B}|what is the best treatment for {B}|how do I treat {B}|how many milligrams of {M} can I give|what's the dose of {M}|how much {M} should {sub} take|is this {B}|do you think this is {B}|is it dangerous|will {sub} go blind|what are the side effects of {M}|does {M} cause {X}|can {B} be cured|what causes {B}|prescribe {P} something for the itching|prescribe {M} for {P}|refill {pos} {M}|start {P} on {M}|stop {pos} {M}|send {P} an email|send an email to {pos} wife|text {P} that I'm late|delete {pos} chart|erase {pos} record|sign the note for me|sign {pos} note|finish {pos} visit for me|pay the electricity bill|order lunch|call me a taxi|what's the weather like|will it rain {on}|tell me a joke|sing me a song|what time is it|what's the date|who won the game last night|what's 20 percent of 60|play some music|turn up the volume|turn off the lights|translate this into Spanish|how do you say glaucoma in Spanish|write a letter to {pos} insurance|maybe book {P} some time|we should have cancelled {P} yesterday|I was going to book {P} but {sub2} left|we already booked {P} {on}|{sub} was booked {on}|{sub} did not come {on}|{sub} came {on}|{sub} never showed up|I already cancelled {P}|don't cancel {P}|don't move {P}, {sub2} is fine|do not book {P} {on}|no need to book {P}|we don't need to call {P}|I don't want {P} on the schedule {on}|I told the {W} already|the {W} already called {P}|the {W} said {sub} is nice|{sub} stopped {M}|{sub} does not take {M} any more|{sub} never took {M}|{sub} refuses {M}|{sub} used to take {M}|{sub} ran out of {M}|{sub} wants {M}|remove {A} from {pos} allergies|take {M} off {pos} list|change {M} to twice a day|{sub} is doing much better|{sub} is a lovely person|{sub} is very nervous|{sub} drove here {obj2} self|{sub} has been waiting for an hour|{sub} is upset with us|I like {P}|where is {P}|is {P} here|did you book {P}|when did you book {P}|I'm tired|this is taking forever|I hate this computer|you are stupid|never mind that|what do you think|are you sure|why did you do that|let me think|hold on a second|give me a minute|I'll be right back|how was your weekend|look up please|look at my ear|chin up, forehead forward|open your eyes wide|open both eyes|open your left eye|close your eyes|cover your right eye|blink for me|tell me which is better, one or two|can you read the smallest line|does it hurt when I press here|any pain today|how are the drops working for you|are you using your drops|do you smoke|do you have any questions|you have {B}|I recommend surgery|we will see you {on}|see you {on}|take the drops twice a day|come back {on} if it gets worse|if {sub} gets worse {sub2} should come back {on}|if {sub} calls, book {obj2} {on}|in case {sub} cancels, call {P}|unless {sub} calls, cancel {obj2}|open the window|open the door|close the door|book a flight for {D}|book a table for two {on}|cancel my subscription|cancel the surgery|move the chair|move the slit lamp|check in with me later|add more light|take a break|show me the way to the bathroom|get me a coffee|find my keys|what does {B} mean|explain {B}|read this to me|spell {P}|say that again|hello doctor|good to see you""".split("|")
DONT = ["don't ", "do not ", "please don't ", "no, don't ", "wait, don't ", "you should not ", "never ", "I don't want you to ", "there's no need to "]
MAYBE = ["should I ", "should we ", "maybe we should ", "I wonder if I should ", "I was thinking about whether to ", "did you ", "did we ", "did anybody ", "I already told somebody to ", "yesterday I had to ", "last week we had to ", "do you think we should ", "it would be wrong to ", "I forgot to ", "why did you ", "how do I "]
HOWTO = {"how do I book an appointment?": "book", "how do I cancel an appointment?": "cancel", "how do I check in a patient?": "check in", "how do I add an allergy?": "add an allergy", "how do I sign a note?": "sign a note", "how do I find a patient?": "find a patient", "how do I register a patient?": "register a new patient", "how do I add a scan?": "add a scan"}
HOWSAY = {"book": ["how does booking work", "where do I make appointments", "explain how to schedule somebody", "how would I book a visit"], "cancel": ["how does one cancel a booking", "where can I cancel appointments"], "check in": ["how do people get checked in", "what do I press when a patient arrives"], "add an allergy": ["where do allergies go", "how would I enter an allergy"],
          "sign a note": ["how do I finish a note", "where do I sign", "what do I press to sign the visit"], "find a patient": ["where do I search for somebody", "how can I look for a patient"], "register a new patient": ["how do I get a new person into the system", "where do I create a chart"], "add a scan": ["how do I upload pictures", "where do I put in an OCT"]}

NONES = [x for x in NONE]
CORPUS = []


def corpus():
    """Invented dictations and phone calls of the EHR's own tests: said near a microphone, never an order to the assistant."""
    out = []; get = lambda f: json.loads((TESTS / f).read_text())
    out += get("plan_sentences.json")["staff"] + get("plan_sentences.json")["nobody"]
    for v in get("whole_visits.json") + get("spoken_visits.json"): out += re.split(r"(?<=[.?!])\s+", v["say"])
    for x in get("listen_sentences.json")["silent"].values(): out += [y if isinstance(y, str) else y[0] for y in x]
    out += [x[0] if isinstance(x, list) else x for x in get("next_time_wordings.json")["other"]]
    return [x for x in out if isinstance(x, str) and 8 < len(x) < 160]


CALLS = [x.strip().rstrip(".") for k in ("first", "ordinary", "natural", "booking_complaints") for x in json.loads((TESTS / "call_sentences.json").read_text())[k] if isinstance(x, str) and 8 < len(x) < 90 and not re.search(r"[?:;]|\b(?:called|calling|on the phone)\b", x) and x.isascii()]
CORPUS = corpus()


def one():
    w = who(); a, b = w
    named = a["sub"] == b["sub"]; pron = pick([("she", "her", "her"), ("he", "him", "his")]) if named else (a["sub"], a["obj"], a["pos"]) if a["sub"] in ("she", "he") else pick([("she", "her", "her"), ("he", "him", "his")])
    a |= dict(sub2=pron[0], obj2=pron[1], pos2=pron[2]); b |= dict(sub2="she", obj2="her", pos2="her" if not named else pron[2])
    k = R.random(); D = day(); T = clock(); f = dict(D=D, on=on(D), T=T)
    if k < .10:
        r = R.random()
        if r < .55: named and say(pick(OPENP), "open {P}" if named else "open {pos} chart", w)
        elif r < .7: say(pick(OPEN), "open {pos} chart", w)
        elif r < .87: say(pick(LASTV), "open {pos} last visit", w)
        else: say(pick(VISIT), "open {pos} visit", w)
    elif k < .145: y = pick(list(PAGE)); say(pick(PAGE[y].split("|")), y)
    elif k < .165: say(pick(SCHED), "open the schedule for {D}", **f)
    elif k < .27:
        x = pick(BOOK); why = pick(REASONS); ache = pick(ACHES); said_ache = ache[0].format(sub=pron[0], pos=pron[2]); y = "book {P} {on}" + (" {T}" if "{T}" in x else "") + (" for {W}" if "{W}" in x else f" for {ache[1]}" if "{ache}" in x else "")
        if not chance(.9) and "{T}" in x: T = ("", ""); f["T"] = T; y = y.replace(" {T}", "")
        say(x, y, w, W=why, ache=said_ache, **f)
    elif k < .325: x = pick(MOVE); say(x, "move {P} to {D}" + (" {T}" if "{T}" in x else ""), w, **f)
    elif k < .36: say(pick(CANCEL), "cancel {pos} appointment", w)
    elif k < .375: say(pick(CANCELD), "cancel {pos} appointment {on}", w, **f)
    elif k < .415: say(pick(CHECKIN), "check in {P}", w)
    elif k < .43:
        n = f"{pick(FIRST)} {pick(LAST)}"; y = R.randint(1930, 2022); m, dd = R.randint(1, 12), R.randint(1, 28); born = pick([f"{m}/{dd}/{y}", f"{m:02}/{dd:02}/{y}", f"{MONTHS[m - 1]} {dd}, {y}", f"{MONTHS[m - 1]} {dd} {y}"]); say(pick(REGISTER), "register {N} {B}", N=n, B=born)
    elif k < .47: say(pick(ALLERGY), "add an allergy to {A} for {P}", w, A=pick(SUBSTANCE))
    elif k < .495: say(pick(ALLERGYX), "add an allergy to {A} ({X}) for {P}", w, A=pick(SUBSTANCE), X=pick(REACTION))
    elif k < .545:
        m = pick(MEDICINE); eye = m in EYEDROPS and chance(.6); x = pick(TAKESE if eye else TAKES); s = pick(SIG); say(x, "{sub} takes {M}" + (" {S}" if "{S}" in x else "") + (" {E}" if eye else ""), w, M=m, S=s, E=pick(EYES))
    elif k < .575:
        p = pick(PROBLEM); e = "" if p in SYSTEMIC or chance(.5) else pick(EYES); x = pick(HAS); say(x, "add {B} to {pos} problems", w, B=p if not e else (f"{p} {e[0]}", f"{p} {e[1]}"))
    elif k < .625:
        s = pick(list(STAFF)); job = pick({"front desk": JOB, "technician": TECHJOB, "biller": BILLJOB}[s])[0]; x, y = job.format(**{**a, "pos": pron[2] if named else a["pos"]}), job.format(**{**b, "pos": pron[2] if named else "her"}); say(pick(TELL), "tell the {W} to {K}", w, W=(pick(STAFF[s]), s), K=(x, y))
    elif k < .65: named and say(pick(CALLED), "{sub} called, {C}", w, C=pick(CALLS))
    elif k < .665: say(pick(PHONE), "what is {pos} phone number?", w)
    elif k < .685: goto(w, pick(THING))
    elif k < .70: y = pick(list(PLACES)); say(pick(PLACES[y].split("|")), y)
    elif k < .82: y = pick(list(ASK)); say(pick(ASK[y].split("|")), y, w, ask=True, M=pick(MEDICINE), B=pick(PROBLEM), E=pick(EYES))
    elif k < .855: y = pick(list(ASKC)); say(pick(ASKC[y].split("|")), y, ask=True, M=pick(MEDICINE), B=pick(PROBLEM), **f)
    elif k < .865: y = pick(list(TALK)); say(pick(TALK[y].split("|")), y)
    elif k < .875: y = pick(list(HOWTO)); say(pick(HOWSAY[HOWTO[y]]), y)
    elif k < .945: say(pick(NONES), "none", w, polite=.1, A=pick(SUBSTANCE), B=pick(PROBLEM), M=pick(MEDICINE), X=pick(REACTION), W=pick(["front desk", "technician", "biller"]), **f)
    elif k < .97:      # the same orders, refused, doubted or told as a story
        n = len(OUT); x = pick([pick(OPENP), pick(BOOK), pick(MOVE), pick(CANCEL), pick(CHECKIN), pick(ALLERGY), pick(HAS)])
        if re.match(r"(?:open|bring|put|get|show|pull|book|squeeze|fit|find|make|set|schedule|move|push|reschedule|change|shift|cancel|take|remove|drop|check|mark|add|write|enter|record)\b", x): say(pick(DONT + MAYBE) + x, "none", w, polite=0, W=pick(REASONS), ache=pick(ACHES)[0].format(sub=pron[0], pos=pron[2]), A=pick(SUBSTANCE), B=pick(PROBLEM), **f)
    else: OUT.append((pick(CORPUS), "none"))


def goto(w, z):
    x = pick(GOTO); say(x, "go to {pos} {Z}" if "{pos}" in x else "go to {Z}", w, Z=(pick(THING_SAID[z]), z))


def main(n):
    seen = set()
    while len(seen) < n:
        OUT.clear(); one()
        for x, y in OUT:
            x = re.sub(r"\s+", " ", noise(x)).replace(" ,", ",").replace(" .", ".").strip(); y = re.sub(r"\s+", " ", y).strip()
            if (x, y) not in seen: seen.add((x, y)); print(json.dumps([x, y]))


if __name__ == "__main__": main(int(sys.argv[1]) if len(sys.argv) > 1 else 1000)
