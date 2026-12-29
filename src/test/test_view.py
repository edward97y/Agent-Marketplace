import re

import pytest
from fastapi.testclient import TestClient

from main import VIEW_DIR, app


@pytest.fixture
def client():
    return TestClient(app)


def test_view_dir_points_to_src_view():
    assert VIEW_DIR.name == "view"
    assert (VIEW_DIR / "index.html").is_file()


def test_view_serves_index_html(client):
    response = client.get("/view/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Sales assistant</title>" in response.text
    assert 'src="app.js"' in response.text
    assert 'href="style.css"' in response.text


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("/view/app.js", "javascript"),
        ("/view/style.css", "text/css"),
    ],
)
def test_view_serves_assets(client, path, content_type):
    response = client.get(path)

    assert response.status_code == 200
    assert content_type in response.headers["content-type"]


def test_view_uses_the_streaming_endpoints(client):
    script = client.get("/view/app.js").text

    assert "/messages/send/message/stream" in script
    assert "/messages/send/voice/stream" in script
    assert '"voice.wav"' in script


def test_view_mount_does_not_hide_api_routes(client):
    paths = client.get("/openapi.json").json()["paths"]

    assert "/messages/send/message" in paths
    assert "/messages/send/message/stream" in paths
    assert "/messages/send/voice/stream" in paths


def test_view_shows_the_assistant_title_orb_and_activity(client):
    page = client.get("/view/").text

    assert 'id="presence"' in page
    assert 'id="agent-name"' in page
    assert 'id="activity-text"' in page
    assert 'id="orb"' in page
    assert 'class="aurora"' in page
    assert 'class="suggestion"' in page


def test_view_titles_the_page_with_the_company_name(client):
    script = client.get("/view/app.js").text

    assert "/conversation/info?" in script
    assert "/company/info?" in script
    assert "${company.name} Assistant" in script


def test_view_company_title_endpoints_exist(client):
    paths = client.get("/openapi.json").json()["paths"]

    assert "/conversation/info" in paths
    assert "/company/info" in paths


def test_view_orb_follows_the_microphone_level(client):
    script = client.get("/view/app.js").text

    assert "class AgentOrb" in script
    assert "createAnalyser" in script
    assert "this.presence.orb.follow(level)" in script


def test_view_handles_agent_and_tool_events(client):
    script = client.get("/view/app.js").text

    assert 'event === "agent"' in script
    assert 'event === "tool"' in script
    assert "class AgentPresence" in script
    assert "is cooking" in script
    assert "is writing" in script


def test_view_has_an_activity_for_every_agent_tool(client):
    script = client.get("/view/app.js").text
    tools_dir = VIEW_DIR.parent / "agent" / "tools"
    tool_names = re.findall(r"@tool\s+async def (\w+)", "".join(path.read_text() for path in tools_dir.rglob("*.py")))

    assert tool_names
    for name in tool_names:
        assert f"{name}:" in script


@pytest.mark.parametrize("font", ["readex-pro-arabic.woff2", "readex-pro-latin.woff2"])
def test_view_serves_local_fonts(client, font):
    response = client.get(f"/view/fonts/{font}")

    assert response.status_code == 200
    assert response.content[:4] == b"wOF2"
    assert f"fonts/{font}" in client.get("/view/style.css").text
