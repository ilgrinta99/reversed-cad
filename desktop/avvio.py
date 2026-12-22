"""L'app da installare: il portale di sempre, in una finestra sua.

Il motore gira in questo stesso processo e ascolta solo su questo computer, su una
porta libera scelta dal sistema. I disegni stanno nella cartella dati dell'utente.

    avvio                      apre la finestra
    avvio --prova FILE [PDF]   disegna FILE senza finestra ed esce: serve a chi costruisce
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

NOME = "Disegno quotato"


def cartella_dati(piattaforma: str = sys.platform, env=os.environ) -> Path:
    if scelta := env.get("DISEGNO_DATI"):
        return Path(scelta)
    casa = Path(env.get("HOME") or Path.home())
    if piattaforma == "darwin":
        return casa / "Library" / "Application Support" / NOME
    if piattaforma == "win32":
        return Path(env.get("LOCALAPPDATA") or casa) / NOME
    return Path(env.get("XDG_DATA_HOME") or casa / ".local" / "share") / NOME


def prepara(dati: Path) -> None:
    """Prima di importare il motore, che i percorsi li legge dall'ambiente."""
    dati.mkdir(parents=True, exist_ok=True)
    os.environ["TEISER_DB_PATH"] = str(dati / "disegni.db")
    os.environ["TEISER_RUNS_DIR"] = str(dati / "disegni")
    # Senza terminale stdout non c'è, e chi prova a scriverci si ferma.
    if sys.stdout is None or sys.stderr is None:
        registro = open(dati / "registro.txt", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or registro
        sys.stderr = sys.stderr or registro


class Motore:
    def __init__(self) -> None:
        import uvicorn
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        from webapp.backend.app.main import app

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        # Una pagina web qualsiasi non deve potersi spacciare per questa.
        protetta = TrustedHostMiddleware(app, allowed_hosts=["127.0.0.1"])
        self.server = uvicorn.Server(uvicorn.Config(protetta, log_config=None, lifespan="on"))
        self.filo = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)

    def __enter__(self) -> "Motore":
        self.filo.start()
        fine = time.monotonic() + 60
        while not self.server.started:
            if not self.filo.is_alive() or time.monotonic() > fine:
                raise RuntimeError("Il motore dei disegni non è partito.")
            time.sleep(0.05)
        return self

    def __exit__(self, *_) -> None:
        self.server.should_exit = True
        self.filo.join(5)


def finestra() -> None:
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = True
    with Motore() as m:
        webview.create_window(NOME, m.url, width=1360, height=900, min_size=(420, 560))
        webview.start()
    # Un disegno a metà non deve tenere vivo il processo a finestra chiusa.
    os._exit(0)


def _chiedi(url: str, dati: bytes | None = None, tipo: str = "application/json"):
    r = urllib.request.Request(url, data=dati, headers={"Content-Type": tipo})
    with urllib.request.urlopen(r, timeout=60) as risposta:
        return risposta.read()


def prova(mesh: Path, pdf: Path | None) -> dict:
    """Il giro completo come lo fa la pagina: carica, disegna, scarica il PDF."""
    with Motore() as m:
        pagina = _chiedi(m.url).decode()
        salute = json.loads(_chiedi(f"{m.url}/api/health"))
        confine = uuid.uuid4().hex
        corpo = (f'--{confine}\r\nContent-Disposition: form-data; name="mesh"; filename="{mesh.name}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n").encode() + mesh.read_bytes() \
            + f"\r\n--{confine}--\r\n".encode()
        run = json.loads(_chiedi(f"{m.url}/api/runs", corpo, f"multipart/form-data; boundary={confine}"))["id"]
        job = json.loads(_chiedi(f"{m.url}/api/runs/{run}/jobs/draw", b""))["id"]
        fine = time.monotonic() + 300
        while (stato := json.loads(_chiedi(f"{m.url}/api/jobs/{job}")))["state"] not in ("succeeded", "failed"):
            if time.monotonic() > fine:
                raise RuntimeError("il disegno non è finito in 5 minuti")
            time.sleep(0.2)
        if stato["state"] == "failed":
            raise RuntimeError(stato["error"])
        riepilogo = json.loads(_chiedi(f"{m.url}/api/runs/{run}/summary"))
        file = _chiedi(f"{m.url}/api/runs/{run}/artifacts/drawing.pdf")
        if pdf:
            pdf.write_bytes(file)
        return {"stato": riepilogo["stato"], "fogli": riepilogo["fogli"], "frasi": riepilogo["frasi"],
                "motivi": riepilogo["motivi"], "pagina": 'id="root"' in pagina,
                "pdf": file[:4] == b"%PDF", "utf8": bool(sys.flags.utf8_mode),
                "freecad": bool(salute["freecad"])}


def main(argv: list[str]) -> int:
    prepara(cartella_dati())
    if argv[:1] != ["--prova"]:
        finestra()
        return 0
    esito = prova(Path(argv[1]), Path(argv[2]) if len(argv) > 2 else None)
    testo = json.dumps(esito, ensure_ascii=False, indent=2)
    print(testo)
    # Su Windows un'app senza terminale non stampa niente: l'esito va anche su file.
    (cartella_dati() / "prova.json").write_text(testo, encoding="utf-8")
    return 0 if esito["stato"] == "pronto" and esito["pdf"] and esito["pagina"] else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.exit(main(sys.argv[1:]))
