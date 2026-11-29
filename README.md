# OnePlus 7 Pro (guacamole) ColorOS 17 — KernelSU-Next 核心編譯與刷入專案

本專案用於為 **OnePlus 7 Pro (GM1910)** 的 ColorOS 17（`4.14.357-openela-perf-g0521dc291cf1`）編譯整合 **KernelSU-Next (`legacy` 分支，Manual Hook 模式)** 的核心，並沿用原廠 `boot.img` 的 ramdisk / DTB 直接打包開機。

- **基底核心**：`LineageOS/android_kernel_oneplus_sm8150` commit `0521dc291cf10bd754fb5ff385e74875c406d577`
- **實機設定檔**：[config/guacamole_coloros17_defconfig](config/guacamole_coloros17_defconfig)（直接從實機 `/proc/config.gz` 抽出）
- **Manual Hook 修補腳本**：[scripts/apply_ksu_hooks.py](scripts/apply_ksu_hooks.py)（含 `path_umount` 4.14 移植，已對上游原始碼測試通過）
- **Boot v2 打包工具**：[scripts/repack_boot.py](scripts/repack_boot.py)（純 Python 實作，已通過原廠 `boot.img` byte-for-byte 回包驗證）

---

## 方法 A：使用 GitHub Desktop + GitHub Actions 雲端編譯（推薦，免本機 WSL），需確保磁碟空間足夠

1. 開啟 **GitHub Desktop**，選擇 **File -> Add local repository...**，選取 `D:\OnePlus7Pro-ColorOS17-KernelSU`。
2. 點選 **Publish repository** 推上你的 GitHub 帳號（建議設為 Private 或 Public 皆可）。
3. 打開 GitHub 網頁上的該儲存庫，進入 **Actions -> Build KernelSU-Next 4.14.357 Kernel**。
4. 點選 **Run workflow**（預設會以 `legacy` 分支 + Clang 23 編譯並產生 Release / Artifact），約 8–12 分鐘完成。
5. 下載編譯成品壓縮檔中的 **`Image`**（與原廠一致的不壓縮 ARM64 核心；若僅有 `Image.gz` 亦可），放到本資料夾下的：
   `D:\OnePlus7Pro-ColorOS17-KernelSU\out\Image`

---

## 方法 B：本機 WSL2 Ubuntu 編譯（若改用本機 Linux）

1. 以**系統管理員身分**開啟 PowerShell，安裝 WSL2 Ubuntu：
   ```powershell
   wsl --install -d Ubuntu-22.04
   ```
2. 進入 Ubuntu 後安裝依賴並執行：
   ```bash
   sudo apt-get update && sudo apt-get install -y bc bison build-essential ccache cpio curl flex git libelf-dev libssl-dev lld llvm python3 rsync xz-utils zip zstd
   bash /mnt/d/OnePlus7Pro-ColorOS17-KernelSU/scripts/build-ksu-wsl.sh
   ```
   編譯完成的 `Image`、`Image.gz` 與 `qca_cld3_wlan.ko` 會自動複製到 `D:\OnePlus7Pro-ColorOS17-KernelSU\out\`。

---

## 打包並刷入手機

1. 確認手機已透過 USB 連接（開機開啟 USB 偵錯，或直接停在 Fastboot 模式）。
2. **建議先做一次免寫入測試開機**（出問題只要長按電源重啟即自動恢復原核心）：
   ```powershell
   .\Flash-KernelSU.bat -TestBootOnly
   ```
3. 確認正常進入 ColorOS 且手機上安裝 **KernelSU-Next Manager APK** 能看到 `Working` / 核心版本後，再永久刷入目前槽位：
   ```powershell
   .\Flash-KernelSU.bat
   ```

> 若後續實機發現 `qca_cld3_wlan.ko` 無法載入（通常因保留相同 `LOCALVERSION="-g0521dc291cf1"` 而不會發生），可用 KernelSU 模組將編譯產出的 `qca_cld3_wlan.ko` overlay 掛載覆蓋 `/vendor/lib/modules/qca_cld3_wlan.ko`。

---

## 第 4 項修復：修復TEE、KeyMasterHalDevice、硬體認證失敗 、 Play Integrity（Bug #4）

取得 KernelSU-Next Root 後，在 KernelSU-Next Manager 依序安裝以下模組並重開機即可：
1. **Zygisk Next**（啟用 Zygisk 環境）
2. **TrickyStore** + 有效 Keybox（在 TEE/Keystore 層覆寫解鎖狀態與裝置指紋，直接處理 `KeyMasterHalDevice -10003` 與 Strong/Device Integrity）
3. **PlayIntegrityFix (PIF)**（配合通過 Play Integrity 檢測）
4. 在 KernelSU-Next App 設定頁面將不需要 Root 的銀行 App 與 Google Play Services 開啟 **Unmount modules**（本核心已移植 `path_umount` 支援核心級卸載）。
