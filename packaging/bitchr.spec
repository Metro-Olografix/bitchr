# PyInstaller spec: one executable, `bitchr`, with Python and every dependency.
#   pyinstaller --clean --noconfirm packaging/bitchr.spec
#
# RNS finds its own modules by globbing *.py files next to its __init__.py
# (RNS/__init__.py, RNS/Interfaces/__init__.py), so its sources go in as data
# besides the frozen modules. The logos are found next to bitchr/ui/logo.py.
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

hidden = collect_submodules("RNS") + collect_submodules("bitchr")
datas = collect_data_files("RNS", include_py_files=True)
datas += [(os.path.join(ROOT, "bitchr", "logos"), os.path.join("bitchr", "logos"))]

a = Analysis(
    [os.path.join(ROOT, "packaging", "entry.py")],
    pathex=[ROOT],
    hiddenimports=hidden,
    datas=datas,
    excludes=["tkinter", "pytest", "pyte"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="bitchr",
    console=True,
    strip=False,
    upx=False,
)
