import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import Pipeline from './Pipeline.jsx'
import Riepilogo from './Riepilogo.jsx'
import DecisionCards from './DecisionCards.jsx'
import DimensionTable from './DimensionTable.jsx'
import JobLog from './JobLog.jsx'
import ModelViewer from './ModelViewer.jsx'
import Downloads from './Downloads.jsx'

// La ricostruzione parametrica: un solido fatto di prismi, fori e cupole con le
// quote modificabili. È un'approssimazione dichiarata, e il disegno non la usa.
export default function Tecnica({ run, onChanged, onVariante }) {
  const [readiness, setReadiness] = useState(null)
  const [artifacts, setArtifacts] = useState([])
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState(null)

  const refresh = useCallback(async () => {
    try {
      const [r, a, s] = await Promise.all(
        [api.readiness(run.id), api.artifacts(run.id), api.summary(run.id)])
      setReadiness(r); setArtifacts(a); setSummary(s.modello)
      onChanged()
    } catch (e) { setError(e.message) }
  }, [run.id, onChanged])

  useEffect(() => { refresh() }, [refresh])

  const has = (name) => artifacts.some((a) => a.path === name)
  const modelPath = has('preview.stl') ? 'preview.stl' : has('model.stl') ? 'model.stl' : null
  const buildable = readiness?.buildable ?? false
  const blockingCount = readiness?.blocking?.length ?? 0
  const analysed = (run.provenance?.dimensions?.length ?? 0) > 0

  return (
    <section className="tecnica">
      {error && <p className="error" role="alert">{error}</p>}
      <Pipeline
        runId={run.id}
        onFinito={refresh}
        disabled={analysed && !buildable}
        disabledReason={analysed && !buildable
          ? `${blockingCount} misure non sono né misurate né approvate: rispondi prima alle domande qui sotto.`
          : null}
      />
      <Riepilogo summary={summary} />
      {analysed && (
        <DecisionCards runId={run.id} decisions={run.decisions} analysed tecnico
                       bloccanti={!buildable} onChanged={refresh} />
      )}
      {modelPath && (
        <ModelViewer runId={run.id} modelPath={modelPath} hasModel
                     hasDeviation={has('deviation.json')} />
      )}
      {analysed && (
        <DimensionTable runId={run.id} provenance={run.provenance} onChanged={refresh} />
      )}
      <JobLog runId={run.id} kind="analyze" label="Misura del file"
              hint="Corpi, ingombri, pareti, raccordi, fori, cupole. Da qui escono le
                    quote del registro e le domande da risolvere."
              onFinished={refresh} />
      <JobLog runId={run.id} kind="build" label="Costruzione del solido"
              hint="Costruisce i solidi dalle quote approvate ed esporta STEP e STL."
              disabled={!analysed || !buildable} onFinished={refresh} />
      <JobLog runId={run.id} kind="compare" label="Confronto con la mesh"
              hint="Distanza fra la superficie costruita e il file di partenza."
              disabled={!modelPath} onFinished={refresh} />
      <Downloads runId={run.id} artifacts={artifacts} />
      <div className="panel">
        <h2>Varianti</h2>
        <p className="hint">
          Una variante riparte dallo stesso file con quote diverse e lascia intatta questa prova.
        </p>
        <button onClick={() => api.forkRun(run.id).then(onVariante, (e) => setError(e.message))}>
          Crea variante
        </button>
      </div>
    </section>
  )
}
