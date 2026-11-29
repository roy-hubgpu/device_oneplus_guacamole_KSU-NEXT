import os
import shutil
import stat
import struct
import sys
import zipfile


def verify_ko_symvers(ko_path: str, symvers_path: str) -> None:
    with open(ko_path, "rb") as f:
        ko = f.read()

    if ko[:4] != b"\x7fELF" or ko[4] != 2 or ko[5] != 1:
        raise ValueError(f"Not a 64-bit little-endian ELF kernel module: {ko_path}")

    e_shoff = struct.unpack_from("<Q", ko, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", ko, 58)
    sections = [
        struct.unpack_from("<IIQQQQIIQQ", ko, e_shoff + i * e_shentsize)
        for i in range(e_shnum)
    ]
    shstr_off, shstr_size = sections[e_shstrndx][4], sections[e_shstrndx][5]
    shstrtab = ko[shstr_off : shstr_off + shstr_size]

    ver_sec = None
    vermagic = None
    for sec in sections:
        end = shstrtab.find(b"\x00", sec[0])
        sname = shstrtab[sec[0] : end].decode("utf-8", errors="replace")
        if sname == "__versions":
            ver_sec = ko[sec[4] : sec[4] + sec[5]]
        elif sname == ".modinfo":
            modinfo = ko[sec[4] : sec[4] + sec[5]]
            for item in modinfo.split(b"\x00"):
                if item.startswith(b"vermagic="):
                    vermagic = item.decode("utf-8", errors="replace")

    if ver_sec is None or len(ver_sec) % 64 != 0:
        raise ValueError(f"Missing or malformed __versions section in {ko_path}")

    symvers = {}
    with open(symvers_path, "r", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2:
                symvers[parts[1]] = int(parts[0], 16) & 0xFFFFFFFF

    matched = 0
    missing = []
    mismatched = []
    total = len(ver_sec) // 64
    for i in range(total):
        entry = ver_sec[i * 64 : (i + 1) * 64]
        crc32 = struct.unpack_from("<Q", entry, 0)[0] & 0xFFFFFFFF
        sym = entry[8:64].split(b"\x00", 1)[0].decode("utf-8", errors="replace")
        if not sym:
            continue
        if sym not in symvers:
            missing.append((sym, hex(crc32)))
        elif symvers[sym] != crc32:
            mismatched.append((sym, hex(crc32), hex(symvers[sym])))
        else:
            matched += 1

    print(f"Verified {os.path.basename(ko_path)}: {vermagic}")
    print(
        f"MODVERSIONS CRC check: total={total}, matched={matched}, "
        f"missing={len(missing)}, mismatched={len(mismatched)}"
    )
    if missing or mismatched:
        if missing:
            print("MISSING:", missing[:20], file=sys.stderr)
        if mismatched:
            print("MISMATCHED:", mismatched[:20], file=sys.stderr)
        raise RuntimeError("Kernel module MODVERSIONS CRC verification failed!")


def add_bytes(zf: zipfile.ZipFile, arcname: str, data: bytes, mode: int) -> None:
    zi = zipfile.ZipInfo(arcname)
    zi.create_system = 3  # Unix
    zi.external_attr = ((stat.S_IFREG | mode) & 0xFFFF) << 16
    zi.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(zi, data)


def build_ksu_module_zip(dist_dir: str, out_zip: str, has_gspca: bool) -> None:
    module_prop = (
        "id=op7p_coloros17_ksun_wlan\n"
        "name=OnePlus 7 Pro ColorOS 17 KernelSU-Next Wi-Fi\n"
        "version=v1.0\n"
        "versionCode=1\n"
        "author=Antigravity\n"
        "description=Systemlessly bind-mounts matching 4.14.357 KernelSU-Next qca_cld3_wlan.ko without modifying /vendor\n"
    ).encode("utf-8")

    customize_sh = (
        "#!/system/bin/sh\n"
        "ui_print \"- Setting permissions for OnePlus 7 Pro ColorOS 17 KernelSU-Next Wi-Fi module...\"\n"
        "set_perm_recursive \"$MODPATH\" 0 0 0755 0644\n"
        "for ko in qca_cld3_wlan.ko gspca_main.ko; do\n"
        "  if [ -f \"$MODPATH/$ko\" ]; then\n"
        "    set_perm \"$MODPATH/$ko\" 0 0 0644 u:object_r:vendor_file:s0\n"
        "    if [ -f \"/vendor/lib/modules/$ko\" ]; then\n"
        "      mount -o bind \"$MODPATH/$ko\" \"/vendor/lib/modules/$ko\" 2>/dev/null || true\n"
        "    fi\n"
        "  fi\n"
        "done\n"
        "chmod 0755 \"$MODPATH/post-fs-data.sh\" \"$MODPATH/service.sh\"\n"
        "if ! grep -q '^wlan ' /proc/modules 2>/dev/null; then\n"
        "  ui_print \"- Loading matching qca_cld3_wlan.ko immediately...\"\n"
        "  insmod \"$MODPATH/qca_cld3_wlan.ko\" 2>/dev/null || true\n"
        "fi\n"
    ).encode("utf-8")

    post_fs_data_sh = (
        "#!/system/bin/sh\n"
        "MODDIR=${0%/*}\n"
        "for ko in qca_cld3_wlan.ko gspca_main.ko; do\n"
        "  if [ -f \"$MODDIR/$ko\" ] && [ -f \"/vendor/lib/modules/$ko\" ]; then\n"
        "    chcon u:object_r:vendor_file:s0 \"$MODDIR/$ko\" 2>/dev/null || true\n"
        "    umount \"/vendor/lib/modules/$ko\" 2>/dev/null || true\n"
        "    mount -o bind \"$MODDIR/$ko\" \"/vendor/lib/modules/$ko\"\n"
        "  fi\n"
        "done\n"
    ).encode("utf-8")

    service_sh = (
        "#!/system/bin/sh\n"
        "MODDIR=${0%/*}\n"
        "if ! grep -q '^wlan ' /proc/modules 2>/dev/null; then\n"
        "  insmod /vendor/lib/modules/qca_cld3_wlan.ko 2>/dev/null || insmod \"$MODDIR/qca_cld3_wlan.ko\" 2>/dev/null || true\n"
        "fi\n"
    ).encode("utf-8")

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        add_bytes(zf, "module.prop", module_prop, 0o644)
        add_bytes(zf, "customize.sh", customize_sh, 0o755)
        add_bytes(zf, "post-fs-data.sh", post_fs_data_sh, 0o755)
        add_bytes(zf, "service.sh", service_sh, 0o755)
        with open(os.path.join(dist_dir, "qca_cld3_wlan.ko"), "rb") as f:
            add_bytes(zf, "qca_cld3_wlan.ko", f.read(), 0o644)
        if has_gspca:
            with open(os.path.join(dist_dir, "gspca_main.ko"), "rb") as f:
                add_bytes(zf, "gspca_main.ko", f.read(), 0o644)

    print(f"Created KernelSU-Next Wi-Fi module: {out_zip} ({os.path.getsize(out_zip)} bytes)")


def main() -> None:
    if len(sys.argv) < 4 or len(sys.argv) > 5:
        print(
            "Usage: python package_wlan_module.py <wlan_ko_path> <symvers_path> <dist_dir> [gspca_ko_path]",
            file=sys.stderr,
        )
        sys.exit(1)

    wlan_ko_path = sys.argv[1]
    symvers_path = sys.argv[2]
    dist_dir = os.path.abspath(sys.argv[3])
    gspca_ko_path = sys.argv[4] if len(sys.argv) == 5 and sys.argv[4].strip() else None

    if not os.path.isfile(wlan_ko_path) or os.path.getsize(wlan_ko_path) == 0:
        raise FileNotFoundError(f"Missing or empty wlan module: {wlan_ko_path}")
    if not os.path.isfile(symvers_path):
        raise FileNotFoundError(f"Missing Module.symvers: {symvers_path}")

    os.makedirs(dist_dir, exist_ok=True)
    dst_wlan = os.path.join(dist_dir, "qca_cld3_wlan.ko")
    shutil.copy2(wlan_ko_path, dst_wlan)

    verify_ko_symvers(dst_wlan, symvers_path)

    has_gspca = False
    if gspca_ko_path and os.path.isfile(gspca_ko_path) and os.path.getsize(gspca_ko_path) > 0:
        shutil.copy2(gspca_ko_path, os.path.join(dist_dir, "gspca_main.ko"))
        has_gspca = True

    out_zip = os.path.join(dist_dir, "OnePlus7Pro-ColorOS17-KSUN-WiFi-Module.zip")
    build_ksu_module_zip(dist_dir, out_zip, has_gspca)


if __name__ == "__main__":
    main()
