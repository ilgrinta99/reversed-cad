import { api } from '../api.js'

const kb = (n) => (n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1)} kB`)

// Tutto quello che il run ha prodotto, compresi ingressi e intermedi.
export default function Downloads({ runId, artifacts }) {
  if (!artifacts?.length) return null
  return (
    <div className="panel">
      <h2>Tutti i file</h2>
      <p className="hint">
        «pezzo» è il modello caricato, «model» è quello ricostruito.
      </p>
      <ul className="files">
        {artifacts.map((a) => (
          <li key={a.path}>
            <a href={api.artifactUrl(runId, a.path)} download>
              {a.path} <span className="size">{kb(a.size)}</span>
            </a>
          </li>
        ))}
      </ul>
    </div>
  )
}
