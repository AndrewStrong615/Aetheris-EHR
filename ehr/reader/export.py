"""The trained reading model as the browser needs it: ONNX, 8-bit numbers, about 125 MB. Its own Python environment, because these packages want an older transformers than train.py:

  pip install "optimum-onnx[onnxruntime]" sentencepiece
  python export.py out/ reader-1/        then: sha256 of every file into web/reader_files.mjs, the size into web/lib/assistant/readerModel.ts"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import onnx
from onnxruntime.quantization import QuantType, quantize_dynamic


def nodes(graph):
    """All steps of the model, also those inside its "if"."""
    for n in graph.node:
        yield n
        for a in n.attribute:
            if a.g.node:
                yield from nodes(a.g)


src, out = Path(sys.argv[1]), Path(sys.argv[2])
with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as model:
    # the older transformers of this environment reads "tie_word_embeddings" as "throw the trained output layer away": the model then writes nonsense. train.py's newer one means something else by it
    shutil.copytree(src, model, dirs_exist_ok=True)
    config = json.loads((Path(model) / "config.json").read_text()); config["tie_word_embeddings"] = config.get("scale_decoder_outputs", False); (Path(model) / "config.json").write_text(json.dumps(config))
    subprocess.run([str(Path(sys.executable).parent / "optimum-cli"), "export", "onnx", "--model", model, "--task", "text2text-generation-with-past", t], check=True)
    (out / "onnx").mkdir(parents=True, exist_ok=True)
    for f in ("encoder_model", "decoder_model_merged"):
        # the last layer of every block ("wo") stays as it is: in 8 bits this kind of model wrote something else for one sentence in three
        keep = [n.name for n in nodes(onnx.load(f"{t}/{f}.onnx").graph) if n.op_type == "MatMul" and "/wo/" in n.name]
        quantize_dynamic(f"{t}/{f}.onnx", str(out / "onnx" / f"{f}_quantized.onnx"), weight_type=QuantType.QInt8, per_channel=True, nodes_to_exclude=keep, extra_options={"EnableSubgraph": True, "MatMulConstBOnly": True})
    for f in ("config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json"):
        shutil.copy((src if f.startswith("tok") else Path(t)) / f, out / f)      # the tokenizer as it was trained with
for f in sorted(p for p in out.rglob("*") if p.is_file()):
    print(f'  "{f.relative_to(out)}": "{hashlib.sha256(f.read_bytes()).hexdigest()}",   // {f.stat().st_size}')
