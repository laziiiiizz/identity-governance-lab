import hashlib
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_committed_bundles_match_their_checksums():
    sums = list((ROOT / "evidence").rglob("SHA256SUMS"))
    assert sums
    for listing in sums:
        for line in listing.read_bytes().decode("utf-8").splitlines():
            digest, name = line.split("  ", 1)
            data = (listing.parent / name).read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest, f"{listing.parent.name}/{name}"
