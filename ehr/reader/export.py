"""The trained reading model as the browser needs it: ONNX, 8-bit numbers, about 95 MB. Its own Python environment, because these packages want an older transformers than train.py:

  pip install "optimum-onnx[onnxruntime]" sentencepiece
  python export.py out/ reader-1/        then: sha256 of every file into web/reader_files.mjs, the size into web/lib/assistant/readerModel.ts"""
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from onnxruntime.quantization import QuantType, quantize_dynamic

src, out = Path(sys.argv[1]), Path(sys.argv[2])
with tempfile.TemporaryDirectory() as t:
    subprocess.run([str(Path(sys.executable).parent / "optimum-cli"), "export", "onnx", "--model", str(src), "--task", "text2text-generation-with-past", t], check=True)
    (out / "onnx").mkdir(parents=True, exist_ok=True)
    for f in ("encoder_model", "decoder_model_merged"):
        quantize_dynamic(f"{t}/{f}.onnx", str(out / "onnx" / f"{f}_quantized.onnx"), weight_type=QuantType.QInt8, per_channel=True, reduce_range=True, extra_options={"EnableSubgraph": True, "MatMulConstBOnly": True})
    for f in ("config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json"):
        shutil.copy(f"{t}/{f}", out / f)
for f in sorted(p for p in out.rglob("*") if p.is_file()):
    print(f'  "{f.relative_to(out)}": "{hashlib.sha256(f.read_bytes()).hexdigest()}",   // {f.stat().st_size}')
