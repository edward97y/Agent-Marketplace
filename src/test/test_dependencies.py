import importlib
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

WHISPER_DEPENDENCIES = {
    "openai-whisper": "whisper",
    "transformers": "transformers",
    "peft": "peft",
    "jiwer": "jiwer",
    "soundfile": "soundfile",
    "scipy": "scipy",
    "librosa": "librosa",
    "python-multipart": "multipart",
}


def declared_dependencies() -> set[str]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    return {dependency.split(">")[0].split("=")[0].split("[")[0].strip()
            for dependency in pyproject["project"]["dependencies"]}


def locked_packages() -> set[str]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    return {package["name"] for package in lock["package"]}


@pytest.mark.parametrize("package", sorted(WHISPER_DEPENDENCIES))
def test_whisper_dependency_is_declared_and_locked(package):
    assert package in declared_dependencies()
    assert package in locked_packages()


@pytest.mark.parametrize(("package", "module"), sorted(WHISPER_DEPENDENCIES.items()))
def test_whisper_dependency_imports(package, module):
    assert importlib.import_module(module) is not None


def test_peft_supports_merging_lora_adapters():
    from peft import PeftModel

    assert hasattr(PeftModel, "from_pretrained")
    assert "merge_and_unload" in dir(importlib.import_module("peft.tuners.lora").LoraModel)
