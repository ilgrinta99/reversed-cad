import { useCallback, useEffect, useRef, useState } from 'react'
import { api, eseguiJob } from '../api.js'
import Anteprima from './Anteprima.jsx'
import Cartiglio from './Cartiglio.jsx'
import Verdetto from './Verdetto.jsx'

// Un disegno, dall'inizio alla fine: parte da solo se non c'è ancora, mostra a
// che punto è, poi il foglio con accanto il verdetto e il PDF. Lo STEP si prepara
// dopo, senza far aspettare nessuno: chi vuole il disegno il disegno ce l'ha già.
export default function Disegno({ run, stepPossibile }) {
  const [summary, setSummary] = useState(null)
  const [artifacts, setArtifacts] = useState([])
  const [cartiglio, setCartiglio] = useState(null)
  const [righe, setRighe] = useState([])
  const [lavora, setLavora] = useState(false)
  const [errore, setErrore] = useState(null)
  const [step, setStep] = useState('')            // '' | 'preparo' | 'no'
  const [versione, setVersione] = useState(0)     // cambia a ogni ridisegno: scavalca la cache
  const partito = useRef(false)

  const rileggi = useCallback(async () => {
    const [s, a, c] = await Promise.all(
      [api.summary(run.id), api.artifacts(run.id), api.cartiglio(run.id)])
    setSummary(s); setArtifacts(a); setCartiglio(c); setVersione(Date.now())
    return [s, a]
  }, [run.id])

  const preparaStep = useCallback(async () => {
    setStep('preparo')
    try {
      await eseguiJob(run.id, 'step')
      setArtifacts(await api.artifacts(run.id))
      setStep('')
    } catch { setStep('no') }
  }, [run.id])

  const disegna = useCallback(async () => {
    setLavora(true); setErrore(null); setRighe([])
    try {
      await eseguiJob(run.id, 'draw', (r) => {
        // «[draw] avviato» è della coda dei job, non di questo disegno.
        if (!r.startsWith('[')) setRighe((prima) => [...prima, r])
      })
      await rileggi()
      return true
    } catch (e) {
      setErrore(e.message)
      return false
    } finally { setLavora(false) }
  }, [run.id, rileggi])

  useEffect(() => {
    if (partito.current) return
    partito.current = true
    ;(async () => {
      try {
        const [s, a] = await rileggi()
        const pronto = s.stato !== 'da_disegnare' || await disegna()
        if (pronto && stepPossibile && !a.some((x) => x.path === 'pezzo.step')) preparaStep()
      } catch (e) { setErrore(e.message) }
    })()
  }, [rileggi, disegna, preparaStep, stepPossibile])

  const fatto = summary && summary.stato !== 'da_disegnare'
  const fogli = artifacts.map((a) => a.path).filter((p) => /^drawing_p\d+\.svg$/.test(p))
    .sort((a, b) => parseInt(a.slice(9), 10) - parseInt(b.slice(9), 10))

  async function aggiorna(voci) {
    try {
      await api.salvaCartiglio(run.id, voci)
    } catch (e) { setErrore(e.message); return false }
    return disegna()
  }

  if (errore && !fatto) {
    return (
      <div className="panel" role="alert">
        <h2>Non sono riuscito a disegnare questo file</h2>
        <p>{errore}</p>
        <p className="hint">
          Prova a esportarlo di nuovo da Tinkercad (Esporta, poi .OBJ) e ricaricalo.
        </p>
        <div className="row">
          <button className="primary" onClick={() => { window.location.hash = '' }}>
            Carica un altro file
          </button>
          <button onClick={disegna}>Riprova</button>
        </div>
      </div>
    )
  }

  if (!fatto) return <Avanzamento nome={run.mesh_name} righe={righe} />

  return (
    <div className="disegno">
      <Anteprima runId={run.id} fogli={fogli} versione={versione} attenua={lavora} />
      <aside>
        <Verdetto summary={summary} />
        <Scarica runId={run.id} nome={cartiglio?.titolo} artifacts={artifacts}
                 versione={versione} step={step} fermo={lavora} />
        {cartiglio && (
          <Cartiglio voci={cartiglio} pezzi={summary.pezzi} lavora={lavora} onSalva={aggiorna} />
        )}
        {errore && <p className="error" role="alert">Il disegno non è stato aggiornato: {errore}</p>}
      </aside>
    </div>
  )
}

function Avanzamento({ nome, righe }) {
  return (
    <div className="panel avanzamento" role="status">
      <h2>Disegno «{nome}»</h2>
      <p className="hint">Di solito bastano 15 secondi. Un modello con molti dettagli ne chiede di più.</p>
      <ol className="passaggi">
        {righe.map((r, i) => (
          <li key={i} className={i === righe.length - 1 ? 'incorso' : 'fatto'}>
            <span className="segno" />{r}
          </li>
        ))}
        {!righe.length && <li className="incorso"><span className="segno" />Comincio…</li>}
      </ol>
    </div>
  )
}

function Scarica({ runId, nome, artifacts, versione, step, fermo }) {
  const c = (p) => artifacts.some((a) => a.path === p)
  const url = (p) => api.artifactUrl(runId, p, { nome, v: versione })
  return (
    <div className="scarica">
      <a className={`bottone primario ${fermo ? 'fermo' : ''}`} aria-disabled={fermo}
         href={fermo ? undefined : url('drawing.pdf')} download>
        {fermo ? 'Aggiorno il disegno…' : 'Scarica il PDF'}
      </a>
      <div className="altri">
        {c('drawing.dxf') && <a href={url('drawing.dxf')} download>Disegno in DXF</a>}
        {c('pezzo.step') && <a href={url('pezzo.step')} download>Modello in STEP</a>}
        {step === 'preparo' && <span className="hint">Preparo anche lo STEP…</span>}
        {step === 'no' && <span className="hint">STEP non disponibile per questo modello</span>}
      </div>
    </div>
  )
}
