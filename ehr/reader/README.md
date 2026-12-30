# The small reading model ("reader-1")

What the assistant uses, on the device itself, to understand free wording: "could you squeeze Nora in on Friday around 3" becomes "book Nora on Friday at 3", one line in the assistant's own
wording. It says nothing else: no answers, no advice, nothing about a record. Every line is checked against what was said (`web/lib/assistant/reader.ts`) before anything happens.

It is `google/flan-t5-small` (Apache 2.0), taught with sentences that `sentences.py` makes up. No sentence of a real person or patient is in it.

```
pip install torch transformers sentencepiece
python sentences.py 40000 > train.jsonl      # ["what was said", "the line it means"]
python train.py train.jsonl flan-t5-small/ out/      # the base model from huggingface.co/google/flan-t5-small; one to two hours on 4 processor cores
python export.py out/ reader-1/              # its own Python environment, see there: ONNX with 8-bit numbers
```

A new wording the assistant should understand: a template in `sentences.py`, a pair in `web/e2e/reader_unit.mjs` (both what must go through and what must not), train again. A new model needs a
new name (`reader-2`): browsers keep the old files. The files lie in `reader-1/` here (123 MB; replace the folder, do not add a second one: every version stays in git's history); their fingerprints go into `web/reader_files.mjs`, their size into `web/lib/assistant/readerModel.ts`.
A better model never makes the check looser: the check is what keeps a made-up name, eye or number out, not the model.
