"""co gdrive with the installed co: put a file, find it, prove it is there, get it back, trash it."""

import re

import pytest

from .google_drive_stand_in import DriveStandIn

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

GOOGLE = """GOOGLE_ACCESS_TOKEN=made-up
GOOGLE_SCOPES=https://www.googleapis.com/auth/drive
GOOGLE_EMAIL=release@example.com
GOOGLE_TOKEN_EXPIRES_AT=2099-01-01T00:00:00Z
"""


def test_a_file_goes_to_drive_and_comes_back_the_same(computer, tmp_path):
    with DriveStandIn(tmp_path) as drive:
        me = computer("me")
        me.env.update(drive.env)
        with open(me.home / ".co" / "keys.env", "a", encoding="utf-8") as keys:
            keys.write(GOOGLE)
        data = bytes(range(256)) * 4096 * 12   # 12 MB, more than one chunk each way
        (me.work / "报价 quote.bin").write_bytes(data)

        assert "Uploaded" in me.co("gdrive", "put", "报价 quote.bin")
        listing = me.co("gdrive", "list")
        file_id = re.search(r"file-\d+", listing)[0]
        assert "报价 quote.bin" in listing
        assert "on_drive" in me.co("gdrive", "verify", "报价 quote.bin")
        me.co("gdrive", "get", file_id, "--to", "back.bin")
        assert (me.work / "back.bin").read_bytes() == data
        me.co("gdrive", "rm", file_id)
        assert "报价" not in me.co("gdrive", "list")
