import { useEffect, useRef, useState } from 'react'

// Quello che il modello 3D non può dire e l'officina chiede. Tutto facoltativo:
// quel che resta vuoto sul foglio è «non indicato», mai un valore presunto.
const CAMPI = [
  ['titolo', 'Titolo', ''],
  ['materiale', 'Materiale', 'es. PLA'],
  ['tolleranza', 'Tolleranze generali', 'es. ISO 2768-m'],
  ['autore', 'Disegnato da', ''],
]

// I campi rimasti come al momento dell'invio prendono il valore salvato, gli altri restano.
function unisci(ora, prima, voci) {
  const scegli = (a, b, c) => ((a ?? '') === (b ?? '') ? c ?? '' : a)
  const quanti = Math.max(ora.pezzi?.length ?? 0, voci.pezzi?.length ?? 0)
  return {
    ...Object.fromEntries(CAMPI.map(([k]) => [k, scegli(ora[k], prima[k], voci[k])])),
    pezzi: Array.from({ length: quanti },
      (_, i) => scegli(ora.pezzi?.[i], prima.pezzi?.[i], voci.pezzi?.[i])),
  }
}

const mm = (v) => String(v).replace('.', ',')

// `pezzi`: quelli della distinta, nello stesso ordine. Con uno solo basta il titolo.
export default function Cartiglio({ voci, pezzi = [], lavora, onSalva }) {
  const [bozza, setBozza] = useState(voci)
  // Il disegno si rifà in qualche secondo: quel che si scrive intanto non va perso.
  const inviata = useRef(voci)
  useEffect(() => {
    const prima = inviata.current
    inviata.current = voci
    setBozza((ora) => unisci(ora, prima, voci))
  }, [voci])
  const nomi = pezzi.map((_, i) => bozza.pezzi?.[i] ?? '')
  const cambiato = CAMPI.some(([k]) => (bozza[k] ?? '') !== (voci[k] ?? ''))
    || nomi.some((n, i) => n !== (voci.pezzi?.[i] ?? ''))

  return (
    <form className="cartiglio" onSubmit={(e) => { 
      e.preventDefault()
      inviata.current = { ...bozza, pezzi: nomi }
      onSalva(inviata.current)
    }}>
      <h2>Dati sul foglio</h2>
      {!(voci.materiale && voci.tolleranza) && (
        <p className="hint">
          Materiale e tolleranze non sono nel modello 3D: se il disegno va in officina, scrivili qui.
        </p>
      )}
      {CAMPI.map(([k, nome, esempio]) => (
        <label key={k}>
          {nome}
          <input value={bozza[k] ?? ''} placeholder={esempio} maxLength={60}
                 onChange={(e) => setBozza({ ...bozza, [k]: e.target.value })} />
        </label>
      ))}
      {pezzi.length > 1 && (
        <fieldset>
          <legend>Nomi dei pezzi</legend>
          {pezzi.map((p, i) => (
            <label key={i}>
              Pezzo {i + 1}, {p.ingombro.map(mm).join(' × ')} mm
              <input value={nomi[i]} placeholder={i ? 'es. Coperchio' : 'es. Scatola'} maxLength={60}
                     onChange={(e) => setBozza({
                       ...bozza, pezzi: nomi.map((n, j) => (j === i ? e.target.value : n)),
                     })} />
            </label>
          ))}
        </fieldset>
      )}
      <button type="submit" disabled={!cambiato || lavora}>
        {lavora ? 'Aggiorno…' : 'Aggiorna il disegno'}
      </button>
    </form>
  )
}
