import { useEffect, useState } from 'react'
import { api } from '../api.js'

const quando = (iso) => new Date(iso).toLocaleString('it-IT',
  { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export default function Recenti({ onApri }) {
  const [runs, setRuns] = useState([])
  useEffect(() => {
    api.listRuns().then((r) => setRuns(r.filter((x) => x.part_id === 'auto').slice(0, 8)), () => {})
  }, [])
  if (!runs.length) return null
  return (
    <section className="recenti">
      <h2>Disegni recenti</h2>
      <ul>
        {runs.map((r) => (
          <li key={r.id}>
            <button onClick={() => onApri(r.id)}>
              <span>{r.title}</span>
              <time dateTime={r.created_at}>{quando(r.created_at)}</time>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
