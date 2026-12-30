"""Teaches the small reading model: google/flan-t5-small (Apache 2.0, 77 million numbers) with the sentences of sentences.py. A computer without a graphics card is enough (4 cores: about two hours).

  python train.py data.jsonl flan-t5-small/ out/        (EPOCHS=3, LR=6e-4, BATCH=64, THREADS=4)"""
import json
import math
import os
import random
import sys
import time

import torch
from transformers import AutoTokenizer, T5ForConditionalGeneration

data, base, out = sys.argv[1:4]
EPOCHS, LR, BATCH = float(os.environ.get("EPOCHS", 3)), float(os.environ.get("LR", 6e-4)), int(os.environ.get("BATCH", 64))
torch.set_num_threads(int(os.environ.get("THREADS", 4))); torch.manual_seed(0); random.seed(0)
tok, model = AutoTokenizer.from_pretrained(base), T5ForConditionalGeneration.from_pretrained(base)
model.train(); model.config.dropout_rate = 0.05
rows = [json.loads(x) for x in open(data)]
enc = [(tok(a).input_ids[:96], tok(text_target=b).input_ids[:64]) for a, b in rows]
steps = int(len(enc) / BATCH * EPOCHS); opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=0.01)
sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1, (s + 1) / 100) * max(0.02, 0.5 * (1 + math.cos(math.pi * min(1, s / steps)))))


def batches():
    while True:
        order = list(range(len(enc))); random.shuffle(order)
        for i in range(0, len(order), BATCH * 50):      # sentences of one length together: little is filled up
            block = sorted(order[i:i + BATCH * 50], key=lambda k: len(enc[k][0]) + 2 * len(enc[k][1])); cut = [block[j:j + BATCH] for j in range(0, len(block), BATCH)]; random.shuffle(cut); yield from cut


def pad(x, fill):
    n = max(map(len, x)); return torch.tensor([y + [fill] * (n - len(y)) for y in x])


t0, mean, feed = time.time(), 0.0, batches()
for s in range(steps):
    b = next(feed); ids = pad([enc[k][0] for k in b], 0); loss = model(input_ids=ids, attention_mask=(ids != 0).long(), labels=pad([enc[k][1] for k in b], -100)).loss
    loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0); opt.step(); sched.step(); opt.zero_grad(set_to_none=True); mean += (loss.item() - mean) / min(s + 1, 50)
    if s % 25 == 24 or s == 4: print(f"{s + 1}/{steps} loss {mean:.4f}, {(time.time() - t0) / (s + 1):.2f} s each, {(steps - s) * (time.time() - t0) / (s + 1) / 60:.0f} min left", flush=True)
    if s % 500 == 499: model.save_pretrained(out)
model.save_pretrained(out); tok.save_pretrained(out)
