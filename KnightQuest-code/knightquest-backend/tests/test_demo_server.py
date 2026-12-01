"""tools/demo_server.py: the parts of --online that don't need the internet."""
import importlib.util
import socket
from pathlib import Path

import pytest

DEMO_SERVER = Path(__file__).resolve().parent.parent / "tools" / "demo_server.py"


@pytest.fixture(scope="module")
def demo_server():
    spec = importlib.util.spec_from_file_location("demo_server", DEMO_SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_finds_the_public_link_in_cloudflareds_output(demo_server):
    line = "2026-11-14T17:00:03Z INF |  https://brave-lions-dance.trycloudflare.com                    |"
    assert demo_server.PUBLIC_URL.search(line).group(0) == "https://brave-lions-dance.trycloudflare.com"
    assert demo_server.PUBLIC_URL.search("INF Requesting new quick Tunnel on trycloudflare.com...") is None


def test_notices_a_server_already_using_the_port(demo_server):
    with socket.socket() as other_server:
        other_server.bind(("127.0.0.1", 0))
        other_server.listen()
        port = other_server.getsockname()[1]
        assert demo_server.port_in_use(port)
    assert not demo_server.port_in_use(port)


def test_pi_command_for_the_public_link(demo_server):
    assert demo_server.pi_command("https://a.trycloudflare.com", "KT-SH-1-R101", " --key k1") == (
        "python3 knightquest_sign.py --server https://a.trycloudflare.com --tag KT-SH-1-R101 --key k1 --kiosk")


def test_admin_password_must_be_long_enough(demo_server):
    assert demo_server.password_problem("short") is not None
    assert demo_server.password_problem("a long enough password") is None


def test_keys_from_the_code_are_swapped_but_your_own_are_kept(demo_server, monkeypatch):
    monkeypatch.setenv("KQ_SECRET_KEY", "dev-only-change-me")  # the default written in the code
    assert demo_server.use_fresh_key("KQ_SECRET_KEY", "fresh") == "fresh"
    monkeypatch.delenv("KQ_SECRET_KEY")  # not set at all means the default too
    assert demo_server.use_fresh_key("KQ_SECRET_KEY", "fresh") == "fresh"
    monkeypatch.setenv("KQ_SECRET_KEY", "my-own-key")
    assert demo_server.use_fresh_key("KQ_SECRET_KEY", "fresh") == "my-own-key"
