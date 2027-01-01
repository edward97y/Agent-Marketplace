# Whisper Arabic speech-to-text: test-set report

Date: 2026-12-29, updated 2027-01-01 with the training fix and the retrained adapters. Branch: `feat/whisper-full-test-set-report`.

WER (word error rate) is the share of words the model got wrong: lower is better. As a rough guide, under 20% is usable, 20–40% is weak, and over 40% is hard to use. WER can go over 100% when the model writes more words than were spoken. All WER and CER numbers below use `normalize_arabic`, the same text normalization as the training notebook.

## Summary

- **The training notebook had a bug, now fixed.** The label collator hid the end-of-text token from the loss, so the adapters never learned when to stop. After the fix, both model sizes were retrained for 1 epoch (see "The training bug and the fix").
- **The fixed whisper-small adapter `35d71104` is the best model on Common Voice**: 30.65% WER, against 42.75% for plain whisper-small and 449.84% for the old broken adapter. On Common Voice sentences never read in training it gets 32.3% against 44.7%, so the gain is real and not memorized text.
- **Repeated output is gone.** The old small adapters looped on 30–32% of Common Voice clips. Both fixed adapters loop on 0%.
- **Outside Common Voice, plain whisper-small is still best.** On FLEURS the fixed adapter gets 32.1% against 28.2% for zero-shot whisper-small. On Casablanca (Egyptian dialect) it gets 76.9%: better than the plain Hugging Face model (86.7%), but worse than zero-shot whisper-small (71.9%).
- **The fixed tiny adapter `50842d41` beats both old tiny adapters on every dataset** (Common Voice 65.8% against 71.4–76.1%), but the tiny model is still not usable.
- **No training data was tested.** All 3 datasets use only their `test` split. The Common Voice test clips share 0 clips and 0 speakers with the `train` and `dev` splits the adapters were trained and validated on.
- **Egyptian dialect is bad for every model.** The best Casablanca WER is 72%, so the voice agent will often mishear Egyptian customers.

## What was tested

| Dataset | Source | Arabic variety | Test clips scored | Audio |
|---|---|---|---|---|
| FLEURS `ar_eg` | `google/fleurs` | Egyptian-accented MSA, read speech | 428 (all) | 1.30 h |
| Casablanca `Egypt` | `UBC-NLP/Casablanca` | Egyptian dialect, spontaneous speech | 825 of 846 (21 have no text left after normalization) | 0.99 h |
| Common Voice 15 `ar` | `fsicoli/common_voice_15_0` | MSA, read speech | 2,000 of 10,474 (random sample, seed 42) | 2.42 h |

- Only the `test` split of each dataset was downloaded for testing (`whisper/src/datasets-download.ipynb`). For Common Voice, only `transcript/ar/test.tsv` and `audio/ar/test/ar_test_0.tar` were downloaded; every row has `locale = ar`.
- The 2,000 Common Voice clips are the same for every model (`SAMPLE_SIZES` + `SEED = 42` in both test notebooks).
- 10 models, in 3 groups:
  - **zero-shot (openai-whisper)**: openai-whisper `transcribe`, greedy with temperature fallback (it retries a clip when the output looks repetitive), on whisper-tiny and whisper-small.
  - **base (hf generate)**: the Hugging Face model with no adapter, greedy `generate` (`max_length=225`), exactly like the LoRA runs.
  - **lora (hf generate)**: base model + each LoRA adapter in `whisper/runs/`: the 4 old adapters trained on Kaggle before the fix, and the 2 adapters retrained on 2027-01-01 after the fix.
- Hardware: RTX 3070 Laptop GPU (8 GB), fp16.

## No training data in the test

The training notebook (`whisper-training.ipynb`) trains on Common Voice 15 Arabic `train` (28,406 clips) and picks the best checkpoint on `dev` (10,362 clips). It loads `test` (10,474 clips) but never uses it. FLEURS and Casablanca were not used in training.

The `train.tsv` and `dev.tsv` transcripts were downloaded from the same Hugging Face copy and compared with the local test set:

| Check | Result |
|---|---|
| Split sizes vs. the training run configs (`whisper/runs/*/config/dataset_config.json`) | identical: 28,406 / 10,362 / 10,474, so it is the same release and split |
| Test clips that are also in train or dev | **0** |
| Test speakers that are also in train or dev | **0** (959 test speakers) |
| Test clips whose *sentence* was also read in train | 1,573 of 10,474 (15%), by other speakers; many are Quran verses |
| FLEURS / Casablanca test sentences that are in Common Voice train or dev | 0 / 1 |

The shared sentences are not training clips, but a model trained on them may have memorized the text. The section "sentences seen vs. not seen in training" shows the effect.

## The training bug and the fix

**The bug.** In Whisper the padding token and the end-of-text token are the same ID (50257). The collator (`WhisperDataCollator` in `whisper-training.ipynb`) did `labels[labels == pad_token_id] = -100`. That also removed the end-of-text token at the end of every label from the loss, so the model was never taught when to stop. The labels also kept the `<|startoftranscript|>` token the tokenizer adds at the start, although the model adds it again itself, so the decoder saw it twice.

**What it caused.** The old small adapters usually transcribed the sentence nearly right, then repeated it until the 225-token limit. On Common Voice, 29.8% (`e816bf9d`) and 32.1% (`9eb99493`) of their outputs looped, and they wrote 5.1–5.2 times as many words as were spoken. They already scored 411% WER on `dev` during training. Example (`9eb99493`):
  - reference: `أَحَبُّ نظريّة علمية إليّ هي أن حلقات زحل مكونة بالكامل من الأمتعة المفقودة.`
  - output: `احب نظرية علمية الي هي ان حلقت زحى المكونا بالكامل من الامتع المفقودة احب نظرية علمية الي هي ان حلقت زحى المكونا بالكامل من الامتع المفقودة احب نظرية …`

**The fix** (commit `669edcd`). Mask only real padding, using the attention mask, and drop the leading start token:

```python
labels = labels_batch["input_ids"].masked_fill(labels_batch["attention_mask"].ne(1), -100)

if (labels[:, 0] == self.decoder_start_token_id).all():
    labels = labels[:, 1:]
```

`decoder_start_token_id` is the ID of `<|startoftranscript|>` (50258). Checked on real tokens: the end-of-text token now stays in the loss and the start token appears once. The same commit also points `test.tsv` at the right audio folder (`ar_test/ar_test_0` instead of `ar_dev/ar_dev_0`); that split is never used in training.

**Retraining.** Both sizes were retrained for 1 epoch, to compare with the old 1-epoch adapters (`e816bf9d` small, `e35c782d` tiny):

| | small `35d71104` | tiny `50842d41` |
|---|---|---|
| Training clips | 28,406 (all of Common Voice `train`) | same |
| Steps | 888 (effective batch 32) | 888 |
| Training time on the RTX 3070 | 38 min | 12 min (part of it shared the GPU with the small run) |
| Validation WER at the end of the epoch | **26.7%** (old small adapters: 411%) | **65.3%** (old tiny `28fe1786` after its first epoch: 76.6%) |

## Results

WER % (lower is better). The two rows marked "fixed" are the retrained adapters:

| Model | FLEURS | Casablanca | Common Voice |
|---|---|---|---|
| zero-shot whisper-small | **28.25** | **71.91** | 40.83 |
| base whisper-small | 28.40 | 86.70 | 42.75 |
| LoRA small `35d71104` (1 epoch, fixed) | 32.14 | 76.91 | **30.65** |
| LoRA small `e816bf9d` (1 epoch, old) | 39.49 | 125.80 | 449.84 |
| LoRA small `9eb99493` (4 epochs, old) | 39.84 | 117.20 | 470.53 |
| zero-shot whisper-tiny | 66.04 | 99.24 | 89.81 |
| base whisper-tiny | 66.96 | 118.88 | 97.44 |
| LoRA tiny `50842d41` (1 epoch, fixed) | 66.96 | 97.40 | 65.76 |
| LoRA tiny `e35c782d` (1 epoch, old) | 68.48 | 108.98 | 76.11 |
| LoRA tiny `28fe1786` (5 epochs, old) | 65.40 | 107.25 | 71.40 |

CER % (character error rate), same order: zero-shot small 8.8 / 34.2 / 15.6; base small 8.9 / 51.0 / 17.2; LoRA small `35d71104` 11.2 / 37.6 / 9.5; LoRA small `e816bf9d` 18.0 / 108.1 / 509.9; LoRA small `9eb99493` 17.4 / 87.5 / 546.3; zero-shot tiny 26.5 / 70.9 / 55.4; base tiny 26.8 / 79.4 / 53.6; LoRA tiny `50842d41` 25.1 / 58.8 / 25.0; LoRA tiny `e35c782d` 26.5 / 79.9 / 42.1; LoRA tiny `28fe1786` 27.0 / 82.9 / 45.1.

Share of Common Voice outputs that loop (more than twice as many words as spoken): fixed adapters 0.0%; old small adapters 29.8–32.1%; old tiny adapters 0.8–0.9%; base models 0.2–1.3%.

The like-for-like comparison is **base vs. LoRA** (same decoding). Zero-shot whisper-small beats base whisper-small on Casablanca (72% vs. 87%) because openai-whisper's temperature fallback catches some of the repeated-text outputs that greedy `generate` keeps.

Chart: `whisper/results/comparison/20270101_170948_e41a3002_zero-shot_vs_lora_wer.png`. Full tables: `whisper/results/comparison/20270101_170948_e41a3002_zero-shot_vs_lora.md` and `.csv`.

### Common Voice: sentences seen vs. not seen in training

Of the 2,000 sampled test clips, 374 have a sentence that was also read in train or dev, and 1,626 do not.

| Model | All 2,000 clips | 1,626 unseen sentences | 374 seen sentences |
|---|---|---|---|
| base whisper-small | 42.75 | 44.74 | 35.40 |
| LoRA small `35d71104` (fixed) | 30.65 | **32.30** | 24.57 |
| LoRA small `e816bf9d` (old) | 449.84 | 485.76 | 317.17 |
| LoRA small `9eb99493` (old) | 470.53 | 520.27 | 286.81 |
| base whisper-tiny | 97.44 | 95.68 | 103.93 |
| LoRA tiny `50842d41` (fixed) | 65.76 | **66.59** | 62.70 |
| LoRA tiny `e35c782d` (old) | 76.11 | 79.03 | 65.34 |
| LoRA tiny `28fe1786` (old) | 71.40 | 75.37 | 56.73 |

The old tiny adapters did much better on seen sentences than on unseen ones (57% vs. 75% for `28fe1786`), so part of their gain was memorized text. The fixed adapters show a smaller gap (small 25% vs. 32%, tiny 63% vs. 67%). The fair numbers are the unseen ones: **32% for the fixed small adapter against 45% for plain whisper-small**, and 67% for the fixed tiny adapter against 96% for plain whisper-tiny.

## Speed

Real-time factor on Common Voice (seconds of compute per second of audio; lower is faster): base tiny 0.004, base small 0.011, fixed LoRA tiny and small 0.009, old LoRA tiny 0.005–0.007, old LoRA small 0.054–0.093 (slow because the looping outputs ran to 225 tokens), zero-shot tiny 0.046 and zero-shot small 0.037 (one clip at a time, no batching). All of them are far faster than real time on this GPU.

## What this means for the app

- For Egyptian customers, the voice endpoint should keep **whisper-small with no adapter**. It is still the best model on FLEURS (Egyptian-accented MSA) and on Casablanca (Egyptian dialect). That is the `config.py` default (`WHISPER_BASE_MODEL_NAME=openai/whisper-small`, no `WHISPER_ADAPTER_PATH`).
- The fixed small adapter `35d71104` is the better choice only for read Modern Standard Arabic like Common Voice (31% vs. 43% WER).
- The README's example settings (`openai/whisper-tiny` + the `28fe1786` adapter) are worse than whisper-small on all 3 datasets.
- Expect weak transcripts for Egyptian dialect speech (72–87% WER with whisper-small).

## Suggested next steps

1. To help Egyptian customers, fine-tune the fixed notebook on Egyptian Arabic data (for example the Casablanca `Egypt` train split). The Common Voice adapter does not transfer to the dialect.
2. Also test a bigger Whisper zero-shot (medium, large-v3 or turbo), checking that it fits the 8 GB GPU.
3. Stop a training run early when validation WER is over 100%. The old 411% was visible after the first epoch.
4. Move the DagsHub token in cell 17 of `whisper-training.ipynb` to a Kaggle secret, and revoke the current token: it is in the repository in plain text.

## Notes

- **The adapters are not in git.** `whisper/runs/` is gitignored, so the fixed adapters exist only on the machine that trained them, in `whisper/runs/20270101_162723_35d71104_whisper-small_common_voice_15_seed-42/adapter/` and `whisper/runs/20270101_163854_50842d41_whisper-tiny_common_voice_15_seed-42/adapter/`. Each run folder's `report/` holds the executed training and test notebooks.
- The fixed adapters were trained on this machine, not on Kaggle. The committed notebook still targets Kaggle (paths, MLflow, DagsHub), so the local run used a copy that changed only these things:
  - local dataset and output paths
  - MLflow and DagsHub logging skipped (not installed locally)
  - gradient checkpointing off, which changes speed only
  - batch 4 with 8 accumulation steps, the same effective batch of 32 as Kaggle's 2 GPUs × 4 × 4
  - validation during training on a fixed random 2,000 of the 10,362 `dev` clips (seed 42), to save time
- `e35c782d` (tiny, 1 epoch, old) has an adapter but no metrics files in `whisper/runs/`, so its training record is incomplete.
- 21 Casablanca clips are skipped by every model because their transcript is empty after normalization.
- Per-clip predictions of the base and LoRA runs are in `whisper/results/lora/predictions/` (not committed; tens of MB).

## How to reproduce

Training: run `whisper/src/whisper-training.ipynb` on Kaggle, or locally with the changes listed in "Notes". It needs Common Voice 15 Arabic `train` and `dev` (`audio/ar/train/ar_train_0.tar`, `audio/ar/dev/ar_dev_0.tar` and their `.tsv` files from `fsicoli/common_voice_15_0`, about 1 GB).

Testing, from `whisper/src/`, with the project's `.venv`:

```bash
../../.venv/bin/jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 lora-adapter_test.ipynb
../../.venv/bin/jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 zero-shot_test.ipynb
../../.venv/bin/jupyter nbconvert --to notebook --execute --inplace zero-shot_vs_lora_comparison.ipynb
```

`SKIP_DATASETS` in the two test notebooks currently leaves out FLEURS and Casablanca; empty it to rerun everything, and set `ADAPTERS` to limit which adapters are tested. On this machine the full set of runs takes about 70 minutes; testing one adapter on all 3 datasets takes about 4 minutes.
