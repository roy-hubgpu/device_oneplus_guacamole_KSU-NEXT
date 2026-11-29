#!/usr/bin/env bash
set -euo pipefail

# Local WSL2 / Ubuntu 22.04+ build script for OnePlus 7 Pro (guacamole) ColorOS 17 KernelSU-Next
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_DIR=$(dirname "$SCRIPT_DIR")
WORK_DIR=${WORK_DIR:-"$HOME/op7p-ksu-build"}
KSU_BRANCH=${KSU_BRANCH:-"legacy"}
KSU_COMMIT=${KSU_COMMIT:-"e5f5ec998d"}
CLANG_URL=${CLANG_URL:-"https://github.com/ZyCromerZ/Clang/releases/download/23.0.0git-20260130-release/Clang-23.0.0git-20260130.tar.gz"}

echo "=== Working directory: $WORK_DIR ==="
mkdir -p "$WORK_DIR"
cd "$WORK_DIR"

if ! command -v clang >/dev/null 2>&1 || ! command -v ld.lld >/dev/null 2>&1; then
  if [ ! -d "$WORK_DIR/clang" ]; then
    echo "Downloading prebuilt Clang toolchain..."
    mkdir -p "$WORK_DIR/clang"
    curl -fL --retry 3 "$CLANG_URL" -o "$WORK_DIR/clang.tar.gz"
    tar -xzf "$WORK_DIR/clang.tar.gz" -C "$WORK_DIR/clang"
    rm -f "$WORK_DIR/clang.tar.gz"
  fi
  CLANG_PATH=$(find "$WORK_DIR/clang" -maxdepth 4 \( -type f -o -type l \) -name clang | head -n 1)
  test -n "$CLANG_PATH" && test -x "$CLANG_PATH"
  CLANG_BIN=$(dirname "$CLANG_PATH")
  echo "Detected Clang bin dir: $CLANG_BIN"
  for tool in clang ld.lld llvm-ar llvm-nm llvm-objcopy llvm-objdump llvm-strip; do
    test -x "$CLANG_BIN/$tool" || { echo "Missing tool: $CLANG_BIN/$tool" >&2; exit 1; }
  done
  export PATH="$CLANG_BIN:$PATH"
fi

if [ ! -d "$WORK_DIR/kernel_src" ]; then
  git clone https://github.com/LineageOS/android_kernel_oneplus_sm8150.git "$WORK_DIR/kernel_src"
fi
cd "$WORK_DIR/kernel_src"
git fetch origin
git checkout -f 0521dc291cf10bd754fb5ff385e74875c406d577
git reset --hard 0521dc291cf10bd754fb5ff385e74875c406d577

rm -rf KernelSU-Next drivers/kernelsu
git clone -b "$KSU_BRANCH" https://github.com/KernelSU-Next/KernelSU-Next.git KernelSU-Next
git -C KernelSU-Next checkout "$KSU_COMMIT"
if grep -q '^#define KERNEL_SU_UAPI_VERSION 6$' KernelSU-Next/uapi/supercall.h; then
  sed -i 's/^#define KERNEL_SU_UAPI_VERSION 6$/#define KERNEL_SU_UAPI_VERSION 5/' KernelSU-Next/uapi/supercall.h
fi
grep -q '^#define KERNEL_SU_UAPI_VERSION 5$' KernelSU-Next/uapi/supercall.h
ln -s ../KernelSU-Next/kernel drivers/kernelsu
grep -q "kernelsu" drivers/Makefile || printf '\nobj-$(CONFIG_KSU) += kernelsu/\n' >> drivers/Makefile
grep -q 'drivers/kernelsu/Kconfig' drivers/Kconfig || sed -i '/^endmenu$/i source "drivers/kernelsu/Kconfig"' drivers/Kconfig

python3 "$REPO_DIR/scripts/apply_ksu_hooks.py" .

mkdir -p out
cp "$REPO_DIR/config/guacamole_coloros17_defconfig" out/.config
sed -i '/^CONFIG_LOCALVERSION=/d;/^CONFIG_LOCALVERSION_AUTO=/d;/^CONFIG_KSU/d;/^# CONFIG_KSU/d' out/.config
cat >> out/.config << 'EOF'
CONFIG_LOCALVERSION="-perf"
# CONFIG_LOCALVERSION_AUTO is not set
CONFIG_KSU=y
CONFIG_KSU_MANUAL_HOOK=y
# CONFIG_KSU_DEBUG is not set
# CONFIG_KSU_DISABLE_MANAGER is not set
# CONFIG_KSU_DISABLE_POLICY is not set
EOF

make O=out ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- CC=clang LD=ld.lld LLVM=1 LLVM_IAS=1 olddefconfig
make -j"$(nproc)" \
  O=out \
  ARCH=arm64 \
  LOCALVERSION="-g0521dc291cf1" \
  CC=clang \
  LD=ld.lld \
  AR=llvm-ar \
  NM=llvm-nm \
  OBJCOPY=llvm-objcopy \
  OBJDUMP=llvm-objdump \
  STRIP=llvm-strip \
  CROSS_COMPILE=aarch64-linux-gnu- \
  CROSS_COMPILE_ARM32=arm-linux-gnueabi- \
  LLVM=1 \
  LLVM_IAS=1 \
  KSU_VERSION_OVERRIDE=33355 \
  KSU_VERSION_TAG_OVERRIDE=v3.4.2 \
  Image Image.gz modules

strings out/vmlinux | grep -m1 '4\.14\.357-openela-perf-g0521dc291cf1'
llvm-nm out/vmlinux | grep -E 'ksu_handle_sys_reboot|kernelsu_init' | head -n 10

mkdir -p "$REPO_DIR/out"
cp out/arch/arm64/boot/Image "$REPO_DIR/out/"
cp out/arch/arm64/boot/Image.gz "$REPO_DIR/out/"
WLAN_KO=$(find out -type f \( -name 'wlan.ko' -o -name 'qca_cld3_wlan.ko' \) | head -n 1)
test -n "$WLAN_KO" && test -s "$WLAN_KO"
GSPCA_KO=$(find out -type f -name 'gspca_main.ko' | head -n 1 || true)
python3 "$REPO_DIR/scripts/package_wlan_module.py" "$WLAN_KO" "out/Module.symvers" "$REPO_DIR/out" "$GSPCA_KO"

echo "DONE! Kernel output copied to $REPO_DIR/out/"
