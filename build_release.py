"""РЎР±РѕСЂРєР° Р°СЂС‚РµС„Р°РєС‚РѕРІ SkyDock 1.0.6: ZIP (onedir) + РѕРґРёРЅРѕС‡РЅС‹Р№ EXE (onefile)."""

import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)
DIST = ROOT / "dist"
OUT = ROOT / "release"
VERSION = "1.0.6"
COMMON = [
    # --noconsole РѕР±СЏР·Р°С‚РµР»РµРЅ: Р±РµР· РЅРµРіРѕ СЂСЏРґРѕРј СЃ РґРѕРєРѕРј РѕС‚РєСЂС‹РІР°РµС‚СЃСЏ С‡С‘СЂРЅРѕРµ РѕРєРЅРѕ
    # РєРѕРЅСЃРѕР»Рё, Рё Р·Р°РєСЂС‹С‚РёРµ СЌС‚РѕРіРѕ РѕРєРЅР° Р·Р°РІРµСЂС€Р°РµС‚ РїСЂРёР»РѕР¶РµРЅРёРµ.
    "--noconfirm", "--noconsole", "--noupx", "--name", "SkyDock",
    "--icon", "assets/app.ico", "--version-file", "version_info.txt",
    "--add-data", "assets;assets",
    "--hidden-import", "win32com.client",
    "--collect-submodules", "psutil",
    "--collect-submodules", "win32com",
]


def run(args, label):
    print(f"=== {label} ===", flush=True)
    result = subprocess.run(args, cwd=ROOT)
    if result.returncode != 0:
        sys.exit(f"РЎР‘РћР™: {label} (РєРѕРґ {result.returncode})")


def check_no_console(exe: Path) -> None:
    """РЈР±РµРґРёС‚СЊСЃСЏ, С‡С‚Рѕ .exe СЃРѕР±СЂР°РЅ РєР°Рє GUI-РїСЂРёР»РѕР¶РµРЅРёРµ (Subsystem=2), Р° РЅРµ РєРѕРЅСЃРѕР»СЊРЅРѕРµ (3)."""
    data = exe.read_bytes()[:1024]
    pe_offset = int.from_bytes(data[0x3C:0x40], "little")
    # PE\0\0 + COFF header (20 Р±Р°Р№С‚) + Optional header, Subsystem РЅР° СЃРјРµС‰РµРЅРёРё 68.
    subsystem = int.from_bytes(data[pe_offset + 24 + 68:pe_offset + 24 + 70], "little")
    if subsystem != 2:
        sys.exit(f"{exe.name}: Subsystem={subsystem}, РѕР¶РёРґР°Р»СЃСЏ 2 (Windows GUI). "
                 "РџСЂРѕРІРµСЂСЊС‚Рµ С„Р»Р°Рі --noconsole РІ COMMON.")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for path in (ROOT / "build", DIST):
        shutil.rmtree(path, ignore_errors=True)

    # 1. onedir -> ZIP (РѕС‚РґРµР»СЊРЅС‹Р№ workpath, С‡С‚РѕР±С‹ РЅРµ С‚СЂРѕРіР°С‚СЊ СЂРµР·СѓР»СЊС‚Р°С‚ onefile)
    run([str(PY), "-m", "PyInstaller", "--onedir", "--clean",
         "--distpath", str(DIST), "--workpath", str(ROOT / "build" / "onedir"),
         *COMMON, "main.py"], "onedir")
    folder = DIST / "SkyDock"
    if not (folder / "SkyDock.exe").exists():
        sys.exit("РќРµС‚ dist/SkyDock/SkyDock.exe")
    check_no_console(folder / "SkyDock.exe")
    archive = OUT / f"SkyDock-{VERSION}-win64.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file in sorted(folder.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(DIST))
    print(f"ZIP: {archive} ({archive.stat().st_size / 1e6:.1f} РњР‘)")

    # 2. onefile -> РѕРґРёРЅРѕС‡РЅС‹Р№ EXE (СЃРІРѕР№ РєР°С‚Р°Р»РѕРі dist/onefile)
    single_dir = DIST / "onefile"
    run([str(PY), "-m", "PyInstaller", "--onefile", "--clean",
         "--distpath", str(single_dir), "--workpath", str(ROOT / "build" / "onefile"),
         *COMMON, "main.py"], "onefile")
    single = single_dir / "SkyDock.exe"
    if not single.exists():
        sys.exit("РќРµС‚ dist/onefile/SkyDock.exe")
    check_no_console(single)
    exe_target = OUT / f"SkyDock-{VERSION}.exe"
    shutil.copy2(single, exe_target)
    print(f"EXE: {exe_target} ({exe_target.stat().st_size / 1e6:.1f} РњР‘)")

    print("\n=== SHA256 ===")
    for path in (archive, exe_target):
        print(f"{sha256(path)}  {path.name}")


if __name__ == "__main__":
    main()
