"""Che cosa disegnare di un pezzo: quali viste, e quale misura in quale vista.

La regola è una sola: **ogni misura deve stare in una vista che la mostra, e in una
sola**. Le viste non si scelgono da una lista fissa: si parte dalle tre principali
e si aggiungono viste e sezioni finché c'è qualcosa che non si vede. Quello che
resta fuori comunque non sparisce: esce in `scoperti`, e la tavola non è pronta.

Qui non si disegna niente e non si sa niente di fogli: `quotatura.py` impagina.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

from core.drafting.vista import DIREZIONI, Ripresa, punti_primitiva, riferimento
from core.mesh.forme import Forma, riconosci
from core.mesh.misure import RIUNITI, STESSO, Elemento, Misure

NOMI = {
    "fronte": "VISTA FRONTALE", "retro": "VISTA POSTERIORE",
    "sinistra": "VISTA DA SINISTRA", "destra": "VISTA DA DESTRA",
    "alto": "VISTA DALL'ALTO", "basso": "VISTA DAL BASSO",
}
PRINCIPALI = ("fronte", "sinistra", "alto")
#: Oltre questo numero le linee nascoste confondono: al loro posto parlano le sezioni.
NASCOSTE_MAX = 24
#: Quante viste oltre alle tre principali, al massimo.
EXTRA_MAX = 9
#: Quante quote a coordinate stanno su un lato restando leggibili.
FILA_MAX = 18
#: Quante sezioni si aggiungono, al massimo, solo per mostrare la profondità delle tasche.
FONDI_MAX = 4
#: Un livello è mostrato da una linea lunga almeno così.
LINEA_MINIMA = 0.3
SIGLE = {"foro": "F", "tasca": "T", "rilievo": "R", "cupola": "C"}


@dataclass
class QuotaCoordinata:
    asse: int
    valore: float                 # coordinata del pezzo, dall'angolo
    su: float                     # posizione sull'asse della vista
    da: float                     # estremo più basso della linea quotata, in vista
    a: float
    scarto: float = 0.0


@dataclass
class Siglato:
    sigla: str
    elemento: Elemento
    contorno: np.ndarray          # bocca, in coordinate vista
    centro: np.ndarray


@dataclass
class FondoQuotato:
    """La profondità di una tasca, letta nella sezione che la attraversa."""
    elemento: Elemento
    profondita: float
    punto: np.ndarray             # sul fondo, in coordinate vista
    verso: np.ndarray             # verso la bocca
    sigle: list[str] = field(default_factory=list)      # le tasche uguali tagliate qui

    @property
    def testo(self) -> str:
        chi = ", ".join(self.sigle[:3]) + ("…" if len(self.sigle) > 3 else "")
        return f"{chi} prof. {numero(self.profondita)}"


@dataclass
class CurvaQuotata:
    testo: str
    quante: int
    punto: np.ndarray             # dove punta la freccia
    verso: np.ndarray             # direzione uscente dalla curva
    centro: np.ndarray | None = None
    raggio: float = 0.0


@dataclass
class VistaQuotata:
    id: str
    nome: str
    u: tuple
    w: tuple
    piano: float | None = None
    lettera: str = ""
    disegno: dict = field(default_factory=dict)
    quote_x: list[QuotaCoordinata] = field(default_factory=list)
    quote_y: list[QuotaCoordinata] = field(default_factory=list)
    centri_x: list[QuotaCoordinata] = field(default_factory=list)   # assi dei fori
    centri_y: list[QuotaCoordinata] = field(default_factory=list)
    ingombri: list[QuotaCoordinata] = field(default_factory=list)
    elementi: list[Siglato] = field(default_factory=list)
    curve: list[CurvaQuotata] = field(default_factory=list)
    fondi: list[FondoQuotato] = field(default_factory=list)
    fondi_quotati: set[int] = field(default_factory=set)  # id degli elementi col fondo a coordinata
    tracce: list[tuple] = field(default_factory=list)     # (lettera, orizzontale, quota, verso)

    @property
    def quote(self) -> list[QuotaCoordinata]:
        return self.quote_x + self.quote_y

    @property
    def assi(self) -> tuple[int, int]:
        return int(np.abs(self.u).argmax()), int(np.abs(self.w).argmax())


@dataclass
class Progetto:
    misure: Misure
    viste: list[VistaQuotata]
    iso: dict
    scoperti: list[str]
    forme: list[Forma] = field(default_factory=list)      # sfere, coni, tori: S1, S2…
    solo_in_tabella: list[str] = field(default_factory=list)    # tasche senza sezione: le sigle


def numero(v: float) -> str:
    """Due decimali, virgola, senza zeri in coda. Arrotonda per eccesso a metà."""
    d = Decimal(repr(round(float(v), 4))).quantize(Decimal("0.01"), ROUND_HALF_UP)
    s = format(d, "f").rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s.replace(".", ",")


# -------------------------------------------------------------------- progetto


class _Candidata:
    def __init__(self, m: Misure, id_: str, piano: float | None = None):
        self.id = id_
        self.u, self.w = DIREZIONI[id_]
        self.ripresa = Ripresa(m.topo, self.u, self.w, piano)
        self.piano = self.ripresa.piano      # quello vero: scansa i vertici di un soffio
        self.vede = {i for i, e in enumerate(m.elementi)
                     if any(self.ripresa.vede(b) for b in e.bocche)}
        self._disegno = None
        self._livelli = None

    def disegno(self) -> dict:
        if self._disegno is None:
            self._disegno = self.ripresa.disegno()
        return self._disegno

    def livelli(self, m: Misure) -> dict[int, tuple[float, float, float]]:
        """indice del livello -> (posizione in vista, estremo basso, estremo alto)."""
        if self._livelli is None:
            self._livelli = _livelli_in_vista(m, self.disegno(), self.u, self.w)
        return self._livelli


def progetta(m: Misure) -> Progetto:
    esterne = {k: _Candidata(m, k) for k in PRINCIPALI}
    scelte = [esterne[k] for k in PRINCIPALI]
    da_quotare = {i for i, l in enumerate(m.livelli) if not _estremo(m, l)}

    def mancano():
        visti = set().union(*(c.vede for c in scelte))
        quotati = set().union(*(set(c.livelli(m)) for c in scelte))
        return set(range(len(m.elementi))) - visti, da_quotare - quotati

    elementi, livelli = mancano()
    # Una cavità si mostra in sezione anche se dall'alto si vede già tutta: lo
    # spessore del fondo e delle pareti si legge solo lì.
    tasche = [e for e in m.elementi if e.tipo == "tasca" and len(e.facce) > 4
              and e.profondita > 0.4 * float((m.topo.alto - m.topo.basso) @ np.abs(e.n))]
    if tasche:
        grande = max(tasche, key=lambda e: e.forma.get("l", 0) * e.forma.get("w", 0))
        if (s := _sezione_della_tasca(m, grande, elementi)) is not None:
            scelte.append(s)
        elementi, livelli = mancano()

    while (elementi or livelli) and len(scelte) < len(PRINCIPALI) + EXTRA_MAX:
        for k in DIREZIONI:
            if k != "iso" and k not in esterne:
                esterne[k] = _Candidata(m, k)
        prove = [c for k, c in esterne.items() if c not in scelte]
        prove += [s for k in DIREZIONI if k != "iso" and (s := _sezione(m, k, elementi)) is not None]

        def valore(c):
            presi = len(c.vede & elementi)
            # Il disegno di una sezione costa: si fa solo se serve a decidere.
            liv = len(set(c.livelli(m)) & livelli) if livelli else 0
            return 3 * presi + liv + (0.5 if c.piano is None else 0.0)
        migliore = max(prove, key=valore)
        if valore(migliore) < 1:
            break
        scelte.append(migliore)
        elementi, livelli = mancano()

    scelte += _sezioni_dei_fondi(m, scelte)
    for centro in _camere_curve(m):
        if not any(c.piano is not None and _taglia(c, centro) for c in scelte):
            if (s := _sezione(m, "fronte", set(), centro)) is not None:
                scelte.append(s)

    viste = _assegna(m, scelte)
    scoperti = [f"{_nome_elemento(m.elementi[i])} in {_posizione(m.elementi[i].centro)}: "
                "nessuna vista ne mostra la bocca" for i in sorted(elementi)]
    scoperti += [f"spigolo a {'XYZ'[m.livelli[i].asse]} {numero(m.livelli[i].valore)}: "
                 "nessuna vista lo mostra" for i in sorted(livelli)]
    forme, libere = _curve_non_spiegate(m, viste)
    scoperti += libere + _sigla_forme(m, forme, viste)
    scoperti += [f"{_nome_elemento(e)} in {_posizione(e.centro)}: {numero(e.libera)} mm² di "
                 "superficie curva senza quota" for e in m.elementi if e.libera]
    scoperti += [f"cupola in {_posizione(e.centro)}: superficie curva libera, quotata solo "
                 "nell'ingombro" for e in m.elementi if e.tipo == "cupola" and not e.profilo]
    iso = Ripresa(m.topo, *DIREZIONI["iso"]).disegno(nascosti=False)
    return Progetto(m, viste, iso, scoperti, forme, _senza_sezione(viste))


def _camere_curve(m) -> list[np.ndarray]:
    """I centri delle camere chiuse con pareti curve: da fuori non si vedono mai."""
    t, out = m.topo, []
    curve = np.concatenate([c.facce for c in m.curve]) if m.curve else np.zeros(0, int)
    for k in np.unique(t.corpo[curve]) if len(curve) else ():
        T = t.V[t.F[t.corpo == k]]
        T = T - T[0, 0]
        if t.chiusa and np.einsum("ij,ij->", T[:, 0], np.cross(T[:, 1], T[:, 2])) < 0:
            P = t.V[t.F[t.corpo == k]].reshape(-1, 3)
            out.append((P.min(0) + P.max(0)) / 2)
    return out


def _taglia(c, centro) -> bool:
    return abs(float(centro @ np.cross(c.u, c.w)) - c.piano) < 0.5


def _estremo(m, l) -> bool:
    return min(abs(l.valore - m.topo.basso[l.asse]), abs(l.valore - m.topo.alto[l.asse])) < STESSO


# ---------------------------------------------------------- profondità in sezione


def _cieco(e: Elemento) -> bool:
    return e.tipo == "tasca" or (e.tipo == "foro" and not e.passante)


def _uguali(e: Elemento) -> tuple:
    """Due tasche con la stessa misura e la stessa profondità si mostrano una volta."""
    return e.tipo, misura_elemento(e), numero(e.profondita), int(np.abs(e.n).argmax())


def _piani_della_tasca(m: Misure, e: Elemento, k: int) -> tuple[float, float, float]:
    """Fra quali quote un piano normale a `k` taglia bene la tasca, e la migliore.

    Una sede tonda si taglia sull'asse, altrimenti in sezione sembra più stretta di
    com'è; una con i lati dritti dovunque, purché non a filo di una parete.
    """
    lo, hi = float(e.bocche[0].anello[:, k].min()), float(e.bocche[0].anello[:, k].max())
    c, largo = (lo + hi) / 2, hi - lo
    if e.fondi:
        # A gradini: conta dov'è il fondo più basso, che può stare in un angolo.
        V = m.topo.V[m.topo.F[e.facce]]
        giu = (np.abs((e.centro - V) @ e.n - e.profondita) < STESSO).all(1)
        if giu.any():
            a, b = float(V[giu][:, :, k].min()), float(V[giu][:, :, k].max())
            if abs((a + b) / 2 - c) > 0.05 * largo:
                return a + 0.3 * (b - a), b - 0.3 * (b - a), (a + b) / 2
    gioco = (0.05 if e.forma["t"] in ("cerchio", "ellisse", "asola") else 0.4) * largo
    return c - gioco, c + gioco, c


def _fondo(m: Misure, e: Elemento, M, piano: float) -> tuple[np.ndarray, np.ndarray] | None:
    """Il punto del fondo che il piano attraversa e il verso della bocca, in vista.

    None se la sezione non mostra la profondità vera: il piano passa di lato, o la
    guarda di fronte invece che di taglio.
    """
    b, t = e.bocche[0], m.topo
    if abs(float(b.n @ M[2])) > 0.02:
        return None
    T = t.V[t.F[e.facce]] @ M.T
    z = T[:, :, 2] - piano
    S = _capi_del_taglio(T, z)
    if not len(S):
        return None
    verso, b_centro = M[:2] @ b.n, b.centro
    verso = verso / np.linalg.norm(verso)
    h = (M[:2] @ b_centro) @ verso - S @ verso            # profondità dei due capi
    giu = np.nonzero((np.abs(h - e.profondita) < STESSO).all(1))[0]
    if not len(giu):
        return None
    # I triangoli spezzano il fondo in tanti tratti: si punta a metà del più lungo intero.
    lungo = np.array([-verso[1], verso[0]])
    tratti = np.sort(S[giu] @ lungo, axis=1)
    interi: list[list[float]] = []
    for a, b in tratti[np.argsort(tratti[:, 0])]:
        if interi and a <= interi[-1][1] + 1e-6:         # un perno sfiorato li divide
            interi[-1][1] = max(interi[-1][1], b)
        else:
            interi.append([a, b])
    a, b = max(interi, key=lambda t: t[1] - t[0])
    fondo = (M[:2] @ b_centro) @ verso - e.profondita
    return lungo * (a + b) / 2 + verso * fondo, verso


def _capi_del_taglio(T, z) -> np.ndarray:
    """I segmenti (n, 2, 2) in cui il piano taglia i triangoli."""
    k = np.nonzero((z.min(1) < 0) & (z.max(1) > 0))[0]
    capi = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        passa = (z[k, i] < 0) != (z[k, j] < 0)
        f = np.where(passa, z[k, i] / np.where(passa, z[k, i] - z[k, j], 1.0), np.nan)
        capi.append(T[k, i, :2] + (T[k, j, :2] - T[k, i, :2]) * f[:, None])
    capi = np.stack(capi, 1)
    ordine = np.argsort(np.isnan(capi[:, :, 0]), axis=1, kind="stable")
    return np.take_along_axis(capi, ordine[:, :, None], 1)[:, :2]


def _tagliate(m: Misure, u, w, quota: float) -> set[tuple]:
    """Le tasche, per misura, di cui un piano a quella coordinata mostra il fondo."""
    M = riferimento(u, w)
    k = int(np.abs(M[2]).argmax())
    piano = None
    out: set[tuple] = set()
    for e in m.elementi:
        if not _cieco(e) or abs(float(e.n @ M[2])) > 0.02:
            continue
        lo, hi, _ = _piani_della_tasca(m, e, k)
        if not lo <= quota <= hi or (chiave := _uguali(e)) in out:
            continue
        piano = _generico(m, M, quota) if piano is None else piano
        if _fondo(m, e, M, piano) is not None:
            out.add(chiave)
    return out


def _generico(m: Misure, M, quota: float) -> float:
    """Il piano `n · p` che passa di lì senza toccare vertici."""
    k = int(np.abs(M[2]).argmax())
    z = np.unique(m.topo.V[np.unique(m.topo.F), k]) * M[2][k]
    piano = quota * M[2][k]
    return next((p for p in piano - np.arange(200) * 3.7e-5 if np.abs(z - p).min() > 1e-5), piano)


def _piani(m: Misure, k: int) -> list[float]:
    """Dove ha senso tagliare per vedere le tasche: sui loro centri, mai a filo di una faccia."""
    pareti = np.array([l.valore for l in m.livelli if l.asse == k] or [np.inf])
    fuori = set()
    for e in m.elementi:
        if _cieco(e) and abs(e.n[k]) < 0.02:
            lo, hi, c = _piani_della_tasca(m, e, k)
            for q in (c, c + 0.3 * (hi - c), c - 0.3 * (c - lo)):
                if np.abs(pareti - q).min() > 0.02:
                    fuori.add(round(q, 4))
                    break
    return sorted(fuori)


def _sezione_della_tasca(m: Misure, e: Elemento, mancanti: set[int]) -> _Candidata | None:
    """La sezione che attraversa quella tasca e, insieme, più altre possibile.

    Lo stesso taglio si può guardare da due parti: si sceglie quella che mostra anche
    gli elementi che ancora non si vedono, e si risparmia una sezione.
    """
    prove = []
    for ordine, dir_ in enumerate(("fronte", "sinistra", "retro", "destra", "alto")):
        u, w = DIREZIONI[dir_]
        k = int(np.abs(np.cross(u, w)).argmax())
        if abs(e.n[k]) > 0.02:
            continue
        lo, hi, c = _piani_della_tasca(m, e, k)
        for q in _piani(m, k):
            if lo <= q <= hi and _uguali(e) in (viste := _tagliate(m, u, w, q)):
                prove.append((len(viste), -ordine, -abs(q - c), dir_, q))
    if not prove:
        # Il fondo non è piano, e la profondità non si può scrivere: la tasca si taglia
        # lo stesso, che la forma del fondo si veda.
        dir_ = "fronte" if abs(e.n[1]) < 0.5 else "sinistra"
        k = int(np.abs(np.cross(*DIREZIONI[dir_])).argmax())
        lo, hi, c = _piani_della_tasca(m, e, k)
        dentro = [q for q in _piani(m, k) if lo <= q <= hi]
        if abs(e.n[k]) > 0.02 or not dentro:
            return _sezione(m, dir_, set(), e.centro)
        return _Candidata(m, dir_, _lungo_la_vista(dir_, min(dentro, key=lambda q: abs(q - c))))
    prove = sorted((p for p in prove if p[0] == max(prove)[0]), reverse=True)[:12]

    def mostrati(p):
        *_, dir_, q = p
        ripresa = Ripresa(m.topo, *DIREZIONI[dir_], _lungo_la_vista(dir_, q))
        return sum(any(ripresa.vede(b) for b in m.elementi[i].bocche) for i in mancanti)
    *_, dir_, q = max(prove, key=lambda p: (mostrati(p), p)) if mancanti else prove[0]
    return _Candidata(m, dir_, _lungo_la_vista(dir_, q))


def _lungo_la_vista(dir_: str, quota: float) -> float:
    """Da coordinata del pezzo a quota `n · p` di quella vista."""
    n = np.cross(*DIREZIONI[dir_])
    return quota * float(n[int(np.abs(n).argmax())])


def _sezioni_dei_fondi(m: Misure, scelte: list[_Candidata]) -> list[_Candidata]:
    """Le sezioni che mancano perché di ogni tasca si legga la profondità."""
    da_fare = {_uguali(e) for e in m.elementi if _cieco(e)}
    for c in scelte:
        if c.piano is not None:
            da_fare -= _tagliate_da(m, c)
    out: list[_Candidata] = []
    while da_fare and len(out) < FONDI_MAX and len(scelte) + len(out) < len(PRINCIPALI) + EXTRA_MAX:
        prove = []
        for ordine, dir_ in enumerate(("fronte", "sinistra", "alto")):
            u, w = DIREZIONI[dir_]
            for q in _piani(m, int(np.abs(np.cross(u, w)).argmax())):
                prove.append((len(_tagliate(m, u, w, q) & da_fare), -ordine, -q, dir_, q))
        if not prove or max(prove)[0] == 0:
            break                                # la profondità resta scritta in tabella
        *_, dir_, q = max(prove)
        out.append(_Candidata(m, dir_, _lungo_la_vista(dir_, q)))
        da_fare -= _tagliate_da(m, out[-1])
    return out


def _tagliate_da(m: Misure, c: _Candidata) -> set[tuple]:
    k = int(np.abs(c.ripresa.M[2]).argmax())
    return _tagliate(m, c.u, c.w, c.piano * c.ripresa.M[2][k])


def _fondi(m: Misure, scelte, viste) -> None:
    """Scrive ogni profondità nella prima sezione che la mostra, una volta sola."""
    sigle = {id(s.elemento): s.sigla for v in viste for s in v.elementi}
    fatte: set[tuple] = set()
    for c, v in zip(scelte, viste):
        if v.piano is None:
            continue
        M = c.ripresa.M
        k = int(np.abs(M[2]).argmax())
        qui: dict[tuple, FondoQuotato] = {}
        for e in m.elementi:
            chiave = _uguali(e)
            if not _cieco(e) or chiave in fatte or id(e) not in sigle or abs(float(e.n @ M[2])) > 0.02:
                continue
            lo, hi, _ = _piani_della_tasca(m, e, k)
            if not lo <= c.piano * M[2][k] <= hi or (x := _fondo(m, e, M, c.ripresa.piano)) is None:
                continue
            f = qui.setdefault(chiave, FondoQuotato(e, e.profondita, *x))
            f.sigle.append(sigle[id(e)])
        fatte |= set(qui)
        for f in qui.values():
            f.sigle.sort(key=lambda s: (s[0], int(s[1:])))
            # Il fondo di una cavità grande ha già la sua quota a coordinata.
            if not any(id(e) in v.fondi_quotati for e in m.elementi if _uguali(e) == _uguali(f.elemento)):
                v.fondi.append(f)


def _senza_sezione(viste) -> list[str]:
    """Le sigle delle tasche la cui profondità si legge solo in tabella."""
    detti = {_uguali(f.elemento) for v in viste for f in v.fondi}
    ciechi = [s for v in viste for s in v.elementi if _cieco(s.elemento)]
    detti |= {_uguali(s.elemento) for s in ciechi if any(id(s.elemento) in v.fondi_quotati for v in viste)}
    return sorted((s.sigla for s in ciechi if _uguali(s.elemento) not in detti),
                  key=lambda s: (s[0], int(s[1:])))


def _sezione(m: Misure, dir_: str, elementi: set[int], punto=None) -> _Candidata | None:
    """La sezione che da quella direzione mostra più elementi mancanti.

    I piani candidati cadono a metà fra due livelli, mai sopra una faccia: un taglio
    a filo di una parete mostrerebbe un pezzo che non esiste.
    """
    u, w = DIREZIONI[dir_]
    n = np.cross(u, w).astype(float)
    k = int(np.abs(n).argmax())
    quote = sorted({l.valore for l in m.livelli if l.asse == k}
                   | {float(b.centro[k]) for e in m.elementi for b in e.bocche
                      if abs(b.n[k]) > 0.9})
    mezzi = [(a + b) / 2 for a, b in zip(quote, quote[1:]) if b - a > 0.2]
    if not mezzi:
        return None
    centro = float((m.topo.alto[k] + m.topo.basso[k]) / 2)
    if punto is not None:
        centro = float(punto[k])
    largo = {q: b - a for q, a, b in zip([(a + b) / 2 for a, b in zip(quote, quote[1:])],
                                         quote, quote[1:])}
    if elementi:
        prove = []
        for q in mezzi:
            r = Ripresa(m.topo, u, w, q * n[k])
            presi = sum(any(r.vede(b) for b in m.elementi[i].bocche) for i in elementi)
            prove.append((presi, len(_tagliate(m, u, w, q)), largo[q], -abs(q - centro), q))
        q = max(prove)[-1]
    else:
        q = min(mezzi, key=lambda q: abs(q - centro) - 0.5 * largo[q])
    return _Candidata(m, dir_, q * n[k])


def _livelli_in_vista(m, disegno, u, w):
    out: dict[int, tuple[float, float, float]] = {}
    if not disegno["visibili"]:
        return out
    capi = [(p["a"], p["b"]) if p["t"] == "l" else punti_primitiva(p)[[0, -1]].tolist()
            for p in disegno["visibili"] if p["t"] not in ("c", "e")]
    if not capi:
        return out
    A, B = np.array([a for a, _ in capi]), np.array([b for _, b in capi])
    retta = np.array([p["t"] == "l" for p in disegno["visibili"] if p["t"] not in ("c", "e")])
    for asse_v, dir_ in ((0, u), (1, w)):
        k = int(np.abs(dir_).argmax())
        segno = 1.0 if dir_[k] > 0 else -1.0
        dritte = retta & (np.abs(A[:, asse_v] - B[:, asse_v]) < STESSO)
        for i, l in enumerate(m.livelli):
            if l.asse != k:
                continue
            v = l.valore * segno
            su = dritte & (np.abs((A + B)[:, asse_v] / 2 - v) < STESSO)
            altro = 1 - asse_v
            lungo = np.abs(A - B)[:, altro]
            if su.any() and lungo[su].max() >= LINEA_MINIMA:
                lo = np.minimum(A, B)[su, altro]
                hi = np.maximum(A, B)[su, altro]
                j = int(lungo[su].argmax())
                out[i] = (v, float(lo[j]), float(hi[j]))
                continue
            # Estremo di uno spigolo obliquo: la quota va a quel punto.
            for P in (A, B):
                vicini = ~dritte & (np.abs(P[:, asse_v] - v) < STESSO)
                if vicini.any():
                    y = float(P[vicini, altro].min())
                    out.setdefault(i, (v, y, y))
    return out


def _assegna(m: Misure, scelte: list[_Candidata]) -> list[VistaQuotata]:
    viste = []
    lettere = iter("ABCDEFGHJKLMNPQRSTUVWXYZ")
    for c in scelte:
        lettera = next(lettere) if c.piano is not None else ""
        d = dict(c.disegno())
        if len(d["nascosti"]) > NASCOSTE_MAX:
            d["nascosti"] = []
        viste.append(VistaQuotata(
            id=c.id if c.piano is None else f"sezione_{lettera}",
            nome=NOMI[c.id] if c.piano is None else f"SEZIONE {lettera}-{lettera}",
            u=c.u, w=c.w, piano=c.piano, lettera=lettera, disegno=d))
    _ingombri(m, viste)
    _coordinate(m, scelte, viste)
    _sigle(m, scelte, viste)
    _centri(m, viste)
    _fondi(m, scelte, viste)
    _zeri(viste)
    _curve(m, scelte, viste)
    _tracce(viste)
    # Una vista aggiunta che alla fine non porta niente non serve a nessuno.
    return [v for v in viste if v.id in PRINCIPALI or v.quote or v.elementi or v.curve
            or v.piano is not None]


def _ingombri(m, viste):
    per_id = {v.id: v for v in viste}
    for k, id_ in ((0, "fronte"), (2, "fronte"), (1, "alto")):
        v = per_id[id_]
        x0, y0, x1, y1 = v.disegno["bbox"]
        lungo = float(m.topo.alto[k] - m.topo.basso[k])
        v.ingombri.append(QuotaCoordinata(k, lungo, 0.0, x0 if k == 0 else y0, x1 if k == 0 else y1))


def _coordinate(m, scelte, viste):
    for i, l in enumerate(m.livelli):
        if _estremo(m, l):
            continue
        prove = [(c.livelli(m)[i], v) for c, v in zip(scelte, viste) if i in c.livelli(m)]
        if not prove:
            continue
        # La linea più lunga; a parità di leggibilità, nelle viste principali.
        (su, da, a), v = max(prove, key=lambda x: (x[0][2] - x[0][1])
                             * (1.6 if x[1].piano is None else 1.0))
        q = QuotaCoordinata(l.asse, l.valore, su, da, a, l.scarto)
        (v.quote_x if v.assi[0] == l.asse else v.quote_y).append(q)


def _centri(m, viste) -> None:
    """La posizione degli elementi, quotata dove li si guarda di fronte.

    Di un foro si quota l'asse. Di una cavità larga come mezzo pezzo si quotano le
    pareti — il suo centro non serve a nessuno — e, nella prima sezione che la apre,
    il fondo.
    """
    fondi: set[int] = set()
    for v in viste:
        M = riferimento(v.u, v.w)
        x0, y0, x1, y1 = v.disegno["bbox"]
        gruppi: tuple[list, list] = ([], [])
        quotati: list[tuple[int, float, int]] = []

        def aggiungi(asse, su, da, a):
            gemella = next((q for q in gruppi[asse] if abs(q.su - su) < STESSO), None)
            if gemella:
                gemella.da, gemella.a = min(gemella.da, da), max(gemella.a, a)
            else:
                k = int(np.abs(M[asse]).argmax())
                gruppi[asse].append(QuotaCoordinata(k, abs(su), su, da, a))

        for e in v.elementi:
            if e.elemento.tipo == "cupola" or abs(e.elemento.bocche[0].n @ M[2]) < 0.99:
                continue
            lo, hi = e.contorno.min(0), e.contorno.max(0)
            grande = _grande(e.elemento, (x1 - x0, y1 - y0), hi - lo)
            for asse in (0, 1):
                fascia = float(lo[1 - asse]), float(hi[1 - asse])
                if not grande:
                    aggiungi(asse, float(e.centro[asse]), *fascia)
                elif e.elemento.forma["t"] == "rettangolo":
                    aggiungi(asse, float(lo[asse]), *fascia)
                    aggiungi(asse, float(hi[asse]), *fascia)
        if v.piano is not None:
            for i, e in enumerate(m.elementi):
                if i in fondi:
                    continue
                b = e.bocche[0]
                asse = next((i for i in (0, 1) if abs(b.n @ M[i]) > 0.99), None)
                if e.tipo != "tasca" or asse is None or e.profondita < 1.0:
                    continue
                Q = b.anello @ M.T
                if not Q[:, 2].min() < v.piano < Q[:, 2].max():
                    continue
                if np.ptp(Q[:, 1 - asse]) < 0.5 * ((x1 - x0) if asse == 1 else (y1 - y0)):
                    continue
                fondi.add(i)
                su = float(Q[:, asse].mean() - e.profondita * (b.n @ M[asse]))
                aggiungi(asse, su, float(Q[:, 1 - asse].min()), float(Q[:, 1 - asse].max()))
                quotati.append((asse, su, id(e)))
        for fila, quote, nome in ((gruppi[0], v.quote_x, "centri_x"), (gruppi[1], v.quote_y, "centri_y")):
            fila = [q for q in fila if q.valore > STESSO and all(abs(q.su - r.su) >= STESSO for r in quote)]
            fila.sort(key=lambda q: q.valore)
            # Troppe quote su un lato non si leggono: le posizioni restano in tabella.
            if len(fila) + len(quote) <= FILA_MAX:
                setattr(v, nome, fila)
        for asse, su, chi in quotati:
            scritte = (v.centri_x + v.quote_x, v.centri_y + v.quote_y)[asse]
            if any(abs(q.su - su) < STESSO for q in scritte):
                v.fondi_quotati.add(chi)


def _grande(e: Elemento, vista, lati) -> bool:
    return e.tipo in ("tasca", "foro") and max(lati[0] / vista[0], lati[1] / vista[1]) > 0.5


def _zeri(viste) -> None:
    """Una coordinata si legge da uno zero, e lo zero sta in quella vista."""
    for v in viste:
        x0, y0, x1, y1 = v.disegno["bbox"]
        for quote, centri, dir_, basso, alto, piede in (
                (v.quote_x, v.centri_x, v.u, x0, x1, y0), (v.quote_y, v.centri_y, v.w, y0, y1, x0)):
            if quote or centri:
                k = int(np.abs(dir_).argmax())
                quote.append(QuotaCoordinata(k, 0.0, basso if dir_[k] > 0 else alto, piede, piede))
                quote.sort(key=lambda q: q.su)


def _sigle(m, scelte, viste):
    contati: dict[str, int] = {}
    presi: set[int] = set()
    for c, v in zip(scelte, viste):
        M = c.ripresa.M
        qui = []
        for i in sorted(c.vede - presi):
            e = m.elementi[i]
            b = next(b for b in e.bocche if c.ripresa.vede(b))
            # Meglio una vista che la guarda di fronte, se fra le scelte c'è.
            if b.n @ M[2] < 0.99 and any(
                    i in d.vede and any(x.n @ d.ripresa.M[2] > 0.99 for x in e.bocche)
                    for d in scelte):
                continue
            presi.add(i)
            e.bocche.remove(b)
            e.bocche.insert(0, b)
            P = b.anello @ M.T
            qui.append((i, e, P[:, :2], (b.centro @ M.T)[:2]))
        qui.sort(key=lambda x: (SIGLE[x[1].tipo], -round(x[3][1], 1), round(x[3][0], 1)))
        for i, e, P, centro in qui:
            s = SIGLE[e.tipo]
            contati[s] = contati.get(s, 0) + 1
            v.elementi.append(Siglato(f"{s}{contati[s]}", e, P, centro))


# ---------------------------------------------------------------------- curve


def _curve(m, scelte, viste):
    """Raggi, diametri e raccordi dei contorni che non sono di un elemento."""
    fatte: list[tuple[int, np.ndarray]] = []      # direzione di vista e tratti
    for c, v in zip(scelte, viste):
        M = c.ripresa.M
        lati = _lati_degli_elementi(m, M, c.ripresa.piano)
        k = int(np.abs(M[2]).argmax())
        gruppi: dict[str, list] = {}
        spiegate = []
        for p in v.disegno["visibili"]:
            if p["t"] == "l":
                continue
            P = punti_primitiva(p)
            if _su_segmenti(P, lati, 0.03):
                continue
            testo = _testo_curva(p)
            if testo is None:
                continue
            spiegate.append(P)
            mezzo = P[len(P) // 2]
            # Lo stesso raccordo visto da davanti, da dietro e in sezione è uno, anche se
            # il raggio letto cambia di un centesimo o se ne vede solo un pezzo; due
            # archi concentrici sono due.
            Q = np.delete(np.abs(P @ M[:2]), k, axis=1)
            if any(q == k and _distanze(Q, x).max() < 0.2 for q, x in fatte):
                continue
            fatte.append((k, np.hstack([Q[:-1], Q[1:]])))
            corda = P[-1] - P[0]
            centro = np.array(p["c"]) if "c" in p else mezzo - _fuori(P)
            verso = mezzo - centro
            n = np.linalg.norm(verso)
            verso = verso / n if n > 1e-9 else np.array([-corda[1], corda[0]])
            gruppi.setdefault(testo, []).append((mezzo, verso, centro, p.get("r", 0.0)))
        for testo, g in gruppi.items():
            x0, y0, x1, y1 = v.disegno["bbox"]
            meta = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
            # Si quota quello più in fuori: il richiamo non attraversa il pezzo.
            mezzo, verso, centro, r = max(g, key=lambda x: (x[0] - meta) @ x[1])
            v.curve.append(CurvaQuotata(testo, len(g), mezzo, verso, centro, r))
        v.disegno["curve_spiegate"] = [P.tolist() for P in spiegate]


def _fuori(P) -> np.ndarray:
    """Verso della convessità di una polilinea: dalla corda al suo punto di mezzo."""
    d = P[len(P) // 2] - (P[0] + P[-1]) / 2
    n = np.linalg.norm(d)
    return d / n if n > 1e-9 else np.array([0.0, 1.0])


def _testo_curva(p) -> str | None:
    if p["t"] == "c":
        return "Ø" + numero(2 * p["r"])
    if p["t"] == "a":
        return "R" + numero(p["r"])
    if p["t"] == "e":
        a, b = p["semi"]
        return f"ellisse {numero(2 * a)}×{numero(2 * b)}"
    r = p.get("raccordo") or p.get("arco_ellisse")
    if r is None:
        return None
    a, b = r
    if min(a, b) < LINEA_MINIMA:
        return None                              # quasi una retta: non è un arco da quotare
    if abs(a - b) < 0.02:
        return "R" + numero((a + b) / 2)
    return ("racc. " if "raccordo" in p else "arco ell. ") + f"{numero(a)}×{numero(b)}"


def _lati_degli_elementi(m, M, piano=None) -> np.ndarray:
    fuori = []
    t = m.topo
    for e in m.elementi:
        F = t.F[e.facce]
        if piano is not None:                 # anche dove il piano le taglia
            T = t.V[F] @ M.T
            z = T[:, :, 2] - piano
            k = np.nonzero((z.min(1) < 0) & (z.max(1) > 0))[0]
            capi = []
            for i, j in ((0, 1), (1, 2), (2, 0)):
                passa = (z[k, i] < 0) != (z[k, j] < 0)
                f = np.where(passa, z[k, i] / np.where(passa, z[k, i] - z[k, j], 1.0), np.nan)
                capi.append(T[k, i, :2] + (T[k, j, :2] - T[k, i, :2]) * f[:, None])
            capi = np.stack(capi, 1)
            ordine = np.argsort(np.isnan(capi[:, :, 0]), axis=1, kind="stable")
            capi = np.take_along_axis(capi, ordine[:, :, None], 1)
            fuori.append(np.hstack([capi[:, 0], capi[:, 1]]))
        for i, j in ((0, 1), (1, 2), (2, 0)):
            fuori.append(np.hstack([t.V[F[:, i]] @ M[:2].T, t.V[F[:, j]] @ M[:2].T]))
        for b in e.bocche:
            P = b.anello @ M[:2].T
            fuori.append(np.hstack([P, np.roll(P, -1, axis=0)]))
    return np.vstack(fuori) if fuori else np.zeros((0, 4))


def _su_segmenti(P, S, tol) -> bool:
    if len(S) == 0:
        return False
    lo, hi = P.min(0) - tol, P.max(0) + tol
    vicini = (np.minimum(S[:, :2], S[:, 2:]) <= hi).all(1) & (np.maximum(S[:, :2], S[:, 2:]) >= lo).all(1)
    S = S[vicini]
    if len(S) == 0:
        return False
    A, v = S[:, :2], S[:, 2:] - S[:, :2]
    s = np.clip(((P[:, None] - A[None]) * v[None]).sum(2)
                / np.maximum((v * v).sum(1), 1e-300)[None], 0, 1)
    d = np.linalg.norm(P[:, None] - A[None] - v[None] * s[:, :, None], axis=2).min(1)
    return bool((d < tol).mean() > 0.9)


def _curve_non_spiegate(m, viste) -> tuple[list[Forma], list[str]]:
    """Le superfici curve che le linee quotate non raccontano: forme note, e il resto.

    Una faccia è spiegata se in una vista cade tutta su una curva quotata — l'arco
    di un raccordo in profilo spiega tutto il raccordo — oppure se di taglio sta
    entro 0,05 mm da una linea dritta: lì vale la quota della linea.
    """
    out: list[str] = []
    forme: list[Forma] = []
    t = m.topo
    profili = []
    for v in viste:
        M = riferimento(v.u, v.w)
        curve = [np.array(P) for P in v.disegno.get("curve_spiegate", ())]
        S = np.vstack([np.hstack([P[:-1], P[1:]]) for P in curve]) if curve else np.zeros((0, 4))
        R = np.array([[*p["a"], *p["b"]] for p in v.disegno["visibili"] if p["t"] == "l"])
        R = R.reshape(-1, 4)
        # La linea vale anche poco oltre il suo estremo: il gradino comincia lì.
        d = R[:, 2:] - R[:, :2]
        d *= 0.2 / np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
        profili.append((M, S, np.hstack([R[:, :2] - d, R[:, 2:] + d])))
    for c in m.curve:
        F = t.F[c.facce]
        resta = np.ones(len(F), bool)
        for M, S, R in profili:
            k = np.nonzero(resta)[0]
            if len(k) == 0:
                break
            punti, dove = np.unique(F[k], return_inverse=True)
            dove = dove.reshape(-1, 3)
            Q = t.V[punti] @ M[:2].T
            spiegata = (_distanze(Q, S) < 0.03)[dove].all(1)
            di_taglio = np.abs(t.N[c.facce[k]] @ M[2]) < 0.1
            if di_taglio.any():
                # La stessa linea per tutti e tre i vertici: tre linee diverse
                # attorno a un raccordo piccolo non spiegano il raccordo.
                for r in R:
                    spiegata |= di_taglio & (_distanze(Q, r[None]) < RIUNITI)[dove].all(1)
            resta[k[spiegata]] = False
        if t.A[c.facce[resta]].sum() <= 0.02 * c.area:
            continue
        intera = riconosci(t, c.facce)
        if intera is not None:
            forme.append(intera)
            continue
        for facce in _isole(t, c.facce[resta]):
            area = float(t.A[facce].sum())
            if area <= 0.002 * c.area:
                continue
            f = riconosci(t, facce)
            if f is not None:
                f.parte = True
                forme.append(f)
                continue
            p = (t.V[t.F[facce]].mean(1) * t.A[facce, None]).sum(0) / area
            out.append(f"superficie curva attorno a {_posizione(p)}, {numero(area)} mm² "
                       "circa: nessun raggio la descrive")
    return _raccolte(forme), out


def _isole(t, facce) -> list[np.ndarray]:
    """Le parti staccate di un insieme di facce."""
    dentro = np.zeros(len(t.F), bool)
    dentro[facce] = True
    ff = t.facce_spigolo[(t.facce_spigolo >= 0).all(1)]
    ff = ff[dentro[ff].all(1)]
    padre = np.arange(len(t.F))
    while True:                                  # etichetta minima, finché non cambia più
        prima = padre.copy()
        np.minimum.at(padre, ff[:, 0], padre[ff[:, 1]])
        np.minimum.at(padre, ff[:, 1], padre[ff[:, 0]])
        if (padre == prima).all():
            break
    return [facce[padre[facce] == k] for k in np.unique(padre[facce])]


def _raccolte(forme) -> list[Forma]:
    """Gli angoli arrotondati uguali sono una voce sola: dove stiano lo dicono i
    raccordi che uniscono. Una forma che sta da sé tiene la sua posizione."""
    out: list[Forma] = []
    for f in forme:
        g = next((g for g in out if f.parte and g.parte and f.t == g.t == "sfera"
                  and misura_forma(f) == misura_forma(g)), None)
        if g is None:
            out.append(f)
        else:
            g.quante += 1
    return out


def _sigla_forme(m, forme, viste) -> list[str]:
    """La sigla S1, S2… con la freccia su una linea che è davvero di quella forma."""
    t, mancanti = m.topo, []
    for i, f in enumerate(forme, 1):
        # Un cono si legge di profilo; il resto dove capita prima.
        ordine = sorted(viste, key=lambda v: f.t in ("cono", "rivoluzione")
                        and f.asse not in v.assi)
        for v in ordine:
            M = riferimento(v.u, v.w)[:2]
            T = t.V[t.F[f.facce]] @ M.T
            S = np.vstack([np.hstack([T[:, a], T[:, (a + 1) % 3]]) for a in range(3)])
            if v.piano is not None:
                S = np.vstack([S, _taglio_facce(t, f.facce, v)])
            c = f.centro @ M.T
            meglio = None
            linee = [punti_primitiva(p) for p in v.disegno["visibili"]]
            linee += [np.vstack([q, q[:1]]) for corpo in v.disegno.get("sezione_corpi", ())
                      for q in map(np.array, corpo)]
            for P in linee:
                P = np.vstack([P, (P[:-1] + P[1:]) / 2])
                P = P[_distanze(P, S) < 0.03]
                if len(P):
                    # In alto a destra di solito c'è posto: le quote stanno a sinistra e sotto.
                    k = int((P @ np.array([1.0, 0.8])).argmax())
                    if meglio is None or P[k] @ [1.0, 0.8] > meglio @ [1.0, 0.8]:
                        meglio = P[k]
            if meglio is None:
                continue
            d = meglio - c
            n = np.linalg.norm(d)
            v.curve.append(CurvaQuotata(f"S{i}", 1, meglio, d / n if n > 1e-9 else np.array([0.7, 0.7]), c))
            break
        else:
            mancanti.append(f"{f.nome} {misura_forma(f)} in {_posizione(f.centro)}: nessuna vista la mostra")
    return mancanti


def _taglio_facce(t, facce, v) -> np.ndarray:
    Q = t.V[t.F[facce]] @ riferimento(v.u, v.w).T
    z = Q[:, :, 2] - v.piano
    out = []
    for T, d in zip(Q, z):
        capi = [T[i, :2] + (T[j, :2] - T[i, :2]) * d[i] / (d[i] - d[j])
                for i, j in ((0, 1), (1, 2), (2, 0)) if (d[i] < 0) != (d[j] < 0)]
        if len(capi) == 2:
            out.append([*capi[0], *capi[1]])
    return np.array(out).reshape(-1, 4)


def misura_forma(f: Forma) -> str:
    if f.t == "sfera":
        return f"SØ{numero(f.d1)}" if f.intera else f"SR{numero(f.d1 / 2)}"
    if f.t == "ellissoide":
        return "×".join(numero(v) for v in (f.d1, f.d2, f.h))
    if f.t == "cono":
        punta = f"–Ø{numero(f.d2)}" if f.d2 > 0.01 else ""
        return f"Ø{numero(f.d1)}{punta}, h {numero(abs(f.h))}"
    if f.t == "toro":
        return f"Ø{numero(f.d1 + f.d2)}, tubo Ø{numero(f.d2)}"
    return f"Ø{numero(f.d1)}, h {numero(f.h)}"


def _distanze(Q, S) -> np.ndarray:
    """Di ogni punto dal segmento più vicino."""
    if len(S) == 0:
        return np.full(len(Q), np.inf)
    A, d = S[:, :2], S[:, 2:] - S[:, :2]
    s = np.clip(((Q[:, None] - A[None]) * d[None]).sum(2)
                / np.maximum((d * d).sum(1), 1e-300)[None], 0, 1)
    return np.linalg.norm(Q[:, None] - A[None] - d[None] * s[:, :, None], axis=2).min(1)


# --------------------------------------------------------------------- tracce


def _tracce(viste):
    """Dove si legge il piano di una sezione: la prima vista che lo vede di taglio."""
    for s in viste:
        if s.piano is None:
            continue
        n = np.cross(s.u, s.w).astype(float)
        k = int(np.abs(n).argmax())
        quota = s.piano * n[k]                 # coordinata del pezzo
        ordine = ("alto", "fronte", "sinistra") if k != 2 else ("fronte", "sinistra")
        for id_ in ordine:
            v = next(v for v in viste if v.id == id_)
            if k in v.assi:
                orizz = v.assi[1] == k
                d = (v.w if orizz else v.u)[k]
                v.tracce.append((s.lettera, orizz, quota * d, -1 if n[k] * d > 0 else 1))
                break


# --------------------------------------------------------------------- parole


def _nome_elemento(e: Elemento) -> str:
    f = e.forma["t"]
    if e.tipo == "foro":
        base = {"cerchio": "foro", "ellisse": "foro ellittico", "rettangolo": "foro rettangolare",
                "asola": "asola", "sagoma": "apertura sagomata"}[f]
        return base + (" passante" if e.passante else " cieco")
    if e.tipo == "tasca":
        return {"ellisse": "sede ellittica", "rettangolo": "tasca rettangolare",
                "asola": "tasca ad asola", "sagoma": "tasca sagomata"}.get(f, "tasca")
    if e.tipo == "rilievo":
        return {"cerchio": "perno", "ellisse": "perno ellittico"}.get(f, "rilievo")
    return "cupola"


def nome_elemento(e: Elemento) -> str:
    return _nome_elemento(e)


def _posizione(p) -> str:
    return "X {} Y {} Z {}".format(*(numero(v) for v in p))


def misura_elemento(e: Elemento) -> str:
    f = e.forma
    if f["t"] == "cerchio":
        if e.gradini:
            return " poi ".join(f"Ø{numero(a)}" + (f"→Ø{numero(b)}" if abs(a - b) > STESSO else "")
                                + f"×{numero(l)}" for a, b, l in e.gradini)
        return f"Ø{numero(f['d'])}"
    l, w, ang = f["l"], f["w"], f.get("ang", 0.0)
    if abs(ang - 90.0) < 0.05:
        l, w, ang = w, l, 0.0
    testo = f"{numero(l)}×{numero(w)}"
    if ang > 0.05 and abs(ang - 180) > 0.05:
        testo += f" a {numero(ang)}°"
    elif not e.inclinazione:
        i, j = [q for q in range(3) if q != int(np.abs(e.n).argmax())]
        testo += f" ({'XYZ'[i]}×{'XYZ'[j]})"
    if f.get("r"):
        testo += f" R{numero(f['r'])}"
    return testo


def profondita_elemento(e: Elemento) -> str:
    if e.tipo in ("rilievo", "cupola"):
        testo = "h " + numero(e.profondita)
    elif e.passante:
        testo = "pass. " + (f"{numero(e.sbocco[0])}–{numero(e.sbocco[1])}" if e.sbocco
                            else numero(e.profondita))
    elif e.fondi:
        testo = " / ".join(numero(v) for v in e.fondi)
    else:
        testo = numero(e.profondita)
    return testo


def nota_elemento(e: Elemento) -> str:
    if e.inclinazione:
        n, a = e.n, -e.asse if e.tipo in ("foro", "tasca") else e.asse
        piano = a - (a @ n) * n
        k = int(np.abs(piano).argmax())
        return f"inclinato {numero(e.inclinazione)}° verso {'+' if piano[k] > 0 else '-'}{'XYZ'[k]}"
    if e.profilo:
        return e.profilo
    if e.sbocco:
        return "sbocco obliquo"
    return ""
