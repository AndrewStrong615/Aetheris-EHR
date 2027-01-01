"""Does the doctor's plan say anything about the eye drops that the lines of the list do not say? For the sheet "Your eye drops" (drop_schedule.py).

ONE RULE: a sentence is understood only when it is, from its first word to its last, one of the whole forms below. Everything else may be about the drops ("Repeat in the right eye.", "Recheck 1 week, wean from there.",
"Cataract surgery Tuesday, first one that evening."), and then the sheet prints no times at all and the desk is told which sentence it was. Knowing every WORD is not enough: all words of those three are ordinary.
The first version let an opening word ("Recheck", "Explained", "SLT") speak for its whole sentence and looked for bad words behind it: 166 of 353 plans of a separate reviewer printed a wrong time. Do not bring that back.
To understand more: add a whole form, or a noun to a list that holds only nouns of its kind. Never a number, a time of day, an eye alone, a verb, or a word that stands for a medicine ("one", "it", "the other", "both").

Two kinds of clauses: INSTRUCTIONS, which name lines of the list and must say exactly what these say (`_instruction`), and everything a plan says beside them (`_aside`): return visits, tests, referrals, care, diseases.
"""
import re

from app import cds, drop_schedule

_N = r"(?:\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a few)"
_COUNT = {"both": 2, "two": 2, "three": 3, "four": 4, "five": 5, "2": 2, "3": 3, "4": 4, "5": 5}
_SPAN = rf"{_N}(?:(?: to | or |-){_N})?[ -]?(?:days?|weeks?|wks?|months?|mos?|years?|yrs?)"
_DAYNAME = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_WHEN = (rf"(?:(?:in |within |at |after |about |approximately |every |for )*{_SPAN}(?: or (?:sooner|earlier|as needed|prn))?|tomorrow|today|now|next (?:week|month|year|visit|time)|(?:on |next |this )?{_DAYNAME}|(?:at |on )?(?:the |her |his |your )?next (?:visit|appointment|exam)"
         r"|(?:at |with |on )?(?:each|every) visit|yearly|annually|every year|as needed|prn|as scheduled|soon|later today)")
_EYE = r"(?:(?:in |of |on |to |for )?(?:the |her |his )?(?:right|left|both|each) eyes?|o[dsu])"
_JOIN = r"(?:, and |, or |, | and | or | / |/| & | plus )"


def _some(words: str) -> str:
    """One or more words of a list, and nothing between them."""
    return rf"(?:\b(?:{'|'.join(sorted(map(re.escape, re.split(r'[,\n]+ *', words.strip())), key=len, reverse=True))})\b(?:[ /-]+(?=\w))?)+(?<![ /-])"


_TEST = r"(?:(?:new|baseline|repeat|serial|routine|full|complete|comprehensive|annual|yearly) )*" + _some("""oct, hvf, visual field, visual fields, field, fields, 24-2, 10-2, 30-2, macula, macular, optic nerve, nerve, nerves, rnfl, gcc, disc, fundus, photo, photos, photography, test, testing, tests, imaging, scan, scans, exam, eye exam, examination, dilated, undilated, dfe,
slit lamp, iop, pressure, pressures, intraocular, eye pressure, check, gonioscopy, gonio, pachymetry, biometry, a-scan, b-scan, ultrasound, refraction, mrx, topography, tomography, fluorescein angiogram, angiogram, fa, icg, ffa, oct-a, octa, schirmer, tear osmolarity, specular microscopy, cell count, vision, acuity,
labs, lab, blood work, bloodwork, blood test, blood tests, cbc, esr, crp, ace, lysozyme, hla-b27, rpr, fta, quantiferon, ana, rf, a1c, hemoglobin, lyme, syphilis, tb, chest x-ray, ct, mri, mra, orbits, orbit, brain, head, culture, cultures, corneal, cornea, diabetic, retinal, retina, glaucoma, cataract, glasses, contact lens, contact lenses, fitting, evaluation, re-evaluation, reassessment, post-op, postop, post op, visit, results, result""")
_DISEASE = _some("""glaucoma, poag, ntg, pacg, pxf, pxg, pds, ohtn, ocular hypertension, open angle, open-angle, primary, secondary, normal tension, narrow angle, narrow angles, angle closure, pseudoexfoliation, pigmentary, suspect, suspects, cataract, cataracts, nuclear sclerosis, nuclear, cortical, posterior subcapsular, psc, ns, sclerotic,
dry eye, dry eyes, syndrome, disease, keratoconjunctivitis sicca, mgd, meibomian gland dysfunction, blepharitis, ocular rosacea, rosacea, conjunctivitis, allergic, bacterial, viral, giant papillary, keratitis, infectious, marginal, punctate, herpetic, herpes simplex, herpes zoster, zoster, corneal, conjunctival, cornea, abrasion, ulcer, erosion, recurrent, foreign body, keratoconus, fuchs, fuchs',
dystrophy, endothelial, pterygium, pinguecula, pingueculae, chalazion, chalazia, hordeolum, stye, ptosis, ectropion, entropion, dermatochalasis, trichiasis, iritis, uveitis, anterior, intermediate, posterior, panuveitis, scleritis, episcleritis, cme, cystoid, macular, macula, edema, diabetic, diabetes, dme, retinopathy, npdr, pdr, bdr, nonproliferative, non-proliferative, proliferative,
amd, armd, dry, wet, exudative, nonexudative, non-exudative, neovascular, age-related, age related, degeneration, drusen, epiretinal membrane, erm, macular hole, pvd, vitreous detachment, vitreous, vitreomacular traction, floaters, flashes, retinal, tear, tears, hole, lattice, crvo, brvo, crao, brao, vein occlusion, branch, central, vein, artery, occlusion, csr, central serous, myopia, hyperopia, astigmatism, presbyopia,
refractive error, amblyopia, strabismus, esotropia, exotropia, esophoria, exophoria, diplopia, migraine, pseudophakia, pseudophakic, pco, posterior capsular opacity, capsular, opacity, opacification, hypertensive, optic neuropathy, optic, neuropathy, neuritis, papilledema, inflammation, postoperative, post-op, postop, mild, moderate, severe, early, advanced, mild stage, moderate stage, severe stage, stage, indeterminate, low risk, high risk,
acute, chronic, bilateral, unilateral, visually significant, type 1, type 2, with, without, no, and""")
_STATUS = (r"(?:(?:is |are |remains? |looks? |was |were |still |now |currently |very |well |clinically |much |overall |mildly )*(?:stable|unchanged|normal|good|fine|excellent|great|better|controlled|well[- ]controlled|at goal|at target|on target|improv(?:ed|ing)|resolv(?:ed|ing)|healed|healing(?: well| nicely)?|quiet|not visually"
           r" significant|visually significant|within normal limits|doing well|inactive|no progression|without progression)(?: today| and (?:stable|unchanged|quiet|at goal))?)")
_READ = r"(?:(?:is |are |was |were |look |looks )*(?:reviewed|done|obtained|reliable|full|pending|sent|drawn|negative)(?: today| and (?:stable|unchanged|normal|reliable|full))*)"      # of a test only: "done" beside a drop is the drop
_MMHG = rf"(?:is |of |today |was )*\d{{1,2}}(?:/\d{{1,2}}| and \d{{1,2}})?(?: mmhg)?(?: today)?(?: {_EYE})?"
_TROUBLES = _some("""worse, worsens, worsening, worsen, not better, not improved, not improving, not resolved, not healed, no better, no improvement, does not improve, doesn't improve, fails to improve, it gets worse, gets worse, this gets worse, any, new, more, increased, increasing, sudden, severe, pain, eye, redness, red, flashes, flash, floaters, curtain, shadow, veil, vision, loss of vision, vision loss, visual loss, decrease in vision, decreased,
decrease, decreasing, drop in vision, blurry, blurred, change, changes, in vision, problem, problems, symptom, symptoms, light sensitivity, photophobia, discharge, swelling, fever, concerns, questions, or, and, of, the, a, an, in, recurs, comes back, needed, necessary, it, is, are, there, back, there is, there are, nausea, headache, halos, double vision, signs, infection, retinal detachment, detachment, getting, symptomatic, persistent, persists""")
_TROUBLE = rf"{_TROUBLES}(?:{_JOIN}{_TROUBLES})*"
_TROUBLED = rf"(?:only )?(?:if|for|with|when|should there be) (?:it )?(?:comes? back|returns?|recurs?|{_TROUBLE})"
_SOONER = rf"(?:,? ?(?:or |but |and )?(?:sooner|earlier|immediately|right away|asap|at once|call)(?: {_TROUBLED})?)"
_SERVICE = _some("""retina, retinal, cornea, corneal, glaucoma, oculoplastics, oculoplastic, oculoplasty, plastics, uveitis, pediatric, ophthalmology, neuro-ophthalmology, neuro-ophthalmologist, neurology, neurologist, neurosurgery, rheumatology, rheumatologist, endocrinology, endocrinologist, cardiology, cardiologist, dermatology, allergy, allergist, ent, optometry,
optometrist, optician, low vision, pcp, primary care, primary, care, physician, provider, family doctor, doctor, specialist, service, clinic, surgery, surgeon, internal medicine, internist, the, a, an, his, her, their, patient's, local""")
_DOCTOR = r"(?:dr\.? [a-z][a-z'-]+(?! (?:right|left))|me|us|our (?:office|clinic))"
_LASER = _some("""slt, selective laser trabeculoplasty, alt, lpi, laser, laser iridotomy, iridotomy, peripheral, yag, yag capsulotomy, capsulotomy, prp, panretinal photocoagulation, photocoagulation, focal, barricade, retinopexy, cataract surgery, cataract extraction, phaco, iol, surgery, trabeculectomy, tube shunt, migs, istent, vitrectomy, blepharoplasty, ptosis repair,
excision, incision and drainage, i&d, punctal plugs, punctal plug, plugs, plug, upper, lower, dextenza, pterygium, chalazion, foreign body removal, foreign body, epilation, injection, injections, intravitreal injection, intravitreal, biopsy, corneal""")
_DONE = r"(?:(?:, )?(?:\d+ (?:spots|shots|burns)|no complications?)|(?:was |were |is )?(?:done|performed|completed|given|placed|removed|inserted|epilated)|without complications?|(?:well )?tolerated(?: well)?|uncomplicated|today|successful|successfully|(?:and |, )(?=(?:well )?tolerated|uncomplicated))"
_OFTEN = r"(?:(?:once|twice|(?:2|3|4|two|three|four) times) (?:a|per|each) day|(?:once |twice )?daily|every day|at bedtime|at night|nightly|every (?:night|morning|evening)|in the (?:morning|evening)|while sleeping|when sleeping|for \d+ minutes|often|regularly|as needed|prn|full[- ]time|outdoors|at home|when outside)"
_CARE = _some("""warm compresses, warm compress, hot compresses, cool compresses, cool compress, cold compresses, lid hygiene, eyelid hygiene, lid scrubs, eyelid scrubs, lid scrub, lid wipes, lid massage, baby shampoo, hypochlorous acid, eye shield, shield, amsler grid, amsler, areds 2, areds2, areds, areds vitamins, omega 3, omega-3, omega 3 fish oil, omega-3 fish oil, fish oil, fish oil supplements,
sunglasses, uv protection, hat, protective eyewear, polycarbonate glasses, glasses, new glasses, reading glasses, readers, bifocals, humidifier, blink breaks, blinking, screen breaks, 20-20-20 rule, hydration, artificial tears as needed, preservative-free tears as needed, preservative free tears as needed, preservative-free artificial tears as needed, preservative free artificial tears as needed,
pf tears as needed, lubricating drops as needed, tears as needed, blood sugar control, good blood sugar control, glucose control, blood pressure control, good control, smoking cessation, hand washing, handwashing, hand hygiene, leafy greens, healthy diet, head of bed elevated, sleep with head elevated, face down positioning""")
_AVOID = _some("""heavy lifting, lifting, bending, straining, strenuous activity, strenuous exercise, exercise, eye rubbing, rubbing, rub, rubbing eyes, rubbing the eye, rubbing the eyes, rubbing eye, rub the eye, rub eyes, swimming, swim, pools, hot tubs, water in the eye, makeup, make-up, eye makeup, mascara, contact lens wear, contact lens, contact lenses, contacts, lens wear, driving, drive, allergens, pets, dust, smoking, smoke,
sharing towels, share towels, towels, touching the eye, touch the eye, dusty environments, wind, fans, air travel, flying, retinopathy, diabetic retinopathy, macular edema, neovascularization, holes, tears, breaks, detachment, retinal detachment, holes or tears, surgery, surgery needed, treatment needed, intervention, intervention needed, infection, progression, complications, questions""")
_TOPIC = _some("""risks, risk, benefits, benefit, alternatives, options, treatment options, precautions, warning signs, warnings, signs, symptoms, signs and symptoms, retinal detachment, rd, endophthalmitis, infection, glaucoma, cataract, cataracts, macular degeneration, diabetes, dry eye, disease, diagnosis, prognosis, natural history, findings, results, test results, photos, importance, compliance, adherence, follow-up, follow up, drop technique,
drop instillation technique, side effects, surgery, cataract surgery, laser, slt, procedure, injection, injections, vision loss, driving, glasses, contact lens hygiene, hygiene, hand washing, contagious nature, smoking cessation, blood sugar control, diet, in detail, at length, the, of, and, or, with, for, patient, family, the patient, daughter, son, wife, husband, mother, today, again, long-term, blindness, condition, plan, treatment plan,
realistic expectations, risks of not treating, risks of steroids, bleeding, loss of vision, need for more surgery, need for additional surgery, questions, technique,
importance of using drops every day, importance of using the drops every day, importance of taking drops every day, importance of daily drops, importance of drops, angle closure, all""")
_TALKED = r"(?:discussed|reviewed|explained|stressed|emphasized|reinforced|given|provided|answered|understood|counseled|counselled|educated|advised|recommended)"

_ASIDES = [re.compile(rf"(?:{form})[ .!;]*") for form in (
    # seeing the patient again. The reason must be a test, a disease or "if worse": "Return in 1 week, wean from there" is not one
    rf"(?:return|returning|returns|rtc|rv|back|come back|follow[- ]?up|f/u|fu|recheck|re-check|reassess|re-evaluate|reevaluate|see (?:her |him |them |you |patient )?(?:back|again)|see (?:her|him|them|you|patient)|visit|appointment|next visit|next appointment)(?: (?:to (?:the )?(?:clinic|office)|visit|appointment|exam|here))*(?: with {_DOCTOR})?(?: {_TEST})?"
    rf"(?: {_WHEN})?(?: with {_DOCTOR})?(?: (?:(?:for|with|and) )?(?:an? |the )?(?:{_TEST}|{_DISEASE})(?: {_EYE})?(?:{_JOIN}(?:an? )?{_TEST}(?: {_EYE})?)*)?(?: {_WHEN})?(?: {_TROUBLED})?{_SOONER}?",
    # a test: ordered, planned, read
    rf"(?:(?:order|ordered|obtain|get|schedule|scheduled|plan|plan for|will (?:order|get|obtain|check|repeat)|check|do|perform|recommend|consider|reviewed|need|needs|send|sent|refer for) )?(?:an? |the |for )?{_TEST}(?: {_EYE})?(?:{_JOIN}{_TEST}(?: {_EYE})?)*(?: today)?(?: (?:{_STATUS}|{_READ}))?(?: {_WHEN})?(?: {_EYE})?(?: {_TROUBLED})?",
    rf"(?:iops?|pressures?|eye pressures?|intraocular pressures?)(?: {_EYE})?(?:,? {_MMHG})?(?: {_STATUS})?(?: {_EYE})?",
    # a disease and how it is
    rf"(?:no |history of |status post |s/p )?{_DISEASE}(?: {_EYE})?(?: (?:after|following|post) (?:{_LASER}|cataract))?(?:,? {_STATUS})?(?: {_EYE})?(?:,? (?:observe|monitor|will monitor|follow|watch)(?: {_WHEN})?)?",
    rf"{_STATUS}(?: {_EYE})?(?: after (?:{_LASER})(?: {_EYE})?)?|(?:doing|healing|looks?|looking|feels?|feeling|recovering)(?: (?:very|quite|much))?(?: (?:well|good|great|better|nicely|as expected))(?: after (?:{_LASER})(?: {_EYE})?)?|no changes?(?: in (?:treatment|management|plan|vision))?",
    rf"(?:post[- ]?op(?:erative)?|status post|s/p|pod)[ #]*(?:day|week|month)?[ #]*(?:\d{{1,2}}|{_N})?(?: {_LASER})?(?: {_EYE})?(?:,? {_STATUS})?",
    rf"(?:will )?(?:observe|observation|monitor|monitoring|continue (?:to )?(?:monitor|observe|observation|monitoring)|watch|watchful waiting|conservative management|reassured|reassurance|reassure patient)(?: (?:for now|for (?:{_TROUBLE}|{_DISEASE})|closely|only))*(?: {_WHEN})?",
    rf"should (?:clear|heal|resolve|improve|get better)(?: (?:on its own|by itself|soon|{_WHEN}))*",
    # care that is no medicine
    rf"(?:(?:start|continue|recommend|recommended|do|use|wear|begin|add|resume|try|consider|encouraged?|with|advised|update|updated) )?(?:an? |the |with )?{_CARE}(?: {_EYE})?(?: {_OFTEN})*(?: {_EYE})?(?: for {_SPAN})?",
    rf"(?:(?:new|updated?) )?(?:glasses|spectacles?|contact lens(?:es)?)(?: (?:rx|prescription))?(?: (?:was |were )?(?:given|updated|provided|released|today|dispensed))*|(?:updated?|new|gave|release) (?:glasses|spectacle|contact lens) (?:rx|prescription)",
    rf"(?:no|avoid|do not|don't|stop|quit)(?: any)? {_AVOID}(?:{_JOIN}(?:no |avoid )?{_AVOID})*(?: {_EYE})?(?: (?:for {_SPAN}|until (?:healed|seen|the next visit|next visit|cleared|resolved)))?",
    r"wash hands(?: (?:often|frequently|well))?|blink (?:often|more)|quit smoking|stop smoking|may (?:resume|return to) (?:normal activities|normal activity|work|school)|may sting(?: at first| a little)?|(?:it )?(?:takes|may take|can take) \d+(?: to \d+)? (?:weeks|months) to work|sleep with (?:the )?shield(?: on)?",
    # talk, letters, referrals
    rf"(?:{_TALKED}|went over|gave|talked about|counsel|educate)(?: on| about)? {_TOPIC}(?:{_JOIN}{_TOPIC})*(?: (?:today|{_TALKED}))*|{_TOPIC}(?:{_JOIN}{_TOPIC})* (?:was |were )?{_TALKED}(?: (?:today|again|with (?:the )?(?:patient|family)))*",
    r"(?:the )?(?:patient|pt|she|he|they|family|daughter|son|wife|husband)?(?: |^)?(?:understands?|understood|agrees?|agreed|voiced understanding|voices understanding|verbalized understanding|wishes to proceed|is aware|reassured|consents?|consented)(?: (?:and agrees|and understands|to|with))*(?: (?:the|this))?(?: plan)?|(?:all )?questions (?:were )?answered",
    rf"(?:patient (?:to|will|should|knows to|told to|advised to) )?(?:call|call us|call the (?:office|clinic)|phone us|come in|come back|return|go to (?:the )?(?:er|emergency room))(?: (?:immediately|right away|at once|asap|promptly|sooner))? {_TROUBLED}",
    rf"(?:refer|referred|referral|consult|consultation|letter|send (?:a )?(?:letter|note|report|records)|note|report|copy|see|refer patient)(?: (?:to|with|for))? (?:{_SERVICE}|dr\.? [a-z][a-z'-]+)(?: (?:for|regarding|about|with|re) (?:an? |the )?(?:{_DISEASE}|{_TEST}|{_LASER}|{_SERVICE}))?(?: {_EYE})?(?: {_WHEN})?",
    rf"(?:no|declines|declined|defer|deferred) {_LASER}(?: {_EYE})?(?: (?:needed|indicated|today|now|for now|at this time|at this point))*|{_LASER}(?: {_EYE})? (?:deferred|declined|not needed|not indicated|not recommended)(?: (?:today|for now|at this time|at this point))?",
    rf"(?:{_TOPIC} )?(?:precautions|warnings|warning signs)(?: {_TALKED})?|(?:informed |written )?consent (?:obtained|signed|given)|(?:follow |follow the )?20-20-20 rule|(?:use )?(?:a )?humidifier(?: in the bedroom| at night)?|thank you(?: for (?:the|this) referral)?|(?:may )?(?:resume|return to) (?:contact lens wear|contact lenses|contacts|work|school|activities|normal activities)(?: {_WHEN})?",
    rf"(?:work|school) note(?: (?:given|for {_SPAN}))*",
    # a laser, an injection or an operation that is over, or only thought about
    rf"(?:status post |s/p )?{_LASER}(?: {_EYE})?(?:,? {_DONE})+(?: {_EYE})?(?:,? {_DONE})*",
    rf"(?:will )?(?:consider|discuss|discussed|may need|candidate for|offer|offered|declines|declined)(?: (?:a|an|the))? {_LASER}(?: {_EYE})?(?: (?:{_WHEN}|in (?:the )?future|if (?:the )?(?:pressures? rises?|iop rises?|progression|progresses|progressing|worse|it progresses|vision worsens|symptomatic|{_TROUBLE}|no better(?: {_WHEN})?)))?|{_LASER} if (?:no better|not better|not improved|worse|persistent)(?: {_WHEN})?",
)]
# An operation that is still to come, beside drops prescribed today: nobody knows whether they begin before it or after it
_OPERATION = re.compile(rf"(?:(?:plan|plan for|schedule|scheduled|scheduled for|proceed with|recommend|book|continue|needs|will schedule|will need|for|refer for) )?{_LASER}(?: {_EYE})?(?: (?:scheduled|planned))?(?: {_WHEN})?[ .!]*")

_MEDS = r"(?:(?:eye ?)?drops?|eyedrops|meds?|medications?|medicines?|agents?|bottles)"
_KIND = r"(?:(?:the|his|her|their|your|current|present|same|existing|of|glaucoma|eye|pressure|topical|prescribed) )*"
_ALL = re.compile(rf"(?:(?:cont|continue|continues|continuing|keep|stay on|remain on|maintain|refill|refilled|resume|use|take) )(?:with |on |using )?(?:all {_KIND}{_MEDS}|all|{_KIND}(?P<n>both|two|three|four|five|[2-5])? ?{_KIND}(?:{_MEDS}|regimen|treatment|management|therapy|plan|care))(?: (?:as before|as prescribed|as directed|unchanged|the same|as is|for now|refilled))*[ .!]*"
                  rf"|(?:{_MEDS}|regimen|treatment|management|all {_MEDS}) (?:unchanged|as before|refilled|as prescribed)[ .]*|no changes? (?:to|in) (?:the )?(?:current )?(?:{_MEDS}|regimen)[ .]*")
_ON = re.compile(rf"(?:(?:{_TEST}|{_DISEASE})(?: {_EYE})?,? )?{_STATUS}(?: {_EYE})? (?:on|with) (?:{_KIND}(?P<n>both|two|three|four|five|[2-5]) {_KIND}{_MEDS}|{_KIND}(?:{_MEDS}|regimen|treatment|therapy)|(?P<drugs><\d+>(?:{_JOIN}<\d+>)*))[ .]*")
_GOES_ON = r"cont|continue|continues|continuing|keep|keep using|keep on|stay on|remain on|maintain|refill|refilled|start|starting|started|begin|add|use|using|take|resume|restart|prescribe|prescribed|rx|try"
_MOVES = r"increase|increased|decrease|decreased|reduce|reduced|cut|change|changed|taper"
_ENDS = r"stop|stopped|discontinue|discontinued|d/c|dc|finish"
_DO = re.compile(rf"(?:(?P<on>{_GOES_ON})|(?P<move>{_MOVES})|(?P<end>{_ENDS})|(?P<swap>(?:switch|change|changed|switched) to))? ?(?:with |using )?(?:the |his |her |your |on )?(?P<drugs><\d+>(?:{_JOIN}(?:the )?<\d+>)*)(?P<rest>.*)")
_MORE = re.compile(rf"(?P<rest>(?=.*{_EYE}).+)")
_LEAD = re.compile(r"^(?:\(?\d{1,2}[.)]\s+|[-*\u2022]+\s*|#\s*|plans?\s*[:,-]\s*|(?:plan is to|we will|i will|we'll|i'll|will|please|also|and|ok|okay|patient (?:will|to|should)|pt (?:will|to|should)|she (?:will|should)|he (?:will|should)|they (?:will|should)|we|i|a/p:)\s+)+")
_CUT = re.compile(r"\s*[;,:]\s*(?:and |also )*|\s+and (?:also )?|\s+[-\u2013]+\s+|\.\s+")
_FORMS = re.compile(r"\s*\b(?:ophthalmic |eye )?(ointment|gel|drops?|solution|suspension|emulsion)\b")
_STRENGTH = re.compile(r"\s*(\d*\.?\d+)\s?%")
_INJECTED = {"aflibercept", "bevacizumab", "ranibizumab", "faricimab", "brolucizumab", "pegcetacoplan", "avacincaptad"}
_INJECTION = re.compile(rf"(?:(?:continue|plan|consider|schedule|repeat|monthly|next) )?(?:intravitreal |monthly )*(?P<drugs><\d+>)(?: (?:injections?|intravitreal(?:ly)?|#\d+|number \d+|{_DONE}|{_EYE}|{_WHEN}|as scheduled))*[ .]*")


class Plan:
    """The lines of the list, to compare a plan with. `lines`: [{"name", "eye" (in words), "how", "drugs" (ingredients), "on" (still used), "new" (prescribed today)}]. `old`: the sentences are those of an earlier visit: what they say of a
    medicine that is no line any more is over, and "both drops" counted others."""

    def __init__(self, lines: list[dict], old: bool = False):
        self.lines, self.old = [{**m, "steps": drop_schedule.read(m["how"], m["eye"]) if m["on"] else None, "words": re.findall(r"[a-z0-9.']+", _STRENGTH.sub(" ", m["name"].lower()))} for m in lines], old
        self.restated = set()                                                # lines whose directions were said again in full
        self.names = {" ".join(m["words"]): m["drugs"] for m in self.lines}

    def understands(self, sentence: str) -> bool:
        """`sentence` with the doctors' shorthand written out (summary.plain)."""
        text = re.sub(r"\s+", " ", sentence.lower().replace("\u2019", "'")).strip()
        if len(text) > 600:
            return False
        text = _LEAD.sub("", text).strip(" .!;")
        self.said = []
        text = self._with_drugs(text)
        cuts = [(0, 0)] + [(m.start(), m.end()) for m in _CUT.finditer(text)] + [(len(text), len(text))]
        if len(cuts) > 40:
            return False
        seen = {}
        def from_(i, before):
            """Everything from cut i on, as whole clauses, the longest first. `before`: the medicine of the clause in front, for "four times a day right eye and twice a day left eye"."""
            if i == len(cuts) - 1:
                return True
            if (i, before) not in seen:
                seen[i, before] = any((got := self._clause(_LEAD.sub("", text[cuts[i][1]:cuts[j][0]].strip()), before)) is not None and from_(j, got) for j in range(len(cuts) - 1, i, -1))
            return seen[i, before]
        return not re.sub(r"^\d{1,2}[.)]?$", "", text) or from_(0, None)

    def _with_drugs(self, text: str) -> str:
        """Each medicine as <number>, with its strength and form. What no table knows stays a word, and then the sentence is not understood."""
        out, at = [], 0
        words = list(re.finditer(r"[a-z0-9][a-z0-9.'-]*[a-z0-9]|[a-z0-9]", text))
        i = 0
        while i < len(words):
            for n in range(min(5, len(words) - i), 0, -1):
                start, end = words[i].start(), words[i + n - 1].end()
                piece = text[start:end]
                flat = " ".join(re.findall(r"[a-z0-9.']+", piece))
                if re.search(r"[^\w\s.'-]", piece):
                    continue
                drugs = self.names.get(flat) or cds.NAMES.get(flat) or (cds.read(piece).ingredients if n == 1 else None)
                if drugs and flat != "laser":
                    strength, form = None, None
                    for _ in range(3):
                        if m := _STRENGTH.match(text, end):
                            strength, end = float(m[1]), m.end()
                        elif m := _FORMS.match(text, end):
                            form, end = m[1], m.end()
                    out.append(text[at:start] + f"<{len(self.said)}>")
                    self.said.append((frozenset(drugs), strength, form))
                    at = end
                    while i < len(words) and words[i].start() < end:
                        i += 1
                    break
            else:
                i += 1
        return "".join(out) + text[at:]

    def _clause(self, x: str, before: str | None) -> str | None:
        """None: not understood. Else the medicines it spoke of ("<0>, <1>"). `before`: those of the clause in front, None for the first one."""
        if not x:
            return before or ""
        drops = sum(m["on"] for m in self.lines)
        if (m := _ALL.fullmatch(x)) or (m := _ON.fullmatch(x)):
            said = m.groupdict().get("drugs")
            if said:                                                         # "at goal on latanoprost", and there are two: is the other one over?
                meant = {self._key(d) for d in re.findall(r"\d+", said)}
                return "" if self.old or meant == {m["drugs"] for m in self.lines if m["on"]} else None
            return "" if not m["n"] or self.old or _COUNT[m["n"]] == drops else None
        if "<" not in x:
            if any(form.fullmatch(x) for form in _ASIDES) or _OPERATION.fullmatch(x) and (self.old or not any(m["new"] for m in self.lines)):
                return ""
            return before if before and (m := _MORE.fullmatch(x)) and self._instruction(before, m["rest"], "on") else None
        if (m := _INJECTION.fullmatch(x)) and self._key(re.search(r"\d+", m["drugs"])[0]) <= _INJECTED:
            return ""
        if not (m := _DO.fullmatch(x)):
            return None
        if before is not None and not (m["on"] or m["move"] or m["end"] or m["swap"]) and drop_schedule.read(m["rest"].strip(" ,:"), None) is None:
            return None                                                      # "Stop Vigamox and Acular": the second one has no verb of its own
        verb = next((k for k in ("on", "move", "end", "swap") if m[k]), "on")
        return m["drugs"] if self._instruction(m["drugs"], m["rest"], verb) else None

    def _key(self, number: str) -> frozenset:
        return self.said[int(number)][0]

    def _instruction(self, drugs: str, rest: str, verb: str) -> bool:
        return all(self._one(*self.said[int(d)], rest.strip(" ,:"), verb) for d in re.findall(r"\d+", drugs))

    def _one(self, drugs, strength, form, rest, verb) -> bool:
        """Do the lines say exactly this?"""
        rest = re.sub(rf"(?: |^)for (?:the |her |his )?{_DISEASE}$| ?\brefilled$", "", rest).strip()
        mine = [m for m in self.lines if m["drugs"] == drugs and self._fits(m, strength, form)]
        if not mine and any(m["drugs"] & drugs for m in self.lines):         # "timolol", and the list has Cosopt; another strength
            return False
        side = next((drop_schedule._SIDES.get(m["side"]) for kind, rx in drop_schedule._TOKENS if kind == "eye" and (m := rx.fullmatch(re.sub(r" (?:today|now)$", "", rest)))), None)
        if verb == "end":
            if rest and not side and rest not in ("today", "now"):
                return False
            left = [m for m in mine if m["on"] and (not side or self._meet(side, m["eye"]))]
            return not left and (self.old or any(not m["on"] for m in mine))
        mine = [m for m in mine if m["on"]]
        if not mine:
            return self.old and (not rest or bool(side) or drop_schedule.read(re.sub(r"^to ", "", rest), None) is not None)
        if verb == "swap" and not self.old and not any(not m["on"] for m in self.lines):
            return False                                                     # "Switch to Durezol", and nothing was stopped for it
        if side:
            return verb != "move" and (any(m["eye"] == side for m in mine))
        if not rest:
            return verb != "move"
        if re.fullmatch(r"(?:as before|as prescribed|as directed|unchanged|the same|for now|as is)", rest):
            return verb != "move"
        if re.fullmatch(r"taper as (?:prescribed|directed|written)", rest):
            return all(len(m["steps"] or []) > 1 for m in mine)
        rest = re.sub(r"^to ", "", rest)
        says = [(m, drop_schedule.read(rest, m["eye"])) for m in mine]
        same = [got is not None and _same(got, m["steps"]) for m, got in says]
        names_eye = re.search(rf"\b{_EYE}", rest)
        self.restated |= {m["name"] for (m, _), ok in zip(says, same) if ok}
        return any(same) if names_eye else all(same)

    @staticmethod
    def _meet(side, eye):
        return side == eye or "both eyes" in (side, eye) or not eye

    @staticmethod
    def _fits(m, strength, form) -> bool:
        has = [float(x) for x in re.findall(r"(\d*\.?\d+)\s?%", m["name"])]
        return (strength is None or not has or strength in has) and (form not in ("ointment", "gel") or form in m["name"].lower())


def _same(a, b) -> bool:
    """The same steps; "daily" is "once a day"."""
    def flat(steps):
        return [(s["when"], tuple(s["times"]) if s["times"] is not None else re.sub(r"^(?:daily|every day|(?:1|one) time (?:a|per|each) day|once (?:daily|per day|each day))$", "once a day", s["how"])) for s in steps]
    return a is not None and b is not None and flat(a) == flat(b)
