# LongCat-Flash-Lite-Sparse NCE

[Model on Hugging Face](https://huggingface.co/SayaGugu/LongCat-Flash-Lite-Sparse-NCE) · [Training parameters](training.json) · [Inference guide](../../INFERENCE.md)

This is the LongCat checkpoint from *Editing as Language*, at step 7,034. The agent learns when to update its working context and how to continue from the resulting state.

## Download

Use the [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/en/guides/cli) from the repository root. The 26 safetensors shards occupy about 138.3 GB.

```bash
python3 -m pip install huggingface_hub
hf download SayaGugu/LongCat-Flash-Lite-Sparse-NCE --local-dir weights/longcat-nce
python3 models/longcat/verify.py weights/longcat-nce
```

The offline verifier checks the SHA-256 manifest, tensor names, shapes, byte ranges and NCE token IDs. To build training labels with the tokenizer alone, download a single file.

```bash
hf download SayaGugu/LongCat-Flash-Lite-Sparse-NCE tokenizer.json --local-dir build/tokenizer
python3 models/longcat/verify.py build/tokenizer --tokenizer-only
```

## Training recipe

We start from instruction-tuned [LongCat-Flash-Lite-Sparse](https://huggingface.co/meituan-longcat/LongCat-Flash-Lite-Sparse) and fine-tune all parameters on NCE segments for three epochs. The model has 69B parameters with 3B active per token. Two GLM 5.3 teachers provide the supervision. [One hundred paired sessions](../../docs/data/annotations/) illustrate the method.

| Parameter | Value |
| --- | --- |
| Optimizer steps | 7,034 |
| Packed sequence length | 262,144 tokens |
| Global batch size | 32 packed sequences |
| Precision | BF16 |
| Optimizer | Muon, momentum 0.95, 5 Newton–Schulz steps |
| AdamW parameter group | β₁ 0.9, β₂ 0.95, ε 1e-16 |
| Peak learning rate | 1e-5 for both groups |
| Schedule | 3% warmup, cosine decay to zero |
| Weight decay | 0.01 |
| Gradient clipping | Global norm 1.0 |

The checkpoint follows the public model’s 26-shard layout and 11,220 tensor names. It keeps the 131,072-entry vocabulary and the original BPE merges. ID 55 opens a tool observation. IDs 56–61 encode `<ctx>`, `</ctx>`, `<op_drop>`, `<op_rewrite>`, `<op_append>` and `<m_ro>`. IDs 62–93 encode the high address digit and 94–125 the low digit.

See [the annotation guide](../../ANNOTATION.md) for loss masks and the context that opens each training segment. The [base model license](LICENSE) and [NCE license](../../LICENSE) are MIT.
