"""Does the doctor's plan say anything about the eye drops that the lines of the list do not say? For the sheet "Your eye drops" (drop_schedule.py).

ONE RULE: a sentence is understood only when it is, from its first word to its last, one of the whole forms below. Everything else may be about the drops ("Repeat in the right eye.", "Recheck 1 week, wean from there.",
"Cataract surgery Tuesday, first one that evening."), and then the sheet prints no times at all and the desk is told which sentence it was. Knowing every WORD is not enough: all words of those three are ordinary.
The first version let an opening word ("Recheck", "Explained", "SLT") speak for its whole sentence and looked for bad words behind it: 166 of 353 plans of a separate reviewer printed a wrong time. Do not bring that back.
To understand more: add a whole form, or a noun to a list that holds only nouns of its kind. Never a number, a time of day, an eye alone, a verb, or a word that stands for a medicine ("one", "it", "the other", "both").

Three kinds of clauses: INSTRUCTIONS, which name lines of the list and must say exactly what these say (`_instruction`); how things are (`_STATE`); and what is to happen beside the drops (`_ASIDES`): return visits, tests, referrals, care.
In one sentence an instruction may stand behind a state, never behind what is to happen: "Return in 2 weeks and start latanoprost" begins in two weeks (a second reviewer: 145 of 633 printed a mark before this rule).
"""
import functools
import re

from app import cds, coding, drop_schedule, med_list

_BOTH = r"(?:, and |, | and | & | plus )"      # between medicines: "timolol or brimonidine" and "timolol/latanoprost" are not two of them
_N = r"(?:\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a few)"
_COUNT = {"both": 2, "two": 2, "three": 3, "four": 4, "five": 5, "2": 2, "3": 3, "4": 4, "5": 5}
_SPAN = rf"{_N}(?:(?: to | or |-){_N})?[ -]?(?:days?|weeks?|wks?|months?|mos?|years?|yrs?)"
_DAYNAME = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_WHEN = (rf"(?:(?:in |within |at |after |about |approximately |every |for )*{_SPAN}(?: or (?:sooner|earlier|as needed|prn))?|tomorrow|today|now|next (?:week|month|year|visit|time)|(?:on |next |this )?{_DAYNAME}|(?:at |on )?(?:the |her |his |your )?next (?:visit|appointment|exam)"
         r"|(?:at |with |on )?(?:each|every) visit|yearly|annually|every year|as needed|prn|as scheduled|soon|later today)")
_EYE = r"(?:(?:in |of |on |to |for )?(?:the |her |his )?(?:right|left|both|each) eyes?|o[dsu])"
_JOIN = r"(?:, and |, or |, | and | or | / |/| & | plus )"


def _some(words: str) -> str:
    """One or more words of a list, and nothing between them. Possessive (`*+`): a sentence can be read in one way only, or 20 words of "pain or redness or ..." would take seconds. So no list may hold a word that joins ("or")."""
    one = rf"(?:{'|'.join(sorted(map(re.escape, re.split(r'[,\n]+ *', words.strip(' ,'))), key=len, reverse=True))})\b"
    return rf"(?>\b{one}(?:[ -]{one})*+)"


_TEST = r"(?:(?:new|baseline|repeat|serial|routine|full|complete|comprehensive|annual|yearly) )*" + _some("""oct, hvf, visual field, visual fields, field, fields, 24-2, 10-2, 30-2, macula, macular, optic nerve, nerve, nerves, rnfl, gcc, disc, fundus, photo, photos, photography, test, testing, tests, imaging, scan, scans, exam, eye exam, examination, dilated, undilated, dfe,
slit lamp, iop, pressure, pressures, intraocular, eye pressure, check, gonioscopy, gonio, pachymetry, biometry, a-scan, b-scan, ultrasound, refraction, cycloplegic, dilation, axial length, mrx, topography, tomography, fluorescein angiogram, angiogram, fa, icg, ffa, oct-a, octa, schirmer, tear osmolarity, specular microscopy, cell count, vision, acuity,
labs, lab, blood work, bloodwork, blood test, blood tests, cbc, esr, crp, ace, lysozyme, hla-b27, rpr, fta, quantiferon, ana, rf, a1c, hemoglobin, lyme, syphilis, tb, chest x-ray, oct mac, mac, vf, va, bcva, bp, ct, mri, mra, orbits, orbit, brain, head, culture, cultures, corneal, cornea, diabetic, retinal, retina, glaucoma, glasses, contact lens, contact lenses, fitting, evaluation, re-evaluation, reassessment, post-op, postop, post op, visit, results, result""")
_DISEASE = _some("""glaucoma, poag, ntg, pacg, pxf, pxg, pds, ohtn, ocular hypertension, open angle, open-angle, primary, secondary, normal tension, narrow angle, narrow angles, angle closure, pseudoexfoliation, pigmentary, suspect, suspects, cataract, cataracts, nuclear sclerosis, nuclear, cortical, posterior subcapsular, psc, ns, sclerotic,
dry eye, dry eyes, syndrome, disease, keratoconjunctivitis sicca, mgd, meibomian gland dysfunction, blepharitis, ocular rosacea, rosacea, conjunctivitis, allergic, bacterial, viral, giant papillary, keratitis, infectious, marginal, punctate, herpetic, herpes simplex, herpes zoster, zoster, corneal, conjunctival, cornea, abrasion, ulcer, erosion, recurrent, foreign body, keratoconus, fuchs,
dystrophy, endothelial, pterygium, pinguecula, pingueculae, chalazion, chalazia, hordeolum, stye, ptosis, ectropion, entropion, dermatochalasis, trichiasis, iritis, uveitis, anterior, intermediate, posterior, panuveitis, scleritis, episcleritis, cme, cystoid, macular, macula, edema, diabetic, diabetes, dme, retinopathy, npdr, pdr, bdr, nonproliferative, non-proliferative, proliferative,
amd, armd, dry, wet, exudative, nonexudative, non-exudative, neovascular, age-related, age related, degeneration, drusen, epiretinal membrane, erm, macular hole, pvd, vitreous detachment, vitreous, vitreomacular traction, floaters, flashes, retinal, hole, lattice, retinal tear, retinal tears, crvo, brvo, crao, brao, vein occlusion, branch, central, vein, artery, occlusion, csr, central serous, myopia, hyperopia, astigmatism, presbyopia,
refractive error, amblyopia, strabismus, esotropia, exotropia, esophoria, exophoria, diplopia, migraine, pseudophakia, pseudophakic, pco, posterior capsular opacity, capsular, opacity, opacification, hypertensive, optic neuropathy, optic, neuropathy, neuritis, papilledema, inflammation, postoperative, post-op, postop, mild, moderate, severe, early, advanced, mild stage, moderate stage, severe stage, stage, indeterminate, low risk, high risk,
allergies, ocular allergies, seasonal, cell, cells, flare, lul, lll, rul, rll, acute, chronic, bilateral, unilateral, visually significant, type 1, type 2""") + r"(?:(?: with| without| and)(?: no)? (?:macular edema|neovascularization|retinopathy|blepharitis|dry eyes?|cataracts?|glaucoma|inflammation|edema|retinal tears?|tears?|detachment|hemorrhage))?"
# What is watched, and what no drop on a list is for. "Ocular hypertension, observe." beside timolol may mean that the timolol is over.
_WATCHED = r"(?:(?:mild|early|moderate|trace) )*" + _some("""cataract, cataracts, nuclear sclerosis, drusen, dry amd, pvd, vitreous detachment, posterior vitreous detachment, posterior, vitreous, floaters, erm, epiretinal membrane, lattice, lattice degeneration, dermatochalasis, nevus, choroidal nevus, pco, posterior capsular opacity, macular, chrpe""")
_STATUS = (r"(?:(?:is |are |remains? |looks? |was |were |still |now |currently |very |well |clinically |much |overall |mildly )*(?:stable|unchanged|normal|good|fine|excellent|great|better|controlled|well[- ]controlled|uncontrolled|above (?:goal|target)|not at (?:goal|target)|at goal|at target|on target|improv(?:ed|ing)|resolv(?:ed|ing)|healed|healing(?: well| nicely)?|quiet|doing (?:well|great)|not visually"
           r" significant|visually significant|within normal limits|inactive|no progression|without progression)(?: today| and (?:stable|unchanged|quiet|at goal))?)")
_READ = r"(?:(?:is |are |was |were |look |looks )*(?:reviewed|done|obtained|reliable|full|pending|sent|drawn|negative)(?: today| and (?:stable|unchanged|normal|reliable|full))*)"      # of a test only: "done" beside a drop is the drop
_MMHG = rf"(?:is |of |today |was )*\d{{1,2}}(?:/\d{{1,2}}| and \d{{1,2}})?(?: mmhg)?(?: today)?(?: {_EYE})?"
_TROUBLES = _some("""worse, worsens, worsening, worsen, not better, not improved, not improving, not resolved, not healed, no better, no improvement, does not improve, doesn't improve, fails to improve, it gets worse, gets worse, this gets worse, any, new, more, increased, increasing, sudden, severe, pain, eye, redness, red, flashes, flash, floaters, curtain, shadow, veil, vision, loss of vision, vision loss, visual loss, decrease in vision, decreased,
decrease, decreasing, drop in vision, blurry, blurred, change, changes, in vision, problem, problems, symptom, symptoms, light sensitivity, photophobia, discharge, swelling, fever, concerns, questions, of, the, a, an, in, recurs, comes back, needed, necessary, it, is, are, there, back, there is, there are, nausea, headache, halos, double vision, signs, infection, retinal detachment, detachment, getting, symptomatic, persistent, persists""")
_TROUBLE = rf"{_TROUBLES}(?:{_JOIN}{_TROUBLES})*"
_TROUBLED = rf"(?:only )?(?:if|for|with|when|should there be) (?:it )?(?:comes? back|returns?|recurs?|{_TROUBLE})"
_SOONER = rf"(?:,? ?(?:or |but |and )?(?:sooner|earlier|immediately|right away|asap|at once|call)(?: {_TROUBLED})?)"
_SERVICE = _some("""retina, retinal, cornea, corneal, glaucoma, oculoplastics, oculoplastic, oculoplasty, plastics, uveitis, pediatric, ophthalmology, neuro-ophthalmology, neuro-ophthalmologist, neurology, neurologist, neurosurgery, rheumatology, rheumatologist, endocrinology, endocrinologist, cardiology, cardiologist, dermatology, allergy, allergist, ent, optometry,
optometrist, optician, low vision, pcp, primary care, primary, care, physician, provider, family doctor, doctor, specialist, service, clinic, surgery, surgeon, internal medicine, internist, the, a, an, his, her, their, patient's, local""")
_DOCTOR = r"(?:dr\.? [a-z][a-z'-]+(?! (?:right|left))|me|us|our (?:office|clinic))"
_LASER = _some("""slt, selective laser trabeculoplasty, alt, lpi, laser, laser iridotomy, iridotomy, peripheral, yag, yag capsulotomy, capsulotomy, prp, panretinal photocoagulation, photocoagulation, focal, barricade, retinopexy, cataract surgery, cataract extraction, phaco, iol, surgery, ceiol, ce/iol, phacoemulsification, kpe, trabeculectomy, tube shunt, migs, istent, vitrectomy, blepharoplasty, ptosis repair,
excision, incision and drainage, i&d, punctal plugs, punctal plug, plugs, plug, upper, lower, dextenza, pterygium, chalazion, foreign body removal, foreign body, epilation, injection, injections, intravitreal injection, intravitreal, biopsy, corneal""")
_DONE = r"(?:(?:, )?(?:\d+ (?:spots|shots|burns)|no complications?)|(?:was |were |is )?(?:done|performed|completed|given|placed|removed|inserted|epilated)|without complications?|(?:well )?tolerated(?: well)?|uncomplicated|today|successful|successfully|(?:and |, )(?=(?:well )?tolerated|uncomplicated))"
_OFTEN = r"(?:(?:once|twice|(?:2|3|4|two|three|four) times) (?:a|per|each) day|(?:once |twice )?daily|every day|at bedtime|at night|nightly|every (?:night|morning|evening)|in the (?:morning|evening)|while sleeping|when sleeping|(?:for )?\d+ (?:minutes|min)|[1-6] ?x ?(?:/ ?|a |per )?(?:day|daily)|often|regularly|as needed|prn|full[- ]time|outdoors|at home|when outside)"
_CARE = _some("""warm compresses, warm compress, hot compresses, cool compresses, cool compress, cold compresses, lid hygiene, eyelid hygiene, lid scrubs, eyelid scrubs, lid scrub, lid wipes, lid massage, baby shampoo, hypochlorous acid, eye shield, shield, amsler grid, amsler, areds 2, areds2, areds, areds vitamins, omega 3, omega-3, omega 3 fish oil, omega-3 fish oil, fish oil, fish oil supplements,
sunglasses, uv protection, hat, protective eyewear, polycarbonate glasses, glasses, new glasses, reading glasses, readers, bifocals, humidifier, blink breaks, blinking, screen breaks, 20-20-20 rule, hydration, artificial tears as needed, preservative-free tears as needed, preservative free tears as needed, preservative-free artificial tears as needed, preservative free artificial tears as needed,
pf tears as needed, lubricating drops as needed, tears as needed, tears prn, artificial tears prn, at prn, ats prn, at as needed, ats as needed, full time glasses, full-time glasses, glasses full time, preservative-free tears prn, pf tears prn, lubricating drops prn, omega 3s, omega-3s, omega 3 supplements, omega-3 supplements, blood sugar control, good blood sugar control, glucose control, blood pressure control, good control, smoking cessation, hand washing, handwashing, hand hygiene, leafy greens, healthy diet, head of bed elevated, sleep with head elevated, face down positioning""")
_AVOID = _some("""heavy lifting, lifting, bending, straining, strenuous activity, strenuous exercise, exercise, eye rubbing, rubbing, rub, rubbing eyes, rubbing the eye, rubbing the eyes, rubbing eye, rub the eye, rub eyes, swimming, swim, pools, hot tubs, water in the eye, cl wear, cls, asthma, heart block, copd, makeup, make-up, eye makeup, mascara, contact lens wear, contact lens, contact lenses, contacts, lens wear, driving, drive, allergens, pets, dust, smoking, smoke,
dr, npdr, dme, csme, cme, sharing towels, share towels, towels, touching the eye, touch the eye, dusty environments, wind, fans, air travel, flying, retinopathy, diabetic retinopathy, macular edema, neovascularization, holes, retinal tears, retinal tear, breaks, detachment, retinal detachment, holes or tears, surgery, surgery needed, infection, progression, complications, questions""")
_TOPIC = _some("""risks, risk, benefits, benefit, alternatives, options, treatment options, precautions, warning signs, warnings, signs, symptoms, signs and symptoms, return, retinal detachment, rd, endophthalmitis, infection, glaucoma, cataract, cataracts, macular degeneration, diabetes, dry eye, disease, diagnosis, prognosis, natural history, findings, results, test results, photos, importance, compliance, adherence, follow-up, follow up, flashes and floaters, drop technique,
drop instillation technique, side effects, surgery, cataract surgery, laser, slt, procedure, injection, injections, vision loss, driving, glasses, contact lens hygiene, hygiene, hand washing, contagious nature, smoking cessation, blood sugar control, diet, in detail, at length, the, of, with, for, patient, family, the patient, daughter, son, wife, husband, mother, again, long-term, blindness, condition, plan, treatment plan,
realistic expectations, risks of not treating, risks of steroids, bleeding, loss of vision, need for more surgery, need for additional surgery, questions, technique,
importance of using drops every day, importance of using the drops every day, importance of taking drops every day, importance of daily drops, importance of drops, angle closure, all""")
_TALKED = r"(?:discussed|reviewed|explained|stressed|emphasized|reinforced|given|provided|answered|understood|counseled|counselled|educated|advised|recommended)"

_forms = lambda *forms: [re.compile(rf"(?:{form})[ .!;]*") for form in forms]
# How things are. Only these may stand in front of an instruction in one sentence: "IOP at goal, continue latanoprost."
_STATE = _forms(
    rf"{_TEST}(?: {_EYE})?(?: today)? (?:{_STATUS}|reviewed|full)(?: {_EYE})?",
    rf"(?:iops?|pressures?|eye pressures?|intraocular pressures?)(?: {_EYE})?(?:,? {_MMHG})?(?: {_STATUS})?(?: {_EYE})?",
    rf"(?:history of |status post |s/p |stable )?{_DISEASE}(?: {_EYE})?(?: (?:after|following|post) (?:{_LASER}|cataract))?(?:,? {_STATUS})?(?: {_EYE})?(?:,? (?:monitor|will monitor|follow)(?: {_WHEN})?)?",
    rf"(?:observe |watch |monitor |follow )?{_WATCHED}(?: {_EYE})?(?:,? {_STATUS})?(?:(?:,|:| -)? (?:observe|observation|watch|no treatment needed|no treatment|no intervention)(?: {_WHEN})?)?",
    r"wound (?:is |looks )?(?:secure|closed|sealed|stable|intact)",
    rf"(?:no |mild |possible )?progression on {_TEST}(?: {_EYE})?",
    rf"{_STATUS}(?: {_EYE})?(?: after (?:{_LASER})(?: {_EYE})?)?|doing (?:well|great) {_SPAN} (?:after|post|following|s/p) {_LASER}(?: {_EYE})?|(?:doing|healing|looks?|looking|feels?|feeling|recovering)(?: (?:very|quite|much))?(?: (?:well|good|great|better|nicely|as expected))(?: after (?:{_LASER})(?: {_EYE})?)?|no changes? in vision|(?:good |excellent |fair )?(?:compliance|adherence)(?: (?:good|excellent|fair|stressed|discussed))?|(?:compliant|adherent)(?: with (?:drops|drop|medications|meds|treatment))?",
    rf"(?:status post |s/p )?{_LASER}(?: {_EYE})?(?:,? {_DONE})+(?: {_EYE})?(?:,? {_DONE})*",
)
# What is to happen. Behind one of these no instruction is understood any more: in "Return in 2 weeks and start latanoprost", "Call if red, start prednisolone" and "Consider SLT and timolol" the first half says when, whether or if at all.
_ASIDES = _forms(
    # seeing the patient again. The reason must be a test, a disease or "if worse": "Return in 1 week, wean from there" is not one
    rf"(?:return|returning|returns|rtc|rv|back|come back|follow[- ]?up|f/u|fu|recheck|re-check|reassess|re-evaluate|reevaluate|see (?:her |him |them |you |patient )?(?:back|again)|see (?:her|him|them|you|patient)|visit|appointment|next visit|next appointment)(?: (?:to (?:the )?(?:clinic|office)|visit|appointment|exam|here))*(?: with {_DOCTOR})?(?: {_TEST})?"
    rf"(?: {_WHEN})?(?: with {_DOCTOR})?(?: (?:(?:for|with|and) )?(?:an? |the )?(?:{_TEST}|{_DISEASE})(?: {_EYE})?(?:{_JOIN}(?:an? )?{_TEST}(?: {_EYE})?)*)?(?: {_WHEN})?(?: {_TROUBLED})?{_SOONER}?",
    # a test: ordered, planned, read
    rf"(?:(?:order|ordered|obtain|get|schedule|scheduled|plan|plan for|will (?:order|get|obtain|check|repeat)|check|do|perform|recommend|consider|reviewed|need|needs|send|sent|refer for) )?(?:an? |the |for )?{_TEST}(?: {_EYE})?(?:{_JOIN}{_TEST}(?: {_EYE})?)*(?: today)?(?: (?:{_STATUS}|{_READ}))?(?: {_WHEN})?(?: {_EYE})?(?: {_TROUBLED})?",
    rf"(?:post[- ]?op(?:erative)?|status post|s/p|pod)[ #]*(?:day|week|month)?[ #]*(?:\d{{1,2}}|{_N})?(?:,? s/p)?(?: {_LASER})?(?: {_EYE})?(?:,? {_STATUS})?",
    rf"{_STATUS} (?:pod|post[- ]?op(?:erative)?)[ #]*(?:day|week|month)?[ #]*\d{{1,2}}(?: {_EYE})?",
    rf"(?:will )?(?:monitor|monitoring|continue (?:to )?(?:monitor|monitoring)|reassured|reassurance|reassure patient)(?: (?:for (?:{_TROUBLE}|{_DISEASE})|closely))*(?: {_WHEN})?",
    rf"should (?:clear|heal|resolve|improve|get better)(?: (?:on its own|by itself|soon|{_WHEN}))*",
    # care that is no medicine
    rf"(?:(?:start|continue|recommend|recommended|do|use|wear|begin|add|resume|try|consider|encouraged?|with|advised|update|updated) )?(?:an? |the |with )?{_CARE}(?: {_EYE})?(?: {_OFTEN})*(?: {_EYE})?(?: for {_SPAN})?",
    rf"(?:(?:new|updated?) )?(?:glasses|spectacles?|contact lens(?:es)?)(?: (?:rx|prescription))?(?: (?:was |were )?(?:given|updated|provided|released|today|dispensed))*|(?:updated?|new|gave|release) (?:glasses|spectacle|contact lens) (?:rx|prescription)",
    rf"(?:no|avoid|do not|don't|stop|quit|denies)(?: any)? {_AVOID}(?:{_JOIN}(?:no |avoid )?{_AVOID})*(?: {_EYE})?(?: (?:for {_SPAN}|until (?:healed|seen|the next visit|next visit|cleared|resolved)))?",
    r"shake (?:the bottle |it )?well(?: before use)?|wash hands(?: (?:often|frequently|well))?|blink (?:often|more)|quit smoking|stop smoking|may (?:resume|return to) (?:normal activities|normal activity|work|school)|may sting(?: at first| a little)?|(?:it )?(?:takes|may take|can take) \d+(?: to \d+)? (?:weeks|months) to work|sleep with (?:the )?shield(?: on)?",
    # talk, letters, referrals
    rf"(?:{_TALKED}|went over|gave|talked about|counsel|educate)(?: on| about)? {_TOPIC}(?:{_JOIN}{_TOPIC})*(?: (?:today|{_TALKED}))*|{_TOPIC}(?:{_JOIN}{_TOPIC})* (?:was |were )?{_TALKED}(?: (?:today|again|with (?:the )?(?:patient|family)))*",
    r"(?:the )?(?:patient|pt|she|he|they|family|daughter|son|wife|husband)?(?: |^)?(?:understands?|understood|agrees?|agreed|voiced understanding|voices understanding|verbalized understanding|wishes to proceed|is aware|reassured|consents?|consented)(?: (?:and agrees|and understands|to|with))*(?: (?:the|this))?(?: plan)?|(?:all )?questions (?:were )?answered",
    rf"(?:patient (?:to|will|should|knows to|told to|advised to) )?(?:call|call us|call the (?:office|clinic)|phone us|come in|come back|return|go to (?:the )?(?:er|emergency room))(?: (?:immediately|right away|at once|asap|promptly|sooner))? {_TROUBLED}",
    rf"(?:refer|referred|referral|consult|consultation|letter|send (?:a )?(?:letter|note|report|records)|note|report|copy|see|refer patient)(?: (?:to|with|for))? (?:{_SERVICE}|dr\.? [a-z][a-z'-]+)(?: (?:for|regarding|about|with|re) (?:an? |the )?(?:{_DISEASE}|{_TEST}|{_LASER}|{_SERVICE}))?(?: {_EYE})?(?: {_WHEN})?",
    rf"(?:no|declines|declined|defer|deferred) {_LASER}(?: {_EYE})?(?: (?:needed|indicated|today|now|for now|at this time|at this point))*|{_LASER}(?: {_EYE})? (?:deferred|declined|not needed|not indicated|not recommended)(?: (?:today|for now|at this time|at this point))?",
    rf"(?=(?:[^,]* )?(?:precautions|warnings|warning signs)\b){_TOPIC}(?: {_TALKED})?|(?:informed |written )?consent (?:obtained|signed|given)|(?:follow |follow the )?20-20-20 rule|(?:use )?(?:a )?humidifier(?: in the bedroom| at night)?|thank you(?: for (?:the|this) referral)?|(?:may )?(?:resume|return to) (?:contact lens wear|contact lenses|contacts|work|school|activities|normal activities)(?: {_WHEN})?",
    rf"(?:work|school) note(?: (?:given|for {_SPAN}))*",
    # a laser, an injection or an operation that is over, or only thought about
    rf"(?:will )?(?:consider|discuss|discussed|may need|candidate for|offer|offered|declines|declined)(?: (?:a|an|the))? {_LASER}(?: {_EYE})?(?: (?:{_WHEN}|in (?:the )?future|if (?:the )?(?:pressures? rises?|iop rises?|progression|progresses|progressing|worse|it progresses|vision worsens|symptomatic|{_TROUBLE}|no better(?: {_WHEN})?)))?|{_LASER} if (?:no better|no improvement|not better|not improved|worse|persistent)(?: {_WHEN})?",
)
# An operation that is still to come, beside drops prescribed today: nobody knows whether they begin before it or after it
_OPERATION = re.compile(rf"(?:(?:plan|plan for|schedule|scheduled|scheduled for|proceed with|recommend|book|continue|needs|will schedule|will need|for|refer for) )?{_LASER}(?: {_EYE})?(?: (?:scheduled|planned))?(?: {_WHEN})?[ .!]*")

# An operation, and a laser. Beside drops that are used around one, every sentence about it stops the sheet unless the operation is surely over or not wanted: do they begin before it or after it?
_SURGERY = re.compile(r"\b(?:surger\w*|surgeon|surgical|proceed|phaco\w*|ceiol|ce/iol|extraction|trabeculectomy|tube shunt|vitrectomy|migs|istent|blepharoplasty|repair|excision|consent\w*|biometry|a-scan|axial|iol (?:calc\w*|master)|post[- ]?op\w*|pod)\b")
_A_LASER = re.compile(r"\b(?:slt|alt|lpi|laser|iridotomy|yag|capsulotomy|prp|photocoagulation|retinopexy|injections?)\b")
_OVER = re.compile(r"\b(?:declines?|declined|deferred?|performed|completed|tolerated|uncomplicated|stable|healing|healed|s/p|status post|after|following|doing (?:well|great)|no|not|avoid|no longer)\b|\bdone\b")
_POSTOP = re.compile(r"\b(?:pod|post[- ]?op\w*)\b")
_SOON = re.compile(rf"\b(?:next|tomorrow|today|tonight|in {_N}|this (?:week|month)|on|scheduled?|{_DAYNAME})\b")
_AROUND = {"prednisolone", "difluprednate", "loteprednol", "fluorometholone", "dexamethasone", "rimexolone", "moxifloxacin", "ofloxacin", "gatifloxacin", "ciprofloxacin", "besifloxacin", "levofloxacin", "tobramycin", "gentamicin", "polymyxin", "trimethoprim",
           "neomycin", "erythromycin", "bacitracin", "azithromycin", "ketorolac", "bromfenac", "nepafenac", "diclofenac", "flurbiprofen"}      # antibiotics, steroids, NSAIDs: for a course, and around an operation
_TEARS = re.compile(r"tears\b|\b(?:ats?|lubric\w*|refresh\w*|systane\w*|gel|ointment|genteal|blink|optive|soothe|retaine|ivizia|oasis|carboxymethyl\w*|hypromellose|propylene|polyethylene|polyvinyl|glycerin|hyaluron\w*|dextran)\b")
_HEADING = re.compile(rf"(?:next|follow[- ]?up|future)? ?(?:visit|appointment|exam)|back|{_WHEN}|later|then|if .*")      # alone on its line it is the heading of what follows
_FOR_PRESSURE = r"(?:(?:primary )?open[- ]angle )?(?:glaucoma|poag|ntg|ohtn|ocular hypertension|eye pressure|pressure|iop)"
_FOR = r"(?:dry eyes?|blepharitis|amblyopia|myopia|(?:anterior )?uveitis|iritis|(?:bacterial |allergic |viral )?conjunctivitis|(?:ocular |eye )?allergies|(?:corneal )?abrasion|cme|inflammation|infection)"
_MEDS = r"(?:(?:eye ?)?drops?|eyedrops|gtts?|meds?|medications?|medicines?|agents?|bottles)"
_KIND = r"(?:(?:the|his|her|their|your|current|present|same|existing|of|glaucoma|post-op|postop|eye|pressure|topical|prescribed) )*"
_ALL = re.compile(rf"(?:(?:cont|continue|continues|continuing|keep|stay on|remain on|maintain|refill|refilled) )(?:with |on |using )?(?:all {_KIND}{_MEDS}|all|{_KIND}(?P<n>both|two|three|four|five|[2-5])? ?{_KIND}(?:{_MEDS}|regimen|treatment|management|therapy|plan|care))(?: (?P<side>{_EYE}))?(?: (?:as before|as prescribed|as directed|unchanged|the same|as is|for now|refilled))*[ .!]*"
                  rf"|(?:{_MEDS}|regimen|treatment|management|all {_MEDS}) (?:unchanged|as before|refilled|as prescribed)[ .]*|no changes?(?: (?:to|in) (?:the )?(?:current )?(?:{_MEDS}|regimen|treatment|management|plan))?(?: (?:today|for now|made|needed))?[ .]*|(?:cont|continue|continue same|same {_MEDS})[ .]*")
_ON = re.compile(rf"(?:(?:{_TEST}|{_DISEASE})(?: {_EYE})?,? (?:{_STATUS}|{_MMHG})|{_STATUS}|{_TEST} {_MMHG},? {_STATUS}|(?:patient )?(?:tolerating|doing well|compliant))(?: {_EYE})? (?:(?:on|with) )?(?:{_KIND}(?P<n>both|two|three|four|five|[2-5]) {_KIND}{_MEDS}|{_KIND}(?:{_MEDS}|regimen|treatment|therapy)|(?P<drugs><\d+>(?:{_BOTH}<\d+>)*))(?: well)?[ .]*")
_BEGINS = r"start|starting|started|begin|add|prescribe|prescribed|rx"
_GOES_ON = r"cont|continue|continues|continuing|keep|keep using|keep on|stay on|remain on|maintain|refill|refilled|use|using|take|resume|restart|try"
_MOVES = r"increase|increased|decrease|decreased|reduce|reduced|cut|change|changed|taper"
_ENDS = r"stop|stopped|discontinue|discontinued|d/c|dc|finish"
_DO = re.compile(rf"(?:(?P<begin>{_BEGINS})|(?P<on>{_GOES_ON})|(?P<move>{_MOVES})|(?P<end>{_ENDS})|(?P<swap>(?:switch|change|changed|switched) to))? ?(?:with |using )?(?:the |his |her |your |on )?(?P<drugs><\d+>(?:{_BOTH}(?:the )?<\d+>)*)(?P<rest>.*)")
_MORE = re.compile(rf"(?P<rest>(?=.*\b{_EYE}\b).+)")
_LEAD = re.compile(r"^(?:\(?\d{1,2}[.)]\s+|[-*\u2022]+\s*|#\s*|plans?\s*[:,-]\s*|(?:plan is to|we will|i will|we'll|i'll|will|please|also|and|ok|okay|patient (?:will|to|should)|pt (?:will|to|should)|she (?:will|should)|he (?:will|should)|they (?:will|should)|we|i|a/p:)\s+)+")
_CUT = re.compile(r"\s*[;,:]\s*(?:and |also )*|\s+and (?:also )?|\s+[-\u2013]+\s+|\.\s+")
_FORMS = re.compile(r"\s*\b(?:ophthalmic |eye )?(ointment|oint|ung|gel|drops?|solution|suspension|emulsion)\b")
_STRENGTH = re.compile(r"\s*(\d*\.?\d+)\s?%")
_INJECTED = {"aflibercept", "bevacizumab", "ranibizumab", "faricimab", "brolucizumab", "pegcetacoplan", "avacincaptad"}
_INJECTION = re.compile(rf"(?:(?:continue|plan|consider|schedule|repeat|monthly|next) )?(?:intravitreal |monthly )*(?P<drugs><\d+>)(?: (?:injections?|intravitreal(?:ly)?|#\d+|number \d+|{_DONE}|{_EYE}|{_WHEN}|as scheduled))*[ .]*")


# An assessment is not written in forms: it names diseases. It says nothing about drops only if every word is one of the official list of eye diseases or of these, and none is a word of time, amount or treatment ("Left is fine without.", "Mornings only", "peel back one agent").
_MORE_WORDS = set("""glaucoma poag ntg pacg pxf pxg pds ohtn oht coag cataracts nsc psc ns cs csme dme cme mgd dry des amd armd erm pvd npdr pdr bdr dr crvo brvo crao brao csr vmt rd rrd pco pciol iol pseudophakic phakic aphakic keratoconus hzo hsv vzv gca mild moderate severe early advanced stage
iop iops pressure pressures vision va bcva cct cdr c/d cup cupping disc discs nerve nerves rnfl gcc oct hvf vf field fields angle angles open narrow thin thinning edema fluid drusen scar scarring defect defects cell cells flare hemorrhage hemorrhages heme tear tears nevus guttae dystrophy
is are was the a an and or of with in at goal target stable controlled well-controlled well uncontrolled quiet improved improving improvement resolved resolving healed healing worse worsening progressing progression progressive visually significant symptomatic asymptomatic good excellent normal likely possible probable
suspect suspected suspects risk high low hx s/p status post phaco ce/iol ceiol slt lpi yag prp ppv trabeculectomy tube shunt surgery right left eye eyes od os ou bilateral unilateral recent new old chronic acute recurrent type diabetes diabetic mellitus more than active healthy exam suspicious lesion lesions basal""".split())
_TELLS = set("""hypotony responder excess perforation acetate both each to from out break each acting active affected after aftercare agents agonist all alternating also analogues apply artificial aspirin being by can change changes classified combined complete completed condition conditions current day decreased delayed different discomfort double drainage drug drugs during effect elsewhere encounter except failed failure
fitting follow following for fully hormone if increased induced inhaled initial injectable insulin intermittent light long management medical minor mild- need night not off on one only other part partial partially parts poisoning position procedure prolonged provided receptor regular releasing replacement requiring rejection round routine same screening selection selective
should simple simultaneous single site spot steroid steroids glucocorticoids still storage subsequent surveillance swimming synthetic than that therapy these they third those toxic treated treatment triggered underdosing up use usa vitamin water who without testing test""".split())


@functools.cache
def _disease_words() -> frozenset:
    return frozenset(set(re.findall(r"[a-z]{3,}", (coding.DIR / "icd10cm-2026-eye.tsv").read_text(encoding="utf-8").lower())) - _TELLS | _MORE_WORDS)


def names_diseases(sentence: str) -> bool:
    """Does this sentence of an assessment hold nothing but the names of diseases and how they are?"""
    words = re.findall(r"[^\s,.;:()]+(?:\.\d+)?", re.sub(r"^\W*\d{1,2}[.)]\s+|\btype [12]\b|[<>=]|\bboth eyes\b|\b(?:due|secondary) to (?=[a-z]{4})(?!both|each)|\brule out\b", " ", sentence.lower()))
    return all(w in _disease_words() or all(x in _disease_words() for x in w.split("-")) or re.fullmatch(r"[1-4]\+|[1-5]\d|20/\d{2,3}|0?\.\d{1,2}|[a-z]\d\d[\w.]*|[#-]", w) for w in words)


_LATER = "later"      # the clause in front was one of _ASIDES


class Plan:
    """The lines of the list, to compare a plan with. `lines`: [{"name", "eye" (in words), "how", "drugs" (ingredients), "on" (still used), "new" (prescribed today), "changed" (today)}]. `old`: the sentences are those of an earlier visit: what they say of a
    medicine that is no line any more is over, and "both drops" counted others."""

    def __init__(self, lines: list[dict], old: bool = False):
        self.lines, self.old = [{**m, "steps": drop_schedule.read(m["how"], m["eye"]) if m["on"] else None, "words": re.findall(r"[a-z0-9.']+", _STRENGTH.sub(" ", m["name"].lower()))} for m in lines], old
        self.restated = set()                                                # lines whose directions were said again in full
        self.names = {" ".join(m["words"]): m["drugs"] for m in self.lines}

    def understands(self, sentence: str, first: bool = False) -> bool:
        """`first`: it opens the plan. `sentence` with the doctors' shorthand written out (summary.plain)."""
        text = re.sub(r"\s+", " ", sentence.lower().replace("\u2019", "'")).strip()
        if len(text) > 400:
            return False
        heading = text.rstrip().endswith((":", "-"))
        text = _LEAD.sub("", text).strip(" .!;:-")
        self.said, self.first, self.text, self.sides = [], first, text, set()
        text = self._with_drugs(text)
        if not self.old and "<" not in text and re.search(r"\b(?:suspects?|ohtn|ocular hypertension|hypertensive)\b.*\b(?:monitor\w*|follow|watch)\b", text):
            return False                                                     # "Ocular hypertension, monitor.": with the drops, or instead of them?
        cuts = [(0, 0)] + [(m.start(), m.end()) for m in _CUT.finditer(text)] + [(len(text), len(text))]
        if len(cuts) > 40:
            return False
        seen = {}
        def from_(i, before):
            """Everything from cut i on, as whole clauses, the longest first. `before`: the medicine of the clause in front, for "four times a day right eye and twice a day left eye"."""
            if i == len(cuts) - 1:
                return not (heading and before == _LATER)
            if (i, before) not in seen:
                seen[i, before] = any((got := self._clause(_LEAD.sub("", text[cuts[i][1]:cuts[j][0]].strip()), before)) is not None and from_(j, got) for j in range(len(cuts) - 1, i, -1))
            return seen[i, before]
        return not re.sub(r"^\d{1,2}[.)]?$", "", text) or not _HEADING.fullmatch(text) and from_(0, None)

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
                            form, end = "ointment" if m[1] in ("oint", "ung") else m[1], m.end()
                    out.append(text[at:start] + f"<{len(self.said)}>")
                    self.said.append((frozenset(drugs), strength, form, flat))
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
        if before == _LATER and ("<" in x or not self._aside(x)) and not re.match(r"(?:cont|continue|keep|stay on|remain on|no changes?|same)\b", x):
            return None                                                      # only what goes on anyway may stand here: "Return in 4 months, continue latanoprost"
        drops = sum(m["on"] for m in self.lines)
        if (m := _ALL.fullmatch(x)) or (m := _ON.fullmatch(x)):
            if m.re is _ALL and any(l["changed"] or l["new"] and not self.old and re.match(r"(?:no|same)\b|.*\bunchanged\b", x) for l in self.lines):       # "Same drops", and one of them is new today: the plan or the prescription is wrong
                return None
            if said := m.groupdict().get("drugs"):                           # "at goal on latanoprost", and there are two: is the other one over?
                meant = {self._key(d) for d in re.findall(r"\d+", said)}
                stood = {m["drugs"] for m in self.lines if m["on"] and not m["new"]}
                return "" if self.old or meant <= {m["drugs"] for m in self.lines if m["on"]} and stood <= meant else None
            if m.re is _ALL and not self.old and (re.search(r"\b(?:drop|med|medication|medicine|agent)\b", x) and drops > 1 or m["side"] and any(l["on"] and l["eye"] != drop_schedule._SIDES.get(re.sub(r"^(?:(?:in|of|on|to|for) )?(?:the |her |his )?", "", m["side"]), "both eyes") for l in self.lines)):
                return None                                                  # "his drop", and there are two; "in the right eye", and one is for both
            return "" if not m["n"] or self.old or _COUNT[m["n"]] == drops else None
        if "<" not in x:
            if kind := self._aside(x):
                self.sides |= {drop_schedule._SIDES[m[1]] for m in re.finditer(r"\b((?:right|left|both|each) eyes?|o[dsu])\b", x) if m[1] in drop_schedule._SIDES}
                return "" if kind == "state" and before != _LATER else _LATER
            # "and twice a day left eye". An eye alone is not understood: "Stop prednisolone right eye and left eye."
            return before if before and before != _LATER and (m := _MORE.fullmatch(x)) and drop_schedule.read(m["rest"], None) and self._instruction(before, m["rest"], "on") else None
        if (m := _INJECTION.fullmatch(x)) and self._key(re.search(r"\d+", m["drugs"])[0]) <= _INJECTED:
            return _LATER
        if not (m := _DO.fullmatch(x)):
            return None
        if before is not None and not (m["begin"] or m["on"] or m["move"] or m["end"] or m["swap"]) and drop_schedule.read(m["rest"].strip(" ,:"), None) is None:
            return None                                                      # "Stop Vigamox and Acular": the second one has no verb of its own
        if self.sides and not self.old and not re.search(rf"\b{_EYE}\b", m["rest"]):      # "IOP 28 right eye, add timolol", and the line says left eye
            named = {m["eye"] for d in re.findall(r"\d+", m["drugs"]) for m in self.lines if m["on"] and m["drugs"] == self._key(d)}
            both = {"right eye", "left eye"}
            wide = lambda sides: both if "both eyes" in sides else set(sides)
            if not (wide(named) <= wide(self.sides) or m["on"] and wide(named) & wide(self.sides)):
                return None
        verb = next((k for k in ("begin", "on", "move", "end", "swap") if m[k]), "on")
        if before == _LATER and not self.old and any(l["new"] and l["drugs"] == self._key(d) for d in re.findall(r"\d+", m["drugs"]) for l in self.lines):
            return None
        return (m["drugs"] if before != _LATER else before) if self._instruction(m["drugs"], m["rest"], verb) else None

    def _aside(self, x: str) -> str | None:
        if _TEARS.search(x) and any(m["on"] and _TEARS.search(m["name"].lower()) for m in self.lines):
            return None                                                      # "Tears as needed.", and the line says four times a day
        if self._operation_ahead(x) or self._course_over(x):
            return None
        if any(form.fullmatch(x) for form in _STATE):
            return "state"
        return "aside" if any(form.fullmatch(x) for form in _ASIDES) or _OPERATION.fullmatch(x) else None

    def _operation_ahead(self, x: str) -> bool:
        """Do the drops begin before it or after it? Asked for a drop prescribed today, and for antibiotics, steroids and NSAIDs always."""
        if self.old or not any(m["on"] and (m["new"] or m["drugs"] & _AROUND) for m in self.lines):
            return False
        if _SURGERY.search(x):
            return not (_OVER.search(x) or self.first and _POSTOP.search(x) and re.search(r"\d", x))      # "Post-op day 1." opens the plan of that day; further on, or in the box for the next visit, it is still to come
        return bool(_A_LASER.search(x) and _SOON.search(x) and not _OVER.search(x))

    def _course_over(self, x: str) -> bool:
        """"Iritis resolved.", and the steroid is still on the list: is it over, too?"""
        if not self.old and re.search(r"\bhypertension (?:\w+ )?resolved\b", x):
            return True
        return not self.old and bool(re.search(r"(?<!until )(?<!when )(?<!once )(?<!if )(?<!not )\b(?:resolved|healed|inactive)\b", x)) and any(m["on"] and m["drugs"] & _AROUND for m in self.lines)

    def assesses(self, sentence: str) -> bool:
        """The same question about a sentence of the assessment, which may also be a mere list of diseases."""
        x = sentence.lower()
        return names_diseases(sentence) and not self._operation_ahead(x) and not self._course_over(x) or self.understands(sentence)

    def _key(self, number: str) -> frozenset:
        return self.said[int(number)][0]

    def _instruction(self, drugs: str, rest: str, verb: str) -> bool:
        return all(self._one(*self.said[int(d)], rest.strip(" ,:"), verb) for d in re.findall(r"\d+", drugs))

    def _one(self, drugs, strength, form, name, rest, verb) -> bool:
        """Do the lines say exactly this?"""
        # what it is for, only with directions beside it or for the pressure: "for flare", "for recurrent erosion" may be "when it comes back"
        rest = re.sub(rf"(?: |^)for (?:the |her |his )?{_FOR_PRESSURE}$|(?<=.) for (?:the |her |his )?{_FOR}$| ?\brefilled$", "", rest).strip()
        if verb in ("end", "begin"):
            rest = re.sub(r"(?: |^)(?:today|now)$", "", rest)
        mine = [m for m in self.lines if m["drugs"] == drugs and self._fits(m, strength, form) and self._same_bottle(m, name)]
        if not mine and any(m["drugs"] & drugs for m in self.lines):         # "timolol", and the list has Cosopt; another strength; another brand
            return False
        side = next((drop_schedule._SIDES.get(m["side"]) for kind, rx in drop_schedule._TOKENS if kind == "eye" and (m := rx.fullmatch(rest))), None)
        if verb == "end":
            if rest and not side:
                return False
            left = [m for m in mine if m["on"] and (not side or self._meet(side, m["eye"]))]
            return not left and (self.old or any(not m["on"] for m in mine))
        mine = [m for m in mine if m["on"]]
        if not mine:
            return self.old and (not rest or bool(side) or drop_schedule.read(re.sub(r"^to ", "", rest), None) is not None)
        if verb == "swap" and not self.old and (not any(not m["on"] for m in self.lines) or any(m["on"] and not m["new"] for m in self.lines)):
            return False                                                     # "Switch to Durezol", and nothing was stopped for it, or nobody knows which one of several
        if side:
            other = [m for m in self.lines if m["on"] and m["drugs"] == drugs and m["eye"] != side]      # "Continue timolol right eye.", and there is a line for the left eye: is that one over?
            return verb != "move" and any(m["eye"] == side for m in mine) and (self.old or not other or all(re.search({"right eye": r"\bright|\bod\b", "left eye": r"\bleft|\bos\b"}.get(m["eye"], "$^"), self.text) for m in other))
        if (not rest or re.fullmatch(r"(?:as before|unchanged|the same|for now|as is)", rest)) and verb == "on" and any(m["changed"] for m in mine):
            return False                                                     # "Continue timolol unchanged", and it was changed today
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
        self.restated |= {(m["name"], m["eye"]) for (m, _), ok in zip(says, same) if ok}
        return any(same) if names_eye else all(same)

    @staticmethod
    def _meet(side, eye):
        return side == eye or "both eyes" in (side, eye) or not eye

    @staticmethod
    def _same_bottle(m, name: str) -> bool:
        """"Start Pataday", and the list has olopatadine 0.1% twice a day: another bottle with other directions. A brand counts for the line only when it stands in its name, or when there is only one product of that substance."""
        spoken = set(name.split())
        generic = {w for d in m["drugs"] for w in re.findall(r"[a-z]+", d)} | {"acetate", "maleate", "pred", "artificial", "tears", "sodium", "phosphate"}
        return spoken <= generic or spoken <= set(m["words"]) or name in med_list._SAME_PRODUCT or name == "pred forte" and "mild" not in m["words"]

    @staticmethod
    def _fits(m, strength, form) -> bool:
        has = [float(x) for x in re.findall(r"(\d*\.?\d+)\s?%", m["name"])]
        return (strength is None or strength in has) and (form not in ("ointment", "gel") or form in m["name"].lower())


def _same(a, b) -> bool:
    """The same steps; "daily" is "once a day", 7 days are 1 week."""
    weeks = lambda when: when and re.sub(r"\b(7|14|21|28) days", lambda m: f"{int(m[1]) // 7} week{'s' if m[1] != '7' else ''}", when)
    def flat(steps):
        return [(weeks(s["when"]), tuple(s["times"]) if s["times"] is not None else re.sub(r"^(?:daily|every day|(?:1|one) time (?:a|per|each) day|once (?:daily|per day|each day))$", "once a day", s["how"])) for s in steps]
    return a is not None and b is not None and flat(a) == flat(b)
