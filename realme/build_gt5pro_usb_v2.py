"""Build a GT5 Pro DTBO using the stock overlay's target-phandle convention.

v1 appended target-path fragments after __local_fixups__; the GT5 Pro
bootloader rejected that layout.  v2 inserts the fragment before __symbols__
and targets nodes through the stock __fixups__ table instead.

The speed-only variant (--mode speed) boots and reports super-speed-plus.
The PHY variant (--mode full) makes ABL fall back to fastboot; it is kept for
experiments only.
"""

from __future__ import annotations

import argparse
import hashlib
import struct
from pathlib import Path

import build_gt5pro_usb_calibrated as base
from pyfdt.pyfdt import FdtNode, FdtPropertyStrings, FdtPropertyWords


ROOT = Path(__file__).resolve().parent
STOCK_DTBO = ROOT / "dtbo_a.img"
BASE_DT = ROOT / "fdt.dtb"


def child_name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def find_fixup(fdt, name: str):
    node = fdt.resolve_path("/__fixups__")
    if node is None:
        raise SystemExit("overlay has no __fixups__ node")
    for prop in node:
        if getattr(prop, "get_name", lambda: "")() == name:
            if not hasattr(prop, "strings"):
                raise SystemExit(f"__fixups__/{name} is not a string property")
            return prop
    return None


def append_fixup(fdt, symbol: str, fragment_path: str):
    prop = find_fixup(fdt, symbol)
    if prop is None:
        raise SystemExit(f"__fixups__ has no symbol {symbol}")
    entry = fragment_path + ":target:0"
    if entry not in prop.strings:
        prop.strings.append(entry)


def build_entry(blob: bytes, mode: str, dwc3_path: str,
                ssphy_path: str, phy_words):
    fdt = base.load_fdt(blob)
    root = fdt.get_rootnode()
    max_frag = base.fragment_number(root)
    sym_idx = None
    for index, sub in enumerate(root.subdata):
        if getattr(sub, "get_name", lambda: "")() == "__symbols__":
            sym_idx = index
            break
    if sym_idx is None:
        raise SystemExit("overlay has no __symbols__ node")

    frag1_no = max_frag + 1
    frag1 = FdtNode(f"fragment@{frag1_no}")
    frag1.append(FdtPropertyWords("target", [0xFFFFFFFF]))
    ov1 = FdtNode("__overlay__")
    child = FdtNode(child_name(dwc3_path))
    child.append(FdtPropertyStrings("maximum-speed", ["super-speed-plus"]))
    ov1.append(child)
    frag1.append(ov1)
    append_fixup(fdt, "usb0", f"/fragment@{frag1_no}")

    new_frags = [frag1]
    if mode == "full":
        frag2_no = max_frag + 2
        frag2 = FdtNode(f"fragment@{frag2_no}")
        frag2.append(FdtPropertyWords("target", [0xFFFFFFFF]))
        ov2 = FdtNode("__overlay__")
        ov2.append(FdtPropertyWords(base.PHY_PROP, list(phy_words)))
        frag2.append(ov2)
        append_fixup(fdt, "usb_qmp_dp_phy", f"/fragment@{frag2_no}")
        new_frags.append(frag2)

    root.subdata[sym_idx:sym_idx] = new_frags
    return fdt.to_dtb(), frag1_no, (frag1_no + 1 if mode == "full" else None)


def verify_entry(blob: bytes, mode: str, frag1_no: int, frag2_no, dwc3_path: str,
                 ssphy_path: str, phy_words):
    fdt = base.load_fdt(blob)
    frag1 = fdt.resolve_path(f"/fragment@{frag1_no}")
    if frag1 is None:
        raise SystemExit(f"missing fragment@{frag1_no}")
    target1 = fdt.resolve_path(f"/fragment@{frag1_no}/target")
    if target1 is None or list(target1.words) != [0xFFFFFFFF]:
        raise SystemExit(f"fragment@{frag1_no} target is not an external fixup")
    child = fdt.resolve_path(
        f"/fragment@{frag1_no}/__overlay__/{child_name(dwc3_path)}/maximum-speed")
    if child is None or child.strings[0] != "super-speed-plus":
        raise SystemExit(f"fragment@{frag1_no} missing maximum-speed override")

    if mode == "full":
        frag2 = fdt.resolve_path(f"/fragment@{frag2_no}")
        if frag2 is None:
            raise SystemExit(f"missing fragment@{frag2_no}")
        target2 = fdt.resolve_path(f"/fragment@{frag2_no}/target")
        if target2 is None or list(target2.words) != [0xFFFFFFFF]:
            raise SystemExit(f"fragment@{frag2_no} target is not an external fixup")
        prop = fdt.resolve_path(
            f"/fragment@{frag2_no}/__overlay__/{base.PHY_PROP}")
        if prop is None or list(prop.words) != list(phy_words):
            raise SystemExit(f"fragment@{frag2_no} PHY words mismatch")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-dtbo", type=Path, default=STOCK_DTBO)
    parser.add_argument("--base-dt", type=Path, default=BASE_DT)
    parser.add_argument("--mode", choices=("speed", "full"), default="speed")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    stock = args.stock_dtbo.read_bytes()
    _, entries = base.parse_dtbo(stock)
    if len(entries) != 2:
        raise SystemExit(f"expected 2 stock entries, got {len(entries)}")
    if args.mode == "full":
        print("WARNING: PHY override is rejected by the GT5 Pro bootloader "
              "(fastboot fallback); use --mode speed")

    base_fdt = base.load_fdt(args.base_dt.read_bytes())
    dwc3_path = base.find_dwc3_path(base_fdt)
    ssphy_path = None
    phy_words = None
    if args.mode == "full":
        ssphy_path, ssphy_node = base.find_ssphy_path(base_fdt)
        phy_prop = base.find_property(ssphy_node, base.PHY_PROP)
        if phy_prop is None:
            raise SystemExit("base DT has no PHY init sequence")
        phy_words = base.tuned_phy_words(phy_prop.words)

    patched_entries = []
    for index, entry in enumerate(entries):
        patched, frag1_no, frag2_no = build_entry(
            entry["blob"], args.mode, dwc3_path, ssphy_path, phy_words)
        verify_entry(patched, args.mode, frag1_no, frag2_no, dwc3_path,
                     ssphy_path, phy_words)
        patched_entries.append({
            "blob": patched,
            "id": entry["id"],
            "rev": entry["rev"],
            "custom": entry["custom"],
        })
        print(f"entry {index}: {len(entry['blob'])} -> {len(patched)} bytes, "
              f"fragment@{frag1_no}" +
              (f", fragment@{frag2_no}" if frag2_no else ""))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    total, file_size = base.pack_dtbo(patched_entries, args.out)
    digest = hashlib.sha256(args.out.read_bytes()).hexdigest()
    print(f"written: {args.out}")
    print(f"mode={args.mode} total={total} file_size={file_size}")
    print(f"sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
