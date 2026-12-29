# Whisper Arabic speech-to-text: test-set report

Date: 2026-12-29. Branch: `feat/whisper-full-test-set-report`.

WER (word error rate) is the share of words the model got wrong: lower is better. As a rough guide, under 20% is usable, 20–40% is weak, and over 40% is hard to use. WER can go over 100% when the model writes more words than were spoken. All WER and CER numbers below use `normalize_arabic`, the same text normalization as the training notebook.

## Summary

- **No training data was tested.** All 3 datasets use only their `test` split. The Common Voice test clips share 0 clips and 0 speakers with the `train` and `dev` splits the adapters were trained and validated on.
- **Plain whisper-small, with no adapter, is the best model on every dataset**: 28% WER on FLEURS, 41–43% on Common Voice and 72–87% on Casablanca (Egyptian dialect).
- **The tiny adapters help only on Common Voice**: 97% → 71% WER. On Common Voice sentences never read in training the gain is smaller (96% → 75%), and on FLEURS and Casablanca it is about zero. Even after the gain, the tiny model is not usable.
- **The two whisper-small adapters are broken.** They are worse than the plain model everywhere (Common Voice 43% → 450–470%). On 30–32% of Common Voice clips they repeat the sentence until the length limit. The training notebook very likely causes this: it hides the end-of-text token from the loss (see "Why the small adapters fail").
- **Egyptian dialect is bad for every model.** The best Casablanca WER is 72%, so the voice agent will often mishear Egyptian customers.

## What was tested

| Dataset | Source | Arabic variety | Test clips scored | Audio |
|---|---|---|---|---|
| FLEURS `ar_eg` | `google/fleurs` | Egyptian-accented MSA, read speech | 428 (all) | 1.30 h |
| Casablanca `Egypt` | `UBC-NLP/Casablanca` | Egyptian dialect, spontaneous speech | 825 of 846 (21 have no text left after normalization) | 0.99 h |
| Common Voice 15 `ar` | `fsicoli/common_voice_15_0` | MSA, read speech | 2,000 of 10,474 (random sample, seed 42) | 2.42 h |

- Only the `test` split of each dataset was downloaded (`whisper/src/datasets-download.ipynb`). For Common Voice, only `transcript/ar/test.tsv` and `audio/ar/test/ar_test_0.tar` were downloaded; every row has `locale = ar`.
- The 2,000 Common Voice clips are the same for every model (`SAMPLE_SIZES` + `SEED = 42` in both test notebooks).
- 8 models, in 3 groups:
  - **zero-shot (openai-whisper)**: openai-whisper `transcribe`, greedy with temperature fallback (it retries a clip when the output looks repetitive), on whisper-tiny and whisper-small.
  - **base (hf generate)**: the Hugging Face model with no adapter, greedy `generate` (`max_length=225`), exactly like the LoRA runs.
  - **lora (hf generate)**: base model + each LoRA adapter in `whisper/runs/`.
- Hardware: RTX 3070 Laptop GPU (8 GB), fp16.

## No training data in the test

The training notebook (`whisper-training.ipynb`) trains on Common Voice 15 Arabic `train` (28,406 clips) and picks the best checkpoint on `dev` (10,362 clips). It loads `test` (10,474 clips) but never uses it. FLEURS and Casablanca were not used in training.

The `train.tsv` and `dev.tsv` transcripts (about 10 MB, no audio) were downloaded from the same Hugging Face copy and compared with the local test set:

| Check | Result |
|---|---|
| Split sizes vs. the training run configs (`whisper/runs/*/config/dataset_config.json`) | identical: 28,406 / 10,362 / 10,474, so it is the same release and split |
| Test clips that are also in train or dev | **0** |
| Test speakers that are also in train or dev | **0** (959 test speakers) |
| Test clips whose *sentence* was also read in train | 1,573 of 10,474 (15%), by other speakers; many are Quran verses |
| FLEURS / Casablanca test sentences that are in Common Voice train or dev | 0 / 1 |

The shared sentences are not training clips, but a model trained on them may have memorized the text. The next section shows the effect.

## Results

WER % (lower is better):

| Model | FLEURS | Casablanca | Common Voice |
|---|---|---|---|
| zero-shot whisper-small | **28.25** | **71.91** | **40.83** |
| base whisper-small | 28.40 | 86.70 | 42.75 |
| LoRA small `e816bf9d` (1 epoch) | 39.49 | 125.80 | 449.84 |
| LoRA small `9eb99493` (4 epochs) | 39.84 | 117.20 | 470.53 |
| zero-shot whisper-tiny | 66.04 | 99.24 | 89.81 |
| base whisper-tiny | 66.96 | 118.88 | 97.44 |
| LoRA tiny `e35c782d` (1 epoch) | 68.48 | 108.98 | 76.11 |
| LoRA tiny `28fe1786` (5 epochs) | 65.40 | 107.25 | 71.40 |

CER % (character error rate), same order: zero-shot small 8.8 / 34.2 / 15.6; base small 8.9 / 51.0 / 17.2; LoRA small `e816bf9d` 18.0 / 108.1 / 509.9; LoRA small `9eb99493` 17.4 / 87.5 / 546.3; zero-shot tiny 26.5 / 70.9 / 55.4; base tiny 26.8 / 79.4 / 53.6; LoRA tiny `e35c782d` 26.5 / 79.9 / 42.1; LoRA tiny `28fe1786` 27.0 / 82.9 / 45.1.

The like-for-like comparison is **base vs. LoRA** (same decoding). Zero-shot whisper-small beats base whisper-small on Casablanca (72% vs. 87%) because openai-whisper's temperature fallback catches some of the repeated-text outputs that greedy `generate` keeps.

Chart: `whisper/results/comparison/20261229_172959_8f416d88_zero-shot_vs_lora_wer.png`. Full tables: `whisper/results/comparison/20261229_172959_8f416d88_zero-shot_vs_lora.md` and `.csv`.

### Common Voice: sentences seen vs. not seen in training

Of the 2,000 sampled test clips, 374 have a sentence that was also read in train or dev, and 1,626 do not.

| Model | All 2,000 clips | 1,626 unseen sentences | 374 seen sentences |
|---|---|---|---|
| base whisper-tiny | 97.44 | 95.68 | 103.93 |
| LoRA tiny `e35c782d` | 76.11 | 79.03 | 65.34 |
| LoRA tiny `28fe1786` | 71.40 | **75.37** | 56.73 |
| base whisper-small | 42.75 | **44.74** | 35.40 |
| LoRA small `e816bf9d` | 449.84 | 485.76 | 317.17 |
| LoRA small `9eb99493` | 470.53 | 520.27 | 286.81 |

On seen sentences the tiny adapters do much better than on unseen ones (57% vs. 75% for `28fe1786`), while the base tiny model does not. So part of the adapters' gain is memorized text. The fair number for the best adapter is **75% WER on unseen sentences, against 96% for the base tiny model**.

## Why the small adapters fail

- During training they already scored 411% WER on `dev` (`whisper/runs/2026120*_whisper-small_*/metrics/validation_metrics.csv`), so this is a training problem, not a test problem.
- They usually transcribe the sentence nearly right, then repeat it until the 225-token limit. On Common Voice, 29.8% (`e816bf9d`) and 32.0% (`9eb99493`) of outputs loop, and they write 5.1–5.2 times as many words as were spoken. The base and tiny models loop on 0.2–1.2% of clips. Example (`9eb99493`):
  - reference: `أَحَبُّ نظريّة علمية إليّ هي أن حلقات زحل مكونة بالكامل من الأمتعة المفقودة.`
  - output: `احب نظرية علمية الي هي ان حلقت زحى المكونا بالكامل من الامتع المفقودة احب نظرية علمية الي هي ان حلقت زحى المكونا بالكامل من الامتع المفقودة احب نظرية …`
- **Very likely cause** (found in the code, not yet confirmed by retraining): in Whisper the padding token and the end-of-text token are the same ID (50257). The training collator (`WhisperDataCollator` in `whisper-training.ipynb`) does `labels[labels == pad_token_id] = -100`. That also removes the end-of-text token at the end of every label from the loss, so the model is never taught when to stop. The usual fix is to mask only real padding, using the attention mask:

  ```python
  labels = labels_batch["input_ids"].masked_fill(labels_batch["attention_mask"].ne(1), -100)
  if (labels[:, 0] == model.config.decoder_start_token_id).all():
      labels = labels[:, 1:]
  ```

  The second line removes the `<|startoftranscript|>` token the tokenizer adds at the start, because the model adds it again itself. The tiny adapters went through the same code but loop much less (about 1%); why the small model is hit harder is not known yet.

## Speed

Real-time factor on Common Voice (seconds of compute per second of audio; lower is faster): base tiny 0.004, base small 0.011, LoRA tiny 0.005–0.007, LoRA small 0.054–0.093 (slow because the looping outputs run to 225 tokens), zero-shot tiny 0.046 and zero-shot small 0.037 (one clip at a time, no batching). All of them are far faster than real time on this GPU.

## What this means for the app

- The voice endpoint should use **whisper-small with no adapter**. That is the `config.py` default (`WHISPER_BASE_MODEL_NAME=openai/whisper-small`, no `WHISPER_ADAPTER_PATH`), and the Docker API's log at 16:24 today shows it loaded whisper-small with no adapter. The README's example settings (`openai/whisper-tiny` + the `28fe1786` adapter) are worse on all 3 datasets.
- Expect weak transcripts for Egyptian dialect speech (72–87% WER with whisper-small).

## Suggested next steps

1. Fix the label masking in `whisper-training.ipynb` (above), retrain one whisper-small adapter for 1 epoch (about 2.6 h on Kaggle's 2× T4, like `e816bf9d`), and rerun `lora-adapter_test.ipynb`.
2. Stop a training run early when validation WER is over 100%; the 411% was visible after the first epoch.
3. For Egyptian customers, add Egyptian Arabic training data. Also test a bigger Whisper zero-shot (medium, large-v3 or turbo), checking that it fits the 8 GB GPU.

## Notes

- `e35c782d` (tiny, 1 epoch) has an adapter but no metrics files in `whisper/runs/`, so its training record is incomplete.
- The training notebook loads `test.tsv` with the audio folder `ar_dev/ar_dev_0` (wrong folder). It does not matter today, since the test split is never used in training.
- 21 Casablanca clips are skipped by every model because their transcript is empty after normalization.
- Per-clip predictions of the base and LoRA runs are in `whisper/results/lora/predictions/` (not committed; tens of MB).

## How to reproduce

From `whisper/src/`, with the project's `.venv`:

```bash
../../.venv/bin/jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 lora-adapter_test.ipynb
../../.venv/bin/jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 zero-shot_test.ipynb
../../.venv/bin/jupyter nbconvert --to notebook --execute --inplace zero-shot_vs_lora_comparison.ipynb
```

`SKIP_DATASETS` in the two test notebooks currently leaves out FLEURS and Casablanca, which were tested in full earlier the same day; empty it to rerun everything. On this machine the full set of runs takes about 70 minutes.
