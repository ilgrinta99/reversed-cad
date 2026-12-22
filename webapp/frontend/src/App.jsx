import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import UploadPanel from './components/UploadPanel.jsx'
import Recenti from './components/Recenti.jsx'
import Disegno from './components/Disegno.jsx'
import Tecnica from './components/Tecnica.jsx'

// Il percorso normale è uno: si lascia cadere un file, si guarda il disegno, si
// scarica il PDF. Niente da compilare e niente da scegliere prima di vederlo.
//
// La Modalità tecnica apre il resto — la ricostruzione parametrica con le sue
// quote, le sue domande e i suoi log — sotto al disegno, che non ne dipende.

const daIndirizzo = () => window.location.hash.replace(/^#/, '') || null

export default function App() {
  const [health, setHealth] = useState(null)
  const [runId, setRunId] = useState(daIndirizzo)
  const [run, setRun] = useState(null)
  const [tecnico, setTecnico] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    api.health().then(setHealth, () =>
      setError('Il server non risponde. Controlla che sia avviato e ricarica la pagina.'))
    const segui = () => setRunId(daIndirizzo())
    window.addEventListener('hashchange', segui)
    return () => window.removeEventListener('hashchange', segui)
  }, [])

  const rileggi = useCallback(async () => {
    if (!runId) return setRun(null)
    try {
      setRun(await api.getRun(runId))
    } catch {
      setError('Questo disegno non c’è più.')
      window.location.hash = ''
    }
  }, [runId])

  useEffect(() => { setRun(null); rileggi() }, [rileggi])

  const apri = (id) => { setError(null); window.location.hash = id }

  return (
    <>
      <header className="app">
        <h1>Dal modello 3D al disegno quotato</h1>
        <div className="spacer" />
        {run && (
          <>
            <label className="interruttore">
              <input type="checkbox" checked={tecnico}
                     onChange={(e) => setTecnico(e.target.checked)} />
              Modalità tecnica
            </label>
            <button onClick={() => apri('')}>Nuovo disegno</button>
          </>
        )}
      </header>

      <main>
        {error && <p className="error" role="alert">{error}</p>}
        {!runId && (
          <>
            <UploadPanel formats={health?.mesh_formats} onCreated={(r) => apri(r.id)} />
            <Recenti onApri={apri} />
          </>
        )}
        {run && <Disegno key={run.id} run={run} stepPossibile={!!health?.freecad} />}
        {run && tecnico && <Tecnica run={run} onChanged={rileggi} onVariante={(r) => apri(r.id)} />}
      </main>
    </>
  )
}
