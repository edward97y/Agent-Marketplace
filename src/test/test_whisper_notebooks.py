import ast
import json
import re
from datetime import datetime, timezone
from math import gcd
from pathlib import Path
import uuid

import numpy as np
import pandas as pd
import pytest
import soundfile as sf
from scipy.signal import resample_poly
from tqdm.auto import tqdm
from transformers.models.whisper.english_normalizer import BasicTextNormalizer

NOTEBOOK_DIR = Path(__file__).resolve().parents[2] / "whisper" / "src"
TRAINING_NOTEBOOK = "whisper-training.ipynb"
ZERO_SHOT_NOTEBOOK = "zero-shot_test.ipynb"
LORA_NOTEBOOK = "lora-adapter_test.ipynb"
COMPARISON_NOTEBOOK = "zero-shot_vs_lora_comparison.ipynb"
DOWNLOAD_NOTEBOOK = "datasets-download.ipynb"
EVALUATION_NOTEBOOKS = [ZERO_SHOT_NOTEBOOK, LORA_NOTEBOOK]

NORMALIZATION_NAMES = {"ARABIC_NORMALIZATION_CONFIG", "ARABIC_DIACRITICS", "ARABIC_PUNCTUATION", "normalize_arabic"}
AUDIO_NAMES = {"SAMPLE_RATE", "load_audio_16k"}


def load_definitions(notebook_name: str, names: set[str], **namespace) -> dict:
    notebook = json.loads((NOTEBOOK_DIR / notebook_name).read_text())
    namespace = {"re": re, "np": np, "pd": pd, "sf": sf, "gcd": gcd, "resample_poly": resample_poly,
                 "json": json, "uuid": uuid, "datetime": datetime, "timezone": timezone, "Path": Path,
                 "tqdm": tqdm, **namespace}
    for cell in notebook["cells"]:
        if cell["cell_type"] != "code":
            continue
        try:
            tree = ast.parse("".join(cell["source"]))
        except SyntaxError:
            continue
        nodes = [node for node in tree.body
                 if (isinstance(node, ast.FunctionDef) and node.name in names)
                 or (isinstance(node, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id in names for t in node.targets))]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), notebook_name, "exec"), namespace)
    missing = names - namespace.keys()
    assert not missing, f"{notebook_name} is missing {missing}"
    return namespace


def write_wav(path: Path, seconds: float, sample_rate: int, channels: int = 1) -> Path:
    t = np.linspace(0, seconds, int(seconds * sample_rate), endpoint=False)
    tone = 0.3 * np.sin(2 * np.pi * 440 * t)
    sf.write(path, np.stack([tone] * channels, axis=1) if channels > 1 else tone, sample_rate)
    return path


@pytest.mark.parametrize("notebook_name", EVALUATION_NOTEBOOKS)
def test_normalize_arabic_matches_training_notebook(notebook_name):
    training = load_definitions(TRAINING_NOTEBOOK, NORMALIZATION_NAMES)
    evaluation = load_definitions(notebook_name, NORMALIZATION_NAMES)
    samples = [
        "تشكلت في المحيط الأطلسي اليوم عاشر عاصفة مُسماة",
        "إلى أين؟ آمنة، أحمد: «نعم»!",
        "  مرحبا   بكم   ",
    ]
    for text in samples:
        assert evaluation["normalize_arabic"](text) == training["normalize_arabic"](text)
    assert evaluation["normalize_arabic"]("مُسماة") == "مسماة"


@pytest.mark.parametrize("notebook_name", EVALUATION_NOTEBOOKS)
def test_load_audio_16k_matches_training_notebook(notebook_name, tmp_path):
    wav_path = write_wav(tmp_path / "stereo_48k.wav", seconds=1.5, sample_rate=48_000, channels=2)
    training = load_definitions(TRAINING_NOTEBOOK, AUDIO_NAMES)
    evaluation = load_definitions(notebook_name, AUDIO_NAMES)

    audio = evaluation["load_audio_16k"](wav_path)

    assert np.array_equal(audio, training["load_audio_16k"](wav_path))
    assert audio.dtype == np.float32
    assert audio.ndim == 1
    assert len(audio) == 24_000


@pytest.mark.parametrize("notebook_name", EVALUATION_NOTEBOOKS)
def test_both_evaluation_notebooks_use_the_same_datasets(notebook_name):
    zero_shot = load_definitions(ZERO_SHOT_NOTEBOOK, {"DATASETS", "SPLIT"})
    evaluation = load_definitions(notebook_name, {"DATASETS", "SPLIT"})
    assert evaluation["DATASETS"] == zero_shot["DATASETS"] == ["fleurs_ar_eg", "casablanca_egypt", "common_voice_15_ar"]
    assert evaluation["SPLIT"] == "test"


@pytest.mark.parametrize("notebook_name", EVALUATION_NOTEBOOKS)
def test_load_local_dataset_resolves_audio_paths(notebook_name, tmp_path):
    folder = tmp_path / "fleurs_ar_eg"
    folder.mkdir()
    pd.DataFrame({"id": [1, 2, 3], "audio_path": ["test/a.wav", "test/b.wav", "test/c.wav"],
                  "text": ["NA", "ب", "ج"], "gender": ["", "MALE", "FEMALE"]}).to_csv(folder / "test.csv", index=False)
    notebook = load_definitions(notebook_name, {"load_local_dataset"},
                                DATASET_ROOT=tmp_path, SPLIT="test", MAX_SAMPLES=2, SAMPLE_SIZES={}, SEED=42)

    df = notebook["load_local_dataset"]("fleurs_ar_eg")

    assert len(df) == 2
    assert df.loc[0, "audio_path"] == folder / "test" / "a.wav"
    assert df.loc[0, "text"] == "NA"


def test_lora_load_local_dataset_takes_the_same_random_sample_every_run(tmp_path):
    folder = tmp_path / "common_voice_15_ar"
    folder.mkdir()
    pd.DataFrame({"id": range(20), "audio_path": [f"test/{i}.wav" for i in range(20)],
                  "text": ["مرحبا"] * 20}).to_csv(folder / "test.csv", index=False)
    notebook = load_definitions(LORA_NOTEBOOK, {"load_local_dataset"}, DATASET_ROOT=tmp_path, SPLIT="test",
                                MAX_SAMPLES=None, SAMPLE_SIZES={"common_voice_15_ar": 5}, SEED=42)

    first = notebook["load_local_dataset"]("common_voice_15_ar")
    second = notebook["load_local_dataset"]("common_voice_15_ar")

    assert len(first) == 5
    assert first.equals(second)
    assert list(first["id"]) == sorted(first["id"])
    assert list(first["id"]) != list(range(5))
    assert list(first.index) == list(range(5))


def test_lora_load_local_dataset_keeps_every_clip_without_a_sample_size(tmp_path):
    folder = tmp_path / "casablanca_egypt"
    folder.mkdir()
    pd.DataFrame({"id": range(3), "audio_path": ["test/a.wav", "test/b.wav", "test/c.wav"],
                  "text": ["أ", "ب", "ج"]}).to_csv(folder / "test.csv", index=False)
    notebook = load_definitions(LORA_NOTEBOOK, {"load_local_dataset"}, DATASET_ROOT=tmp_path, SPLIT="test",
                                MAX_SAMPLES=None, SAMPLE_SIZES={"common_voice_15_ar": 2}, SEED=42)

    assert list(notebook["load_local_dataset"]("casablanca_egypt")["id"]) == [0, 1, 2]


@pytest.mark.parametrize("notebook_name", EVALUATION_NOTEBOOKS)
def test_common_voice_run_uses_the_same_2000_test_clips_and_every_adapter(notebook_name):
    notebook = load_definitions(notebook_name, {"SEED", "SKIP_DATASETS", "SAMPLE_SIZES"})

    assert notebook["SEED"] == 42
    assert notebook["SKIP_DATASETS"] == ["fleurs_ar_eg", "casablanca_egypt"]
    assert notebook["SAMPLE_SIZES"] == {"common_voice_15_ar": 2_000}
    if notebook_name == LORA_NOTEBOOK:
        assert load_definitions(LORA_NOTEBOOK, {"ADAPTERS"})["ADAPTERS"] is None


def test_lora_load_saved_results_keeps_the_latest_run_of_every_dataset_and_model(tmp_path):
    for run_id, dataset, model_name, wer, sample_size in [
        ("20261201_aaaa_whisper-tiny-base_fleurs_ar_eg_lora-test", "fleurs_ar_eg", "whisper-tiny-base", 70.0, None),
        ("20261202_bbbb_whisper-tiny-base_fleurs_ar_eg_lora-test", "fleurs_ar_eg", "whisper-tiny-base", 60.0, None),
        ("20261202_cccc_whisper-tiny-base_common_voice_15_ar_lora-test", "common_voice_15_ar", "whisper-tiny-base", 90.0, 2_000),
    ]:
        result = {"run_id": run_id, "dataset": dataset, "model_name": model_name, "model_size": "tiny",
                  "wer_arabic_percent": wer}
        if sample_size:
            result["sample_size"] = sample_size
        (tmp_path / f"{run_id}.json").write_text(json.dumps(result))
    notebook = load_definitions(LORA_NOTEBOOK, {"load_saved_results"})

    saved = notebook["load_saved_results"](tmp_path)

    assert list(saved["dataset"]) == ["common_voice_15_ar", "fleurs_ar_eg"]
    assert list(saved["wer_arabic_percent"]) == [90.0, 60.0]
    assert saved.loc[0, "sample_size"] == 2_000
    assert pd.isna(saved.loc[1, "sample_size"])


@pytest.mark.parametrize("notebook_name", EVALUATION_NOTEBOOKS)
def test_collect_valid_indices_skips_empty_audio_and_empty_text(notebook_name, tmp_path):
    good = write_wav(tmp_path / "good.wav", seconds=0.5, sample_rate=16_000)
    empty_audio = tmp_path / "empty.wav"
    sf.write(empty_audio, np.zeros(0), 16_000)
    df = pd.DataFrame({"id": ["good", "no-audio", "no-text", "missing"],
                       "audio_path": [good, empty_audio, good, tmp_path / "missing.wav"],
                       "text": ["مرحبا", "مرحبا", "؟!.", "مرحبا"]})
    notebook = load_definitions(notebook_name, NORMALIZATION_NAMES | {"collect_valid_indices"},
                                normalizer=BasicTextNormalizer())

    assert notebook["collect_valid_indices"](df) == [0]


@pytest.mark.parametrize("notebook_name", EVALUATION_NOTEBOOKS)
def test_save_result_never_overwrites(notebook_name, tmp_path):
    notebook = load_definitions(notebook_name, {"generate_run_id", "save_result"},
                                RESULTS_DIR=tmp_path, LANGUAGE="ar", SPLIT="test",
                                DEVICE="cuda", HARDWARE="test-gpu", SAMPLE_SIZES={}, SEED=42)
    model = "tiny" if notebook_name == ZERO_SHOT_NOTEBOOK else {
        "name": "whisper-tiny-base", "model_size": "tiny", "base_model": "openai/whisper-tiny", "adapter_dir": None}

    first = notebook["save_result"]("fleurs_ar_eg", model, {"wer_percent": 10.0})
    second = notebook["save_result"]("fleurs_ar_eg", model, {"wer_percent": 20.0})

    assert first != second
    assert json.loads(first.read_text())["wer_percent"] == 10.0
    assert json.loads(second.read_text())["wer_percent"] == 20.0
    assert json.loads(first.read_text())["hardware"] == "test-gpu"

    notebook["generate_run_id"] = lambda *args: first.stem
    with pytest.raises(FileExistsError):
        notebook["save_result"]("fleurs_ar_eg", model, {"wer_percent": 30.0})
    assert json.loads(first.read_text())["wer_percent"] == 10.0


def test_lora_save_result_records_the_common_voice_sample(tmp_path):
    notebook = load_definitions(LORA_NOTEBOOK, {"generate_run_id", "save_result"},
                                RESULTS_DIR=tmp_path, LANGUAGE="arabic", SPLIT="test", DEVICE="cuda",
                                HARDWARE="test-gpu", SAMPLE_SIZES={"common_voice_15_ar": 2_000}, SEED=42)
    model = {"name": "whisper-tiny-base", "model_size": "tiny", "base_model": "openai/whisper-tiny", "adapter_dir": None}

    sampled = json.loads(notebook["save_result"]("common_voice_15_ar", model, {"n_evaluated": 2_000}).read_text())
    full = json.loads(notebook["save_result"]("casablanca_egypt", model, {"n_evaluated": 825}).read_text())

    assert (sampled["sample_size"], sampled["sample_seed"]) == (2_000, 42)
    assert (full["sample_size"], full["sample_seed"]) == (None, None)


@pytest.mark.parametrize(("device", "expected_fp16"), [("cuda", True), ("cpu", False)])
def test_zero_shot_transcribes_with_fp16_only_on_gpu(device, expected_fp16):
    class FakeWhisper:
        def transcribe(self, audio, **options):
            self.options = options
            return {"text": "  مرحبا  "}

    notebook = load_definitions(ZERO_SHOT_NOTEBOOK, {"prepare_audio", "transcribe_one"}, DEVICE=device)
    model = FakeWhisper()

    text = notebook["transcribe_one"](model, np.zeros(16_000, dtype=np.float32), "ar")

    assert text == "مرحبا"
    assert model.options["fp16"] is expected_fp16
    assert model.options["language"] == "ar"


def test_zero_shot_device_follows_cuda_availability():
    notebook = json.loads((NOTEBOOK_DIR / ZERO_SHOT_NOTEBOOK).read_text())
    source = "".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert '"cuda" if torch.cuda.is_available() else "cpu"' in source
    assert 'load_from_pt(model_size, DEVICE)' in source


def test_lora_find_models_lists_base_models_and_every_adapter(tmp_path):
    for run_name, base_model in [("20261209_run_whisper-tiny", "openai/whisper-tiny"),
                                 ("20261204_run_whisper-small", "openai/whisper-small")]:
        adapter_dir = tmp_path / run_name / "adapter"
        adapter_dir.mkdir(parents=True)
        (adapter_dir / "adapter_config.json").write_text(json.dumps({"base_model_name_or_path": base_model}))
    (tmp_path / "run_without_adapter").mkdir()
    notebook = load_definitions(LORA_NOTEBOOK, {"MODEL_OPTIONS", "find_models"})

    models = notebook["find_models"](tmp_path)

    assert [m["name"] for m in models] == ["whisper-tiny-base", "whisper-small-base",
                                          "20261204_run_whisper-small", "20261209_run_whisper-tiny"]
    assert [m["adapter_dir"] is None for m in models] == [True, True, False, False]
    assert models[2]["model_size"] == "small"
    assert models[3]["processor_dir"] == tmp_path / "20261209_run_whisper-tiny" / "processor"


def test_lora_find_models_keeps_only_the_chosen_adapters(tmp_path):
    for run_name, base_model in [("20261202_run_whisper-tiny", "openai/whisper-tiny"),
                                 ("20261209_run_whisper-tiny", "openai/whisper-tiny")]:
        adapter_dir = tmp_path / run_name / "adapter"
        adapter_dir.mkdir(parents=True)
        (adapter_dir / "adapter_config.json").write_text(json.dumps({"base_model_name_or_path": base_model}))
    notebook = load_definitions(LORA_NOTEBOOK, {"MODEL_OPTIONS", "find_models"})

    models = notebook["find_models"](tmp_path, ["20261209_run_whisper-tiny"])

    assert [m["name"] for m in models] == ["whisper-tiny-base", "whisper-small-base", "20261209_run_whisper-tiny"]


def write_result(folder: Path, run_id: str, **fields) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    result = {"run_id": run_id, "dataset": "fleurs_ar_eg", "model_size": "tiny", "n_evaluated": 10,
              "rtf_overall": 0.1, "wer_percent": 50.0, "cer_percent": 20.0,
              "wer_arabic_percent": 40.0, "cer_arabic_percent": 15.0, **fields}
    (folder / f"{run_id}.json").write_text(json.dumps(result))


def test_comparison_keeps_latest_run_per_method_model_and_dataset(tmp_path):
    write_result(tmp_path / "zero_shot", "20261201_000000_aaaa_whisper-tiny_fleurs_ar_eg_zero-shot", wer_arabic_percent=70.0)
    write_result(tmp_path / "zero_shot", "20261202_000000_bbbb_whisper-tiny_fleurs_ar_eg_zero-shot", wer_arabic_percent=60.0)
    write_result(tmp_path / "lora", "20261202_000000_cccc_whisper-tiny-base_fleurs_ar_eg_lora-test",
                 model_name="whisper-tiny-base", adapter=None, wer_arabic_percent=65.0)
    write_result(tmp_path / "lora", "20261202_000000_dddd_run_fleurs_ar_eg_lora-test",
                 model_name="20261209_run", adapter="20261209_run", wer_arabic_percent=30.0)
    write_result(tmp_path / "comparison", "ignored", wer_arabic_percent=0.0)
    notebook = load_definitions(COMPARISON_NOTEBOOK, {"METRICS", "method_of", "load_results",
                                                      "latest_results", "best_per_dataset", "markdown_table"})

    all_results = notebook["load_results"](tmp_path)
    latest = notebook["latest_results"](all_results)

    assert len(all_results) == 4
    assert sorted(latest["method"]) == ["base (hf generate)", "lora (hf generate)", "zero-shot (openai-whisper)"]
    zero_shot = latest[latest["method"] == "zero-shot (openai-whisper)"].iloc[0]
    assert zero_shot["wer_arabic_percent"] == 60.0
    assert zero_shot["model"] == "whisper-tiny"

    best = notebook["best_per_dataset"](latest)
    assert best.loc[0, "method"] == "lora (hf generate)"

    table = notebook["markdown_table"](best)
    assert table.splitlines()[0] == "| dataset | method | model | wer_arabic_percent |"
    assert table.splitlines()[1] == "|---|---|---|---|"


def test_download_save_as_wav_keeps_sample_rate_and_length(tmp_path):
    source = write_wav(tmp_path / "source.flac", seconds=1.0, sample_rate=48_000)
    notebook = load_definitions(DOWNLOAD_NOTEBOOK, {"save_as_wav"})

    notebook["save_as_wav"](source, tmp_path / "out.wav")

    info = sf.info(tmp_path / "out.wav")
    assert info.format == "WAV"
    assert info.samplerate == 48_000
    assert info.frames == 48_000


def test_download_save_as_wav_converts_mp3(tmp_path):
    if "MP3" not in sf.available_formats():
        pytest.skip("libsndfile without mp3 support")
    source = tmp_path / "clip.mp3"
    sf.write(source, 0.3 * np.sin(np.linspace(0, 2000, 32_000)), 32_000, format="MP3")
    notebook = load_definitions(DOWNLOAD_NOTEBOOK, {"save_as_wav"})

    notebook["save_as_wav"](source, tmp_path / "clip.wav")

    assert sf.info(tmp_path / "clip.wav").samplerate == 32_000


def test_download_save_csv_writes_split_csv(tmp_path):
    notebook = load_definitions(DOWNLOAD_NOTEBOOK, {"save_csv"}, SPLIT="test")
    rows = [{"id": "a", "audio_path": "test/a.wav", "text": "مرحبا", "gender": "male"}]

    df = notebook["save_csv"](rows, tmp_path, failed=[])

    assert df.equals(pd.read_csv(tmp_path / "test.csv"))
    assert list(df.columns) == ["id", "audio_path", "text", "gender"]
