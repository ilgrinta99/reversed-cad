// È pronto o no, e perché. Le frasi le scrive il server (`parts/auto/summary.py`),
// accanto ai numeri che descrivono.
const mm = (v) => String(v).replace('.', ',')

export default function Verdetto({ summary }) {
  const pronto = summary.stato === 'pronto'
  const conFoglio = summary.pezzi.some((p) => p.foglio)      // i disegni vecchi non lo dicono
  return (
    <section className={`verdetto ${pronto ? 'ok' : 'warn'}`}>
      <h2>{pronto ? 'Disegno pronto' : 'Da verificare prima di produrre'}</h2>
      {summary.frasi.map((f) => <p key={f}>{f}</p>)}
      {!pronto && (
        <ul>
          {summary.motivi.slice(0, 6).map((m) => <li key={m}>{m}</li>)}
          {summary.motivi.length > 6 && <li>e altri {summary.motivi.length - 6} punti</li>}
        </ul>
      )}
      {summary.pezzi.length > 1 && (
        <table>
          <thead><tr><th>Pezzo</th><th>Quantità</th><th>Ingombro (mm)</th>{conFoglio && <th>Foglio</th>}</tr></thead>
          <tbody>
            {summary.pezzi.map((p, i) => (
              <tr key={i}>
                <td>{p.nome}</td><td>{p.quantita}</td>
                <td>{p.ingombro.map(mm).join(' × ')}</td>
                {conFoglio && <td>{p.foglio}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <details>
        <summary>Cosa è stato controllato</summary>
        <ul className="prove">
          {summary.prove.map((p) => (
            <li key={p.nome}>
              <span className={`pallino ${p.ok ? 'ok' : 'warn'}`} />
              <span><strong>{p.nome}</strong>: {p.quanti} {p.che_cosa}
                {p.scarto_mm != null && `, scarto massimo ${p.scarto_mm.toFixed(3).replace('.', ',')} mm`}
              </span>
            </li>
          ))}
        </ul>
      </details>
    </section>
  )
}
