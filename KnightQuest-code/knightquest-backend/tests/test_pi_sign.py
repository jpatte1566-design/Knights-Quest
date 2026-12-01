"""The Raspberry Pi sign program must make exactly the codes the server expects."""
import email.utils
import importlib.util
import re
from pathlib import Path

import pytest

from app import tag_crypto

PI_PROGRAM = Path(__file__).resolve().parent.parent / "pi" / "knightquest_sign.py"
CODE = "a1b2c3d4e5f60718"


@pytest.fixture(scope="module")
def sign():
    spec = importlib.util.spec_from_file_location("knightquest_sign", PI_PROGRAM)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_codes_match_the_server(sign):
    secret = "00112233445566778899aabbccddeeff"
    for window in (0, 1, 29_000_000, 2**40):
        assert sign.ephemeral_id(secret, window) == tag_crypto.ephemeral_id(secret, window)


def test_qr_link_opens_the_web_app(sign):
    assert sign.sign_url("http://192.168.1.23:8000/", CODE) == f"http://192.168.1.23:8000/app/#tag={CODE}"


def test_follows_the_servers_own_clock(sign):
    # Behind a public link, Cloudflare puts its own time in Date; X-KQ-Time is the server's clock.
    replied = {"Date": "Mon, 23 Nov 2026 18:00:00 GMT", "X-KQ-Time": "1000015.5"}
    assert sign.clock_offset(replied, 1000000.0, 1000001.0) == pytest.approx(15.0)
    # Only a Date header still works.
    date = "Mon, 23 Nov 2026 18:00:00 GMT"
    t = email.utils.parsedate_to_datetime(date).timestamp()
    assert sign.clock_offset({"Date": date}, t - 10, t - 10) == pytest.approx(10.5)
    assert sign.clock_offset({}, 0.0, 0.0) is None


def test_remembers_the_last_server(sign, tmp_path, monkeypatch):
    monkeypatch.setattr(sign, "SETTINGS_FILE", tmp_path / "sign.json")
    assert sign.load_settings() == {}
    sign.save_settings({"server": "https://a.trycloudflare.com", "tag": "KT-SH-1-R101", "key": "k1"})
    saved = sign.load_settings()
    # Next time, no options needed.
    assert sign.choose_settings(None, None, None, saved) == ("https://a.trycloudflare.com", "KT-SH-1-R101", "k1")
    # A different server doesn't get the old key; the tag carries over.
    assert sign.choose_settings("http://192.168.1.5:8000/", None, None, saved) == (
        "http://192.168.1.5:8000", "KT-SH-1-R101", sign.DEFAULT_KEY)
    # Nothing saved and no --server: the sign asks for one.
    assert sign.choose_settings(None, None, None, {})[0] == ""


def test_bluetooth_packet_fits(sign):
    for with_flags in (True, False):
        data = sign.Beacon.advertising_data(CODE, "KQ-12345", with_flags)
        assert len(data) <= 31  # the most a Bluetooth LE advertisement can carry
        assert b"\xff\xff" + b"KQ" + bytes.fromhex(CODE) in data


def test_qr_drawing_matches_the_qr_grid(sign):
    qrcode = pytest.importorskip("qrcode")
    qr = qrcode.QRCode(border=4)
    qr.add_data(sign.sign_url("http://192.168.1.23:8000", CODE))
    qr.make(fit=True)
    matrix = qr.get_matrix()

    # Redraw the grid from the SVG path and compare every module.
    size = len(matrix)
    drawn = [[False] * size for _ in range(size)]
    for x, y, width in re.findall(r"M(\d+) (\d+)h(\d+)v1h-\3z", sign.matrix_to_svg(matrix)):
        for dx in range(int(width)):
            drawn[int(y)][int(x) + dx] = True
    assert drawn == [[bool(cell) for cell in row] for row in matrix]
