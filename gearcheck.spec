# PyInstaller recipe for GearCheck.exe: the version you can share, which needs no Python installed.
#
# Build (GitHub does this when you publish a Release, see .github/workflows/release.yml):
#     py -3 -m pip install pyinstaller -r requirements.txt
#     py -3 -m PyInstaller gearcheck.spec
# Result: dist/GearCheck/ holding GearCheck.exe and an _internal folder (Python, Tk, the keyboard package,
# Gear Check's code, the engine's Lua files and the logo). Zip that folder to share it.
#
# "One folder" mode on purpose: the "one file" mode unpacks itself into a temp folder on every start
# (and can leave it behind after a crash). This way Gear Check never writes outside its own folder.
# Your config.ini, equipped.json and gearcheck.log are created next to GearCheck.exe (app/settings.py).

a = Analysis(
    ["gearcheck.py"],
    pathex=["."],
    datas=[
        ("engine/lua", "engine/lua"),                     # bridge.lua and the GC.* files
        ("engine/pob_headless", "engine/pob_headless"),   # runs PoB2 without its window
        ("assets/gearcheck.ico", "assets"),               # the logo, for the window
    ],
    hiddenimports=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GearCheck",
    icon="assets/gearcheck.ico",
    console=False,          # no console window
    upx=False,              # packed exes get flagged by antivirus more often
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="GearCheck",
)
