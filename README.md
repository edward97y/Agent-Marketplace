# Agent Marketplace

Agent Marketplace is a Python project scaffold for building an agent-driven marketplace application. The repository is currently set up with:

- Python 3.12+
- uv for dependency and environment management
- FastAPI, SQLAlchemy, and PostgreSQL support
- Docker Compose for running a local PostgreSQL database

## Prerequisites

Before you begin, make sure you have the following installed:

- Python 3.12 or newer
- uv
- Docker Desktop or Docker Engine with Docker Compose

If you do not already have uv installed, install it with:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

## Project Setup

From the project root, install the Python dependencies with:

```bash
uv sync
```

This command creates a local virtual environment and installs everything declared in pyproject.toml.

## Environment Configuration

The Docker Compose file expects a few environment variables. Create a .env file in the project root with values like:

```env
POSTGRES_PASSWORD=postgres
POSTGRES_USERNAME=postgres
POSTGRES_Market_DATABASE=postgres
```

> The variable names above match the placeholders used in docker/docker-compose.yml.

## Start the Database with Docker Compose

To start the PostgreSQL container, run:

```bash
docker compose -f docker/docker-compose.yml up -d --build
```

This will build and start the database service in the background.

To stop and remove the container later, run:

```bash
docker compose -f docker/docker-compose.yml down
```

## Database Migrations with Alembic

Alembic is already included in the project dependencies. After your PostgreSQL container is running, you can apply the existing migrations with:

```bash
uv run alembic upgrade head
```

If you change SQLAlchemy models and want to generate a new migration, run:

```bash
uv run alembic revision --autogenerate -m "describe your change"
```

This creates a new revision file under the migrations/versions folder. Review it, then apply it with:

```bash
uv run alembic upgrade head
```

Useful Alembic commands:

```bash
uv run alembic current
uv run alembic history
uv run alembic downgrade -1
```

Use downgrade -1 if you want to revert the most recent migration.

## Running the Application

The repository currently includes the dependency setup and Docker database service. The application entrypoint is not yet fully defined in src/main.py, so once you add your main script, you can run it with:

```bash
uv run python src/main.py
```

If you are building a FastAPI app, a typical command would be:

```bash
uv run uvicorn src.main:app --reload
```

## Streaming chat and voice input

Two endpoints stream the sales agent's answer as Server-Sent Events (`text/event-stream`). They do the same work as `POST /messages/send/message`: save the user message, track the agent run (`running` to `completed` or `failed`), save the assistant message, and start the summary task.

- `POST /messages/send/message/stream` takes the same JSON body as the text API: `{"conversation_id": "...", "customer_id": "...", "content": "..."}`.
- `POST /messages/send/voice/stream?conversation_id=...&customer_id=...` takes a multipart form with an `audio` file (`.wav`, `.flac`, `.ogg` or `.mp3`, up to `WHISPER_MAX_FILE_SIZE_MB`). The file is transcribed with the fine-tuned Whisper LoRA adapter before the stream starts. A bad or empty file returns HTTP 400 with a `detail` message.

Events, in order:

```text
event: transcription      (voice only) data: {"content": "<what Whisper heard>"}
event: agent              data: {"name": "<the agent's name>"}
event: tool               (zero or more) data: {"name": "<tool the agent is calling, e.g. search_products>"}
event: token              data: {"content": "<next piece of the answer>"}
event: done               data: {"id": "...", "conversation_id": "...", "role": "assistant", "content": "<saved answer>"}
event: error              data: {"detail": "<what went wrong>"}
```

`done` carries the message as saved in the database. Use its `content` as the final answer: tokens are streamed from every LLM call in the agent's chat node, so they can include text written before a tool call.

Try both from the browser at `http://localhost:8000/view/`. Set the conversation ID and customer ID, then type a message or press the mic (press again to stop; recording stops by itself after 30 seconds). The title is the company's name ("AutoHub Cars Assistant"), read from `GET /conversation/info` and `GET /company/info`. Under it, a live line and an animated orb show what the agent is doing right now: listening to your voice (the orb follows your mic level), cooking (waiting for the model), searching the products or checking your orders (a tool call), or writing (tokens arriving).

Whisper settings (all optional, defaults shown):

```env
WHISPER_BASE_MODEL_NAME=openai/whisper-tiny
WHISPER_ADAPTER_PATH=whisper/runs/20261209_072232_28fe1786_whisper-tiny_common_voice_15_seed-42/adapter
WHISPER_LANGUAGE=arabic
WHISPER_TASK=transcribe
WHISPER_NUM_BEAMS=1
WHISPER_GENERATION_MAX_LENGTH=225
WHISPER_MAX_FILE_SIZE_MB=10
```

The model is loaded once at startup, on the GPU when one is available, otherwise on the CPU. `WHISPER_ADAPTER_PATH` is relative to the folder the app is started from (the project root with `make start`). The base model is downloaded from Hugging Face on first start. `make start` runs 4 workers, and each worker loads its own copy of the model.

## Run the API with Docker

`docker/Dockerfile` installs the locked dependencies with uv. The `api` service in `docker/docker-compose.yml` is published on host port 8001 (`http://localhost:8001/view/`), like postgres on 1234, so it does not clash with other services on 8000. It reads the app settings from the root `.env`, points `DATABASE_URL` at the `postgres` service, reaches Ollama on the host through `host.docker.internal`, mounts `whisper/runs` read-only and keeps the Hugging Face cache in a named volume.

```bash
make up        # postgres + api, Whisper on the CPU
make up-gpu    # same, with the GPU override
docker compose -f docker/docker-compose.yml up -d postgres   # database only
```

`make up-gpu` adds `docker/docker-compose.gpu.yml`, which reserves the NVIDIA GPUs for the `api` service. It needs the NVIDIA Container Toolkit on the host: without it the container fails to start, so use `make up` there.

## Project Structure

- src/ - application source code
- docker/docker-compose.yml - PostgreSQL container configuration
- pyproject.toml - Python project metadata and dependencies

## Useful Commands

```bash
uv sync
uv run python --version
uv run python src/main.py
```

## Notes

- Use uv run whenever you want to execute Python commands inside the project environment without manually activating the virtual environment.
- Keep the database running while developing locally so your app can connect to PostgreSQL.
