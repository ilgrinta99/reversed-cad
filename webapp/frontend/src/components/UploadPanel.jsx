import { useState } from 'react'
import { api } from '../api.js'

// Si lascia cadere il file e parte da solo. I formati accettati arrivano da
// /api/health: è il server a saperli leggere, un secondo elenco divergerebbe.
const FORMATI_DI_RISERVA = ['.obj', '.stl', '.ply', '.wrl']

export default function UploadPanel({ onCreated, formats }) {
  const accettati = formats?.length ? formats : FORMATI_DI_RISERVA
  const [sopra, setSopra] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function carica(files) {
    const scelti = [...files]
    if (busy || !scelti.length) return
    // Tinkercad esporta l'OBJ insieme al suo .mtl: se arrivano in due, va bene.
    const mesh = scelti.find((f) => accettati.some((s) => f.name.toLowerCase().endsWith(s)))
    if (!mesh) {
      const zip = scelti.some((f) => f.name.toLowerCase().endsWith('.zip'))
      setError(zip
        ? 'Questo è un archivio .zip. Aprilo e trascina qui il file .obj che c’è dentro.'
        : `Non so leggere «${scelti[0].name}». Da Tinkercad scegli Esporta, poi .OBJ o .STL.`)
      return
    }
    setError(null)
    setBusy(true)
    try {
      onCreated(await api.createRun(mesh, []))
    } catch (e) {
      setError(`Il file non è stato caricato: ${e.message}`)
      setBusy(false)
    }
  }

  return (
    <>
      <label
        className={`rilascio ${sopra ? 'sopra' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setSopra(true) }}
        onDragLeave={() => setSopra(false)}
        onDrop={(e) => { e.preventDefault(); setSopra(false); carica(e.dataTransfer.files) }}
      >
        <input type="file" multiple accept={[...accettati, '.mtl'].join(',')} disabled={busy}
               onChange={(e) => { carica(e.target.files); e.target.value = '' }} />
        <strong>{busy ? 'Carico il file…' : 'Trascina qui il modello 3D'}</strong>
        <span className="bottone">Scegli un file</span>
        <span className="hint">
          {accettati.join(', ')} · misure in millimetri, come le esporta Tinkercad
        </span>
      </label>
      {error && <p className="error" role="alert">{error}</p>}
    </>
  )
}
