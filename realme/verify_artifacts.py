"""Verify realme/artifacts against SHA256SUMS and the expected DTBO layout."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_gt5pro_usb_calibrated as base  # noqa: E402


ROOT = Path(__file__).resolve().parent
ARTIFACTS = ROOT / "artifacts"
MANIFEST = ARTIFACTS / "SHA256SUMS"
EXPECTED_ENTRIES = 2


def read_manifest() -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in MANIFEST.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        digest, name = line.split(None, 1)
        entries[name.strip()] = digest.lower()
    return entries

STOCK_SPEED = "super-speed"
EXPECTED_SPEED = "super-speed-plus"


def maximum_speed_fragments(fdt):
    """Return (node_path, value) for every maximum-speed property."""
    found = []
    for node_path, node in base.walk_nodes(fdt.get_rootnode()):
        for prop in node:
            if getattr(prop, "get_name", lambda: "")() != "maximum-speed":
                continue
            if hasattr(prop, "strings") and prop.strings:
                found.append((node_path, prop.strings[0]))
    return found


def check_entry(name: str, index: int, blob: bytes) -> list[str]:
    errors = []
    fdt = base.load_fdt(blob)
    root = fdt.get_rootnode()

    fragments = maximum_speed_fragments(fdt)
    overrides = [(path, value) for path, value in fragments
                 if value == EXPECTED_SPEED]
    if len(overrides) != 1:
        errors.append(
            f"{name} entry {index}: expected exactly one "
            f"maximum-speed={EXPECTED_SPEED}, got {fragments}")
        return errors

    for path, value in fragments:
        if value not in (STOCK_SPEED, EXPECTED_SPEED):
            errors.append(f"{name} entry {index}: unexpected {path} = {value}")

    override_path = overrides[0][0]
    frag_path = override_path.split("/__overlay__/")[0]
    target = fdt.resolve_path(f"{frag_path}/target")
    if target is None or list(target.words) != [0xFFFFFFFF]:
        errors.append(f"{name} entry {index}: {frag_path} target is not an "
                      "external fixup")

    names = [getattr(sub, "get_name", lambda: "")() for sub in root.subdata]
    if "__symbols__" not in names:
        errors.append(f"{name} entry {index}: no __symbols__ node")
    else:
        frag_name = frag_path.rsplit("/", 1)[-1]
        if names.index(frag_name) > names.index("__symbols__"):
            errors.append(f"{name} entry {index}: {frag_name} is not placed "
                          "before __symbols__")

    fixups = fdt.resolve_path("/__fixups__/usb0")
    if fixups is None or not hasattr(fixups, "strings"):
        errors.append(f"{name} entry {index}: __fixups__ has no usb0 symbol")
    elif f"{frag_path}:target:0" not in fixups.strings:
        errors.append(f"{name} entry {index}: __fixups__/usb0 does not "
                      f"reference {frag_path}")

    return errors


def main() -> int:
    if not MANIFEST.is_file():
        print(f"missing manifest: {MANIFEST}")
        return 1

    manifest = read_manifest()
    files = sorted(
        path for path in ARTIFACTS.iterdir()
        if path.is_file() and path.name != "SHA256SUMS"
    )
    if not files:
        print("no artifacts to verify")
        return 1

    failed = False
    for path in files:
        expected = manifest.get(path.name)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if expected is None:
            print(f"FAIL {path.name}: not listed in SHA256SUMS")
            failed = True
            continue
        if expected != actual:
            print(f"FAIL {path.name}: sha256 {actual} != {expected}")
            failed = True
            continue
        print(f"ok   {path.name}: sha256 {actual}")

    for name in manifest:
        if not (ARTIFACTS / name).is_file():
            print(f"FAIL {name}: listed in SHA256SUMS but missing")
            failed = True

    for path in files:
        if path.suffix != ".dtbo":
            continue
        _, entries = base.parse_dtbo(path.read_bytes())
        if len(entries) != EXPECTED_ENTRIES:
            print(f"FAIL {path.name}: {len(entries)} entries, expected {EXPECTED_ENTRIES}")
            failed = True
            continue
        for index, entry in enumerate(entries):
            for message in check_entry(path.name, index, entry["blob"]):
                print(f"FAIL {message}")
                failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
