import { useEffect, useState } from 'react'
import { api } from '../api.js'
import ModelViewer from './ModelViewer.jsx'

// I fogli come usciranno dal PDF, più il modello da girare in mano.
export default function Anteprima({ runId, fogli, versione, attenua }) {
  const [scelta, setScelta] = useState(0)          // indice del foglio, o '3d'
  const [grande, setGrande] = useState(false)
  const [svg, setSvg] = useState(null)
  const foglio = scelta === '3d' ? null : fogli[Math.min(scelta, fogli.length - 1)]

  useEffect(() => {
    if (!foglio) return
    let vivo = true
    api.artifactText(runId, foglio, versione).then((t) => vivo && setSvg(t), () => vivo && setSvg(null))
    return () => { vivo = false }
  }, [runId, foglio, versione])

  return (
    <section className={`anteprima ${attenua ? 'attenua' : ''}`}>
      <div className="row schede" role="tablist" aria-label="Fogli">
        {fogli.map((f, i) => (
          <button key={f} role="tab" aria-selected={scelta === i} onClick={() => setScelta(i)}>
            Foglio {i + 1}
          </button>
        ))}
        <button role="tab" aria-selected={scelta === '3d'} onClick={() => setScelta('3d')}>
          Modello 3D
        </button>
        <div className="spacer" />
        {foglio && (
          <button aria-pressed={grande} onClick={() => setGrande(!grande)}>
            {grande ? 'Adatta alla pagina' : 'Ingrandisci'}
          </button>
        )}
      </div>
      {scelta === '3d'
        ? <ModelViewer runId={runId} modelPath="pezzo.stl" hasModel semplice />
        : svg && <div className={`drawing ${grande ? 'grande' : ''}`} tabIndex={0}
                      dangerouslySetInnerHTML={{ __html: svg }} />}
    </section>
  )
}
