import asyncio

import pytest
import uvicorn

from app import cli


def test_server_opens_browser_after_startup(monkeypatch) -> None:
    async def mark_started(server, sockets=None) -> None:
        server.started = True

    opened: list[tuple[str, int]] = []
    monkeypatch.setattr(uvicorn.Server, "startup", mark_started)
    monkeypatch.setattr(
        cli.webbrowser,
        "open",
        lambda url, new: opened.append((url, new)) or True,
    )
    server = cli.BrowserOpeningServer(
        uvicorn.Config("app.main:app"),
        "http://127.0.0.1:8000",
    )

    asyncio.run(server.startup())

    assert opened == [("http://127.0.0.1:8000", 2)]


def test_server_can_skip_browser_for_container_startup(monkeypatch) -> None:
    async def mark_started(server, sockets=None) -> None:
        server.started = True

    monkeypatch.setattr(uvicorn.Server, "startup", mark_started)
    monkeypatch.setattr(
        cli.webbrowser,
        "open",
        lambda *_args, **_kwargs: pytest.fail("Browser should not open."),
    )
    server = cli.BrowserOpeningServer(
        uvicorn.Config("app.main:app"),
        "http://127.0.0.1:8000",
        open_browser=False,
    )

    asyncio.run(server.startup())


def test_production_server_does_not_announce_its_software(monkeypatch) -> None:
    """No "server: uvicorn" header (Render shows x-render-origin-server)."""
    started: list[uvicorn.Config] = []
    monkeypatch.setattr(
        cli.BrowserOpeningServer,
        "run",
        lambda self: started.append(self.config),
    )
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    monkeypatch.setattr(
        "sys.argv", ["resume", "--host", "0.0.0.0", "--no-browser"]
    )

    cli.main()

    assert started and started[0].server_header is False
