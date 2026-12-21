import json
from datetime import date, timedelta

import pytest

from scripts.backup import checksum, rotate, verified


def test_rotate_only_attested_pairs(tmp_path):
    inventory = tmp_path / "inventory"
    inventory.mkdir()
    files = []
    for i in range(55):
        dest = tmp_path / (date(2025, 12, 15) + timedelta(days=i)).strftime(
            "radar-%Y%m%dT010101000000Z.gpg"
        )
        dest.write_bytes(b"copy")
        (inventory / (dest.name + ".json")).write_text(
            json.dumps(dict(name=dest.name, sha256=checksum(dest)))
        )
        dest.with_suffix(".sha256").write_text(checksum(dest) + "  " + dest.name + "\n")
        files.append(dest)
    files[0].write_bytes(b"broken")
    files[1].with_suffix(".sha256").unlink()
    (inventory / (files[2].name + ".json")).unlink()
    rotate(tmp_path, inventory, files[-1])
    kept = [f for f in files if f.exists() and verified(f, inventory)]
    assert 9 <= len(kept) <= 11 and kept[-7:] == files[-7:]
    assert all(f.exists() for f in files[:3])
    with pytest.raises(ValueError):
        rotate(tmp_path, inventory, files[0])
