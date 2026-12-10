"""Build a GT5 Pro DTBO candidate with USB 3.2 Gen 2 link + SM8650 10G PHY tuning.

DEPRECATED: v1 appended target-path fragments after __local_fixups__; the
GT5 Pro bootloader rejected this layout and fell back to fastboot.  Use
build_gt5pro_usb_v2.py --mode speed for the tested image.  This file is kept
because v2 imports its parsing and verification helpers.

Usage:
  pip install pyfdt
  python build_gt5pro_usb_calibrated.py \
      --stock-dtbo dtbo_a.img \
      --base-dt fdt.dtb \
      --out artifacts/GT5Pro_USB10G_v1_targetpath_DEPRECATED.dtbo

Inputs (not shipped in this repository):
  dtbo_a.img  stock GT5 Pro DTBO partition image (two overlay entries)
  fdt.dtb     stock base device tree (provides the PHY init sequence)

Output:
  GT5Pro_USB10G_v1_targetpath_DEPRECATED.dtbo (or --out)

The stock overlays are not modified.  Two target-path fragments are appended to
the end of each overlay entry:
  1. dwc3 node: maximum-speed = "super-speed-plus"
  2. ssphy node: qcom,qmp-phy-init-seq with the four RX values used by the
     SM8650 native-10G Xiaomi 14 Pro (shennong) board:
       0x1578 0x9f -> 0x9c
       0x1580 0x3d -> 0x09
       0x1978 0x9f -> 0x9c
       0x1980 0x3d -> 0x09

Nothing is flashed by this script.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import struct
import sys
from pathlib import Path

from pyfdt.pyfdt import (
    FdtBlobParse,
    FdtNode,
    FdtPropertyStrings,
    FdtPropertyWords,
)


ROOT = Path(__file__).resolve().parent
STOCK_DTBO = ROOT / "dtbo_a.img"
BASE_DT = ROOT / "fdt.dtb"
OUTPUT = ROOT / "artifacts" / "GT5Pro_USB10G_v1_targetpath_DEPRECATED.dtbo"

DTBO_MAGIC = 0xD7B7AB1E
DTBO_HEADER_SIZE = 32
DTBO_ENTRY_SIZE = 32
DTBO_PAGE_SIZE = 4096

PHY_PROP = "qcom,qmp-phy-init-seq"
PHY_OFFSETS = {
    0x1578: (0x9F, 0x9C),
    0x1580: (0x3D, 0x09),
    0x1978: (0x9F, 0x9C),
    0x1980: (0x3D, 0x09),
}


def parse_dtbo(data: bytes):
    (magic, total_size, header_size, entry_size, entry_count,
     entries_off, page_size) = struct.unpack_from(">7I", data, 0)
    if magic != DTBO_MAGIC:
        raise SystemExit(f"bad DTBO magic: {magic:#x}")
    if header_size != DTBO_HEADER_SIZE or entry_size != DTBO_ENTRY_SIZE:
        raise SystemExit(f"unexpected DTBO header geometry: {header_size}/{entry_size}")
    entries = []
    for index in range(entry_count):
        off = entries_off + index * entry_size
        size, offset, dt_id, dt_rev, custom = struct.unpack_from(">5I", data, off)
        entries.append({
            "size": size,
            "offset": offset,
            "id": dt_id,
            "rev": dt_rev,
            "custom": custom,
            "blob": data[offset:offset + size],
        })
    return total_size, entries


def pack_dtbo(entries, out_path: Path):
    header_size = DTBO_HEADER_SIZE
    entry_size = DTBO_ENTRY_SIZE
    entries_off = header_size
    data_off = entries_off + entry_size * len(entries)

    records = []
    blobs = []
    cursor = data_off
    for entry in entries:
        blob = entry["blob"]
        records.append(struct.pack(">5I", len(blob), cursor,
                                   entry["id"], entry["rev"], entry["custom"]) + b"\0" * 12)
        blobs.append(blob)
        cursor += len(blob)

    total_size = cursor
    header = struct.pack(">8I", DTBO_MAGIC, total_size, header_size,
                         entry_size, len(entries), entries_off, DTBO_PAGE_SIZE, 0)
    image = bytearray(header)
    for record in records:
        image += record
    for blob in blobs:
        image += blob

    pad = (DTBO_PAGE_SIZE - len(image) % DTBO_PAGE_SIZE) % DTBO_PAGE_SIZE
    image += b"\0" * pad
    out_path.write_bytes(bytes(image))
    return total_size, len(image)


def load_fdt(data: bytes):
    return FdtBlobParse(io.BytesIO(data)).to_fdt()


def walk_nodes(node: FdtNode, path: str = ""):
    node_path = path if node.get_name() == "/" else path + "/" + node.get_name()
    yield node_path, node
    for sub in node:
        if isinstance(sub, FdtNode):
            yield from walk_nodes(sub, node_path)


def get_string_prop(node: FdtNode, name: str):
    for sub in node:
        if getattr(sub, "get_name", lambda: "")() == name and hasattr(sub, "strings"):
            return sub.strings
    return None


def find_dwc3_path(base):
    hits = []
    for path, node in walk_nodes(base.get_rootnode()):
        values = get_string_prop(node, "maximum-speed")
        if values and values[0] == "super-speed":
            hits.append((path, node))
    if len(hits) != 1:
        raise SystemExit(f"expected exactly one maximum-speed=super-speed node, found {len(hits)}: {[h[0] for h in hits]}")
    return hits[0][0]


def find_ssphy_path(base):
    hits = []
    for path, node in walk_nodes(base.get_rootnode()):
        compat = get_string_prop(node, "compatible")
        if compat and any("qcom,usb-ssphy-qmp-dp-combo" in item for item in compat):
            hits.append((path, node))
    if len(hits) != 1:
        raise SystemExit(f"expected exactly one QMP DP combo SS PHY, found {len(hits)}: {[h[0] for h in hits]}")
    return hits[0][0], hits[0][1]


def find_property(node: FdtNode, name: str):
    for sub in node:
        if getattr(sub, "get_name", lambda: "")() == name and hasattr(sub, "words"):
            return sub
    return None


def tuned_phy_words(base_words):
    words = list(base_words)
    pairs = dict(zip(words[0::2], words[1::2]))
    for offset, (old, new) in PHY_OFFSETS.items():
        if pairs.get(offset) != old:
            raise SystemExit(f"PHY offset {offset:#x}: expected stock {old:#x}, got "
                             f"{pairs.get(offset, 'missing')!r}")
        if new == old:
            raise SystemExit(f"PHY offset {offset:#x}: tuning value equals stock")
    for index in range(0, len(words), 2):
        offset = words[index]
        if offset in PHY_OFFSETS:
            words[index + 1] = PHY_OFFSETS[offset][1]
    return words


def fragment_number(node: FdtNode) -> int:
    numbers = []
    for sub in node:
        name = getattr(sub, "get_name", lambda: "")()
        if name.startswith("fragment@"):
            try:
                numbers.append(int(name.split("@", 1)[1]))
            except ValueError:
                pass
    return max(numbers, default=-1)


def append_fragment(root, name: str, target_path: str, properties):
    fragment = FdtNode(name)
    fragment.append(FdtPropertyStrings("target-path", [target_path]))
    overlay = FdtNode("__overlay__")
    for prop_name, prop_value in properties:
        if isinstance(prop_value, str):
            overlay.append(FdtPropertyStrings(prop_name, [prop_value]))
        else:
            overlay.append(FdtPropertyWords(prop_name, list(prop_value)))
    fragment.append(overlay)
    root.append(fragment)


def tokens(blob: bytes):
    header = struct.unpack_from(">10I", blob, 0)
    off_struct = header[2]
    size_struct = header[9]
    off_strings = header[3]
    pos = 0
    out = []
    while pos + 4 <= size_struct:
        start = pos
        token = struct.unpack_from(">I", blob, off_struct + pos)[0]
        pos += 4
        if token == 1:
            end = blob.find(b"\0", off_struct + pos) - off_struct
            name = blob[off_struct + pos:off_struct + end].decode("ascii", "replace")
            pos = (end + 1 + 3) & ~3
            out.append((start, token, name))
        elif token == 3:
            length, name_off = struct.unpack_from(">II", blob, off_struct + pos)
            pos += 8
            value = blob[off_struct + pos:off_struct + pos + length]
            pos += (length + 3) & ~3
            name_end = blob.find(b"\0", off_strings + name_off)
            name = blob[off_strings + name_off:name_end].decode("ascii", "replace")
            out.append((start, token, name, length, value))
        elif token in (2, 4):
            out.append((start, token))
        elif token == 9:
            out.append((start, token))
            break
        else:
            raise SystemExit(f"bad FDT token {token:#x} at structure offset {start:#x}")
    return out


def verify_prefix(stock_blob: bytes, patched_blob: bytes):
    old = tokens(stock_blob)
    new = tokens(patched_blob)
    # The root node's END_NODE/END pair moves to the very end when children are
    # appended.  Everything before that pair must be byte-for-byte stable so
    # that the existing __local_fixups__ offsets stay valid.
    if len(old) < 2 or old[-2][1] != 2 or old[-1][1] != 9:
        raise SystemExit("unexpected stock overlay tail")
    prefix_len = len(old) - 2
    if len(new) <= prefix_len:
        raise SystemExit("patched overlay did not gain tokens")
    for index in range(prefix_len):
        if new[index] != old[index]:
            raise SystemExit(f"overlay prefix changed at token {index}: "
                             f"{old[index]!r} != {new[index]!r}")
    if new[-2][1] != 2 or new[-1][1] != 9:
        raise SystemExit("patched overlay tail is not END_NODE/END")
    return prefix_len, len(new) - len(old)


def build_entry(blob: bytes, dwc3_path: str, ssphy_path: str, phy_words):
    fdt = load_fdt(blob)
    root = fdt.get_rootnode()
    base = fragment_number(root)
    if base < 0:
        raise SystemExit("overlay has no fragments")
    append_fragment(root, f"fragment@{base + 1}", dwc3_path,
                    [("maximum-speed", "super-speed-plus")])
    append_fragment(root, f"fragment@{base + 2}", ssphy_path,
                    [(PHY_PROP, phy_words)])
    patched = fdt.to_dtb()
    prefix_tokens, added_tokens = verify_prefix(blob, patched)
    return patched, prefix_tokens, added_tokens


def verify_output(path: Path, dwc3_path: str, ssphy_path: str, phy_words):
    _, entries = parse_dtbo(path.read_bytes())
    for index, entry in enumerate(entries):
        fdt = load_fdt(entry["blob"])
        max_node = None
        phy_node = None
        for frag_path, node in walk_nodes(fdt.get_rootnode()):
            if not frag_path.startswith("/fragment@"):
                continue
            target = fdt.resolve_path(frag_path + "/target-path")
            if target is None or not hasattr(target, "strings"):
                continue
            target_value = target.strings[0]
            if target_value == dwc3_path:
                max_node = fdt.resolve_path(frag_path + "/__overlay__/maximum-speed")
            elif target_value == ssphy_path:
                phy_node = fdt.resolve_path(frag_path + "/__overlay__/" + PHY_PROP)
        if max_node is None or max_node.strings[0] != "super-speed-plus":
            raise SystemExit(f"entry {index}: missing maximum-speed override")
        if phy_node is None:
            raise SystemExit(f"entry {index}: missing PHY override")
        if list(phy_node.words) != list(phy_words):
            raise SystemExit(f"entry {index}: PHY words mismatch")
        pairs = dict(zip(phy_node.words[0::2], phy_node.words[1::2]))
        for offset, (_, expected) in PHY_OFFSETS.items():
            if pairs.get(offset) != expected:
                raise SystemExit(f"entry {index}: PHY {offset:#x} != {expected:#x}")
        print(f"entry {index}: OK, {len(phy_node.words)//2} PHY pairs, "
              f"max-speed=super-speed-plus")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-dtbo", type=Path, default=STOCK_DTBO,
                        help="stock DTBO partition image")
    parser.add_argument("--base-dt", type=Path, default=BASE_DT,
                        help="stock base FDT (fdt.dtb)")
    parser.add_argument("--out", type=Path, default=OUTPUT,
                        help="output DTBO image")
    args = parser.parse_args()

    stock = args.stock_dtbo.read_bytes()
    _, entries = parse_dtbo(stock)
    if len(entries) != 2:
        raise SystemExit(f"expected 2 stock DTBO entries, found {len(entries)}")

    base = load_fdt(args.base_dt.read_bytes())
    dwc3_path = find_dwc3_path(base)
    ssphy_path, ssphy_node = find_ssphy_path(base)
    phy_prop = find_property(ssphy_node, PHY_PROP)
    if phy_prop is None:
        raise SystemExit("base DT has no qcom,qmp-phy-init-seq")
    phy_words = tuned_phy_words(phy_prop.words)

    print(f"dwc3 path: {dwc3_path}")
    print(f"ssphy path: {ssphy_path}")
    print(f"PHY pairs: {len(phy_words)//2}")

    patched_entries = []
    for index, entry in enumerate(entries):
        patched, prefix_tokens, added_tokens = build_entry(
            entry["blob"], dwc3_path, ssphy_path, phy_words)
        patched_entries.append({
            "blob": patched,
            "id": entry["id"],
            "rev": entry["rev"],
            "custom": entry["custom"],
        })
        print(f"entry {index}: {len(entry['blob'])} -> {len(patched)} bytes, "
              f"prefix tokens {prefix_tokens}, added {added_tokens}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    total, image_size = pack_dtbo(patched_entries, args.out)
    digest = hashlib.sha256(args.out.read_bytes()).hexdigest()
    print(f"written: {args.out}")
    print(f"total={total} file_size={image_size}")
    print(f"sha256={digest}")
    verify_output(args.out, dwc3_path, ssphy_path, phy_words)
    print("output verification PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
