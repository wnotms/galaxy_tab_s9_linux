"""Verify the R4 kernel against the TF release without loading any modules."""
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "bootloader"))
import dual

out = Path(sys.argv[1])
boot = out / "arch/arm64/boot"
versions = {}
for line in (out / "Module.symvers").read_text().splitlines():
    crc, name, *_ = line.split()
    versions[name] = int(crc, 16)
imports = (root / "scripts/tf-abi.tsv").read_text().splitlines()
dual.check(len(imports) == 1345, "Incomplete TF ABI snapshot")
for line in imports:
    crc, name = line.split()
    dual.check(versions.get(name) == int(crc, 16), f"TF module ABI mismatch: {name}")
print(f"TF module ABI: {len(imports)} distinct symbol/CRC pairs passed")
for name, expected in [
    ("Image", dual.LINUX_R4_IMAGE_SHA),
    ("dts/qcom/sm8550-samsung-gts9wifi.dtb", dual.LINUX_R4_DTB_SHA),
]:
    actual = dual.sha((boot / name).read_bytes())
    dual.check(actual == expected, f"Unexpected {name} SHA256: {actual} (expected {expected})")
