# pyinstaller desktop/app.spec   (dalla radice, dopo `npm run build` in webapp/frontend)
import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

RADICE = Path(SPECPATH).parent
NOME = "Disegno quotato"
VERSIONE = "1.0.0"
MAC = sys.platform == "darwin"
#: «Developer ID Application: …»; vuota, l'app non è firmata.
FIRMA = os.environ.get("FIRMA_MAC") or None

# FreeCAD, dove c'è, esegue i nostri script da file: i sorgenti viaggiano con l'app.
dati = [(str(f), str(f.parent.relative_to(RADICE)))
        for cartella in ("core", "parts", "cad", "tools")
        for f in (RADICE / cartella).rglob("*") if f.suffix in (".py", ".json")]
dati.append((str(RADICE / "webapp/frontend/dist"), "webapp/frontend/dist"))

a = Analysis(
    [str(RADICE / "desktop/avvio.py")], pathex=[str(RADICE)], datas=dati,
    hiddenimports=[*collect_submodules("webapp.backend"), *collect_submodules("core"),
                   *collect_submodules("parts"), *collect_submodules("uvicorn"), "manifold3d"],
    excludes=["tkinter", "pytest", "FreeCAD", "PIL", "matplotlib", "IPython"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, [("X utf8", None, "OPTION")], exclude_binaries=True, name=NOME, console=False,
    codesign_identity=FIRMA,
    icon=str(RADICE / ("desktop/icona.icns" if MAC else "desktop/icona.ico")),
)
insieme = COLLECT(exe, a.binaries, a.datas, name=NOME)
if MAC:
    BUNDLE(insieme, name=f"{NOME}.app", icon=str(RADICE / "desktop/icona.icns"),
           bundle_identifier="it.disegnoquotato.app", version=VERSIONE,
           info_plist={"CFBundleDisplayName": NOME, "CFBundleDevelopmentRegion": "it",
                       "NSHighResolutionCapable": True, "NSRequiresAquaSystemAppearance": False,
                       "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}})
