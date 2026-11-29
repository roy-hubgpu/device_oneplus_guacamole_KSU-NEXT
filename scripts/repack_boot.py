import argparse
import hashlib
import os
import struct
import sys


BOOT_MAGIC = b"ANDROID!"
BOOT_V2_HEADER_SIZE = 1660
MAX_BOOT_PART_SIZE = 0x6000000  # 96 MiB (boot_a / boot_b on OnePlus 7 Pro)


def align_up(n: int, page_size: int) -> int:
    return ((n + page_size - 1) // page_size) * page_size


def pad_page(data: bytes, page_size: int) -> bytes:
    rem = len(data) % page_size
    if rem == 0:
        return data
    return data + (b"\x00" * (page_size - rem))


def parse_boot_v2(blob: bytes):
    if len(blob) < BOOT_V2_HEADER_SIZE:
        raise ValueError(f"Boot image too small: {len(blob)} bytes")
    if blob[:8] != BOOT_MAGIC:
        raise ValueError(f"Invalid boot magic: {blob[:8]!r}")

    (
        kernel_size,
        kernel_addr,
        ramdisk_size,
        ramdisk_addr,
        second_size,
        second_addr,
        tags_addr,
        page_size,
        header_version,
        os_version,
    ) = struct.unpack("<10I", blob[8:48])

    if header_version != 2:
        raise ValueError(f"Expected boot header_version=2, got {header_version}")

    recovery_dtbo_size, recovery_dtbo_offset, header_size, dtb_size, dtb_addr = struct.unpack(
        "<IQIIQ", blob[1632:1660]
    )
    if header_size != BOOT_V2_HEADER_SIZE:
        raise ValueError(f"Unexpected v2 header_size={header_size}")

    pos = page_size
    kernel = blob[pos : pos + kernel_size]
    pos += align_up(kernel_size, page_size)

    ramdisk = blob[pos : pos + ramdisk_size]
    pos += align_up(ramdisk_size, page_size)

    second = blob[pos : pos + second_size]
    pos += align_up(second_size, page_size)

    recovery_dtbo = blob[pos : pos + recovery_dtbo_size]
    pos += align_up(recovery_dtbo_size, page_size)

    dtb = blob[pos : pos + dtb_size]
    pos += align_up(dtb_size, page_size)

    if len(kernel) != kernel_size or len(ramdisk) != ramdisk_size or len(dtb) != dtb_size:
        raise ValueError("Truncated sections in stock boot image")

    tail = blob[pos:]
    return {
        "page_size": page_size,
        "kernel_size": kernel_size,
        "ramdisk_size": ramdisk_size,
        "second_size": second_size,
        "recovery_dtbo_size": recovery_dtbo_size,
        "recovery_dtbo_offset": recovery_dtbo_offset,
        "dtb_size": dtb_size,
        "kernel": kernel,
        "ramdisk": ramdisk,
        "second": second,
        "recovery_dtbo": recovery_dtbo,
        "dtb": dtb,
        "content_end": pos,
        "tail_all_zero": (tail == b"\x00" * len(tail)),
        "orig_id": blob[576:608],
    }


def compute_v2_id(kernel: bytes, ramdisk: bytes, second: bytes, recovery_dtbo: bytes, dtb: bytes) -> bytes:
    sha = hashlib.sha1()
    sha.update(kernel)
    sha.update(struct.pack("<I", len(kernel)))
    sha.update(ramdisk)
    sha.update(struct.pack("<I", len(ramdisk)))
    sha.update(second)
    sha.update(struct.pack("<I", len(second)))
    sha.update(recovery_dtbo)
    sha.update(struct.pack("<I", len(recovery_dtbo)))
    sha.update(dtb)
    sha.update(struct.pack("<I", len(dtb)))
    return sha.digest() + (b"\x00" * 12)


def repack(stock_boot_path: str, kernel_path: str, out_boot_path: str, max_part_size: int = MAX_BOOT_PART_SIZE):
    with open(stock_boot_path, "rb") as f:
        stock_blob = f.read()
    with open(kernel_path, "rb") as f:
        new_kernel = f.read()

    if not new_kernel:
        raise ValueError(f"New kernel image is empty: {kernel_path}")

    info = parse_boot_v2(stock_blob)
    ps = info["page_size"]

    hdr = bytearray(stock_blob[:ps])
    new_kernel_size = len(new_kernel)
    new_kernel_aligned = align_up(new_kernel_size, ps)

    # Update kernel_size (offset 8)
    struct.pack_into("<I", hdr, 8, new_kernel_size)

    # Update recovery_dtbo_offset if recovery_dtbo is present
    if info["recovery_dtbo_size"] > 0:
        new_rdtbo_off = (
            ps
            + new_kernel_aligned
            + align_up(info["ramdisk_size"], ps)
            + align_up(info["second_size"], ps)
        )
        struct.pack_into("<Q", hdr, 1636, new_rdtbo_off)

    # Recompute Android boot v2 SHA-1 id (offset 576, 32 bytes)
    new_id = compute_v2_id(
        new_kernel,
        info["ramdisk"],
        info["second"],
        info["recovery_dtbo"],
        info["dtb"],
    )
    hdr[576:608] = new_id

    parts = [
        bytes(hdr),
        pad_page(new_kernel, ps),
        pad_page(info["ramdisk"], ps),
    ]
    if info["second_size"] > 0:
        parts.append(pad_page(info["second"], ps))
    if info["recovery_dtbo_size"] > 0:
        parts.append(pad_page(info["recovery_dtbo"], ps))
    if info["dtb_size"] > 0:
        parts.append(pad_page(info["dtb"], ps))

    repacked = b"".join(parts)
    if len(repacked) > max_part_size:
        raise ValueError(
            f"Repacked boot image ({len(repacked)} bytes) exceeds partition size ({max_part_size} bytes)"
        )

    stock_len = len(stock_blob)
    if info["tail_all_zero"] and len(repacked) <= stock_len <= max_part_size:
        repacked = repacked + (b"\x00" * (stock_len - len(repacked)))

    os.makedirs(os.path.dirname(os.path.abspath(out_boot_path)), exist_ok=True)
    with open(out_boot_path, "wb") as f:
        f.write(repacked)

    print(
        f"Repacked {out_boot_path}: total={len(repacked)} bytes, "
        f"kernel={new_kernel_size} bytes (was {info['kernel_size']}), "
        f"ramdisk={info['ramdisk_size']} bytes, dtb={info['dtb_size']} bytes"
    )


def main():
    parser = argparse.ArgumentParser(description="Repack Android boot v2 image with a new Image.gz kernel.")
    parser.add_argument("stock_boot", help="Path to stock boot.img (v2)")
    parser.add_argument("kernel", help="Path to compiled Image.gz")
    parser.add_argument("out_boot", help="Output repacked boot image path")
    args = parser.parse_args()

    try:
        repack(args.stock_boot, args.kernel, args.out_boot)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
