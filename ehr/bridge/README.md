# Pictures from the eye machines, by themselves

**Made-up patients only.** Connecting a real machine or a clinic's network is a decision of its own; until then `connect_machines` refuses in production and the machine routes answer 404 there. Never tried with a real machine.

```
eye machine  --DICOM, inside the clinic-->  bridge.py  --https-->  EHR (/machine/pictures, /machine/worklist)
```

The machine asks who is here and shows the list; the technician picks the patient there instead of typing the name. Its pictures go back the same way. `bridge.py` decides nothing, keeps nothing and prints no names. The EHR (`backend/app/machine_pictures.py`) puts a picture on a visit by itself only when patient, day, visit, eye and kind are all certain. Everything else waits: one line on that patient's row of the patient list and beside their scans, one button ("Look").

## Try it with the made-up machine

```
cd ehr/backend && python -m app.connect_machines new "Eye Clinic" "Testing room" ../bridge/machine.key   # needs OWNER_DATABASE_URL
cd ../bridge && pip install -r requirements.txt && cp bridge.example.json bridge.json && python bridge.py bridge.json
python fake_machine.py                                 # who is here?
python fake_machine.py --patient "Beispiel"            # that patient's whole set of pictures
python fake_machine.py --typed "Smith^Jon" 19570314    # a name somebody typed: waits for a person
```

`machine.key` and `bridge.json` are not in git. A key is switched off with `python -m app.connect_machines off <id>` (`list` shows them).

## Before a real machine

- The clinic's yes, a test with the vendor, and made-up patients typed into the machine first: what real machines write into their files is known from the standard only.
- DICOM has no password and no encryption. The bridge listens on one address inside the clinic and answers only the machines that stand in `bridge.json`, by name AND address. Put the machines and the bridge into a network of their own.
- `makes: fundus_photo` in `bridge.json` says that a file without a word about what it shows is a photo of the retina. Set it only for a camera that cannot photograph the front of the eye.
- Nobody is told when a machine or the bridge has gone silent.
