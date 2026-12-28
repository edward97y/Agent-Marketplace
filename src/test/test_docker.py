from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def compose():
    return yaml.safe_load((ROOT / "docker" / "docker-compose.yml").read_text())


def test_compose_keeps_postgres_service(compose):
    postgres = compose["services"]["postgres"]

    assert postgres["container_name"] == "MarketPlace_postgres_db"


def test_compose_api_builds_the_dockerfile(compose):
    api = compose["services"]["api"]

    assert api["build"] == {"context": "..", "dockerfile": "docker/Dockerfile"}
    assert (ROOT / api["build"]["dockerfile"]).is_file()
    assert api["container_name"] == "MarketPlace_api"
    assert "8001:8000" in api["ports"]
    assert api["networks"] == ["backend"]
    assert api["restart"] == "always"


def test_compose_api_waits_for_postgres(compose):
    api = compose["services"]["api"]

    assert api["depends_on"] == {"postgres": {"condition": "service_healthy"}}
    assert any(item.startswith("DATABASE_URL=postgresql+asyncpg://") and "@postgres:5432/" in item
               for item in api["environment"])


def test_compose_api_mounts_whisper_runs_read_only(compose):
    api = compose["services"]["api"]

    assert "../whisper/runs:/app/whisper/runs:ro" in api["volumes"]
    assert "marketplace_huggingface_cache" in compose["volumes"]


def test_compose_api_has_no_gpu_reservation_by_default(compose):
    assert "deploy" not in compose["services"]["api"]


def test_gpu_override_reserves_nvidia_devices():
    override = yaml.safe_load((ROOT / "docker" / "docker-compose.gpu.yml").read_text())
    devices = override["services"]["api"]["deploy"]["resources"]["reservations"]["devices"]

    assert devices == [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}]


def test_dockerfile_installs_with_uv():
    dockerfile = (ROOT / "docker" / "Dockerfile").read_text()

    assert dockerfile.startswith("FROM ghcr.io/astral-sh/uv:python3.12")
    assert "COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /uvx /usr/local/bin/" in dockerfile
    assert "COPY pyproject.toml uv.lock ./" in dockerfile
    assert "uv sync --frozen --no-dev --no-install-project" in dockerfile
    assert '"uvicorn", "main:app", "--app-dir", "src"' in dockerfile


def test_dockerignore_excludes_secrets_and_large_folders():
    entries = (ROOT / ".dockerignore").read_text().split()

    for entry in [".env", "**/.env", ".venv", ".git", "whisper/dataset", "whisper/runs", "docker/backups"]:
        assert entry in entries
