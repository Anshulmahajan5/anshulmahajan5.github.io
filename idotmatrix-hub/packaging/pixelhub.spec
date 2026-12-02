# PyInstaller recipe: builds dist/PixelHub/PixelHub.exe (a folder app - no Python needed).
# Run from the idotmatrix-hub folder:  pyinstaller packaging/pixelhub.spec --noconfirm
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

hidden = (
    collect_submodules("hub")
    + collect_submodules("idotmatrix")
    + collect_submodules("bleak")
    + collect_submodules("winrt")
    + collect_submodules("webview")
    + collect_submodules("slack_sdk")
    + ["pystray._win32", "pynvml", "certifi"]
)
datas = (
    [(os.path.join(ROOT, "hub", "static"), os.path.join("hub", "static")),
     (os.path.join(ROOT, "extras"), "extras")]
    + collect_data_files("googleapiclient")
    + collect_data_files("certifi")
    + collect_data_files("webview")
)

a = Analysis(
    [os.path.join(ROOT, "PixelHub.pyw")],
    pathex=[ROOT],
    hiddenimports=hidden,
    datas=datas,
    excludes=["tkinter", "matplotlib", "numpy"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PixelHub",
    console=False,  # a real app: no black console window
    icon=os.path.join(SPECPATH, "pixelhub.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="PixelHub")
