"""Il modello caricato come STEP, faccia per faccia. Girato da core.freecad.runner.

Non ricostruisce e non semplifica: i triangoli complanari tornano una faccia sola,
gli altri restano come sono. Un cerchio di Tinkercad è un poligono e nello STEP
resta un poligono. Se il solido non torna — non valido, o con un altro volume — non
si scrive niente: uno STEP sbagliato è peggio di nessuno STEP.
"""

import json
import os
import sys

sys.path.insert(0, os.environ["TEISER_REPO_ROOT"])

import FreeCAD  # noqa: E402,F401
import Mesh  # noqa: E402
import Part  # noqa: E402

from core.freecad.script import arg_path, done  # noqa: E402

SCARTO = 1e-6


def errore(testo):
    # Il codice di uscita di FreeCAD mente: a dire che è andata male è la riga che manca.
    print(testo, flush=True)
    raise SystemExit(1)


dati = json.loads(arg_path(0, "solidi").read_text())
uscita, esito = arg_path(1, "file STEP"), arg_path(2, "esito")

def solido(V, F):
    forma = Part.Shape()
    forma.makeShapeFromMesh(Mesh.Mesh([[V[i] for i in f] for f in F]).Topology, 1e-5)
    if len(forma.Shells) != 1:
        errore("una superficie del modello non si chiude")
    s = Part.Solid(forma.Shells[0])
    if s.Volume < 0:
        s.reverse()
    return s


solidi, peggio = [], 0.0
for k, s in enumerate(dati["solidi"], 1):
    # Pieni e camere li distingue chi ha misurato la mesh: qui il verso si perde.
    pieni = [solido(s["V"], F) for F in s["pieni"]]
    camere = [solido(s["V"], F) for F in s["camere"]]
    if camere:
        pieni = [p.cut(camere) for p in pieni]
    volume, tenuti = 0.0, []
    for p in pieni:
        pulito = p.removeSplitter()
        buono = pulito.isValid() and abs(pulito.Volume - p.Volume) <= SCARTO * abs(p.Volume)
        scelto = pulito if buono else p
        if not scelto.isValid():
            errore("solido %d: la superficie non forma un solido valido" % k)
        volume += scelto.Volume
        tenuti.extend(scelto.Solids)
    scarto = abs(volume - s["volume"]) / s["volume"]
    if scarto > SCARTO:
        errore("solido %d: lo STEP non ricalca il modello (scarto di volume %.2g)" % (k, scarto))
    peggio = max(peggio, scarto)
    solidi.extend(tenuti)
    print("solido %d: %d parti, %d facce, scarto di volume %.1e"
          % (k, len(tenuti), sum(len(t.Faces) for t in tenuti), scarto))

(solidi[0] if len(solidi) == 1 else Part.makeCompound(solidi)).exportStep(str(uscita))
esito.write_text(json.dumps({"solidi": len(solidi), "scarto_volume": peggio,
                             "facce": sum(len(s.Faces) for s in solidi)}))
done()
