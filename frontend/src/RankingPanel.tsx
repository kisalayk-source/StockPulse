import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { LoaderCircle, RefreshCw } from 'lucide-react'
import { api, type RankingResponse, type RankingRow } from './api'
import { formatPercent } from './format'

type LoadState = 'idle' | 'loading' | 'ready' | 'error'

function stateLabel(value?: string) {
  return value ? value.replaceAll('_', ' ') : '—'
}

export function RankingPanel({
  symbol,
  favoriteTickers,
  onSelectSymbol,
}: {
  symbol: string
  favoriteTickers: string[]
  onSelectSymbol: (symbol: string) => void
}) {
  const [state, setState] = useState<LoadState>('idle')
  const [data, setData] = useState<RankingResponse | null>(null)
  const [error, setError] = useState('')

  const favoriteKey = favoriteTickers.join(',')
  const requestIdRef = useRef(0)
  const load = useCallback(async () => {
    const requestId = ++requestIdRef.current
    setState('loading')
    setError('')
    try {
      const payload = await api.ranking(favoriteKey ? favoriteKey.split(',') : [], '5d', symbol)
      if (requestId !== requestIdRef.current) return
      setData(payload)
      setState('ready')
    } catch (reason) {
      if (requestId !== requestIdRef.current) return
      setData(null)
      setError(reason instanceof Error ? reason.message : 'Unable to rank the universe')
      setState('error')
    }
  }, [favoriteKey, symbol])

  useEffect(() => {
    const handle = window.setTimeout(() => { void load() }, 300)
    return () => window.clearTimeout(handle)
  }, [load])

  const selected = useMemo(
    () => data?.ranked.find((row) => row.ticker === symbol.toUpperCase()) || data?.ranked[0] || null,
    [data, symbol],
  )

  return (
    <section className="card ranking-card">
      <div className="card-heading">
        <div>
          <span className="eyebrow">HMM · GNN · XGBOOST</span>
          <h2>Universe ranking</h2>
        </div>
        <button className="icon-button" type="button" onClick={() => void load()} aria-label="Refresh ranking" disabled={state === 'loading'}>
          {state === 'loading' ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />}
        </button>
      </div>
      <p className="ranking-note">
        Hidden Markov model predicts the next state, a graph neural net marks each company from its connections, and XGBoost ranks the names. Hybrid BUY/HOLD/SELL stance stays separate.
      </p>
      {state === 'loading' && !data ? <div className="movers-status"><LoaderCircle className="spin" size={16} /> Ranking {symbol} and related names…</div> : null}
      {state === 'error' ? <div className="movers-status error">{error} <button type="button" onClick={() => void load()}>Retry</button></div> : null}
      {data?.ranked.length ? (
        <>
          <div className="movers-table-wrap">
            <table className="movers-table ranking-table">
              <caption className="sr-only">Cross-sectional ranking</caption>
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">Symbol</th>
                  <th scope="col">Score</th>
                  <th scope="col">HMM now</th>
                  <th scope="col">HMM next</th>
                  <th scope="col">GNN mark</th>
                  <th scope="col">5d</th>
                </tr>
              </thead>
              <tbody>
                {data.ranked.map((row: RankingRow) => (
                  <tr key={row.ticker} className={row.ticker === symbol.toUpperCase() ? 'selected' : undefined}>
                    <td>{row.rank}</td>
                    <td>
                      <button type="button" onClick={() => onSelectSymbol(row.ticker)}>
                        {row.ticker}
                      </button>
                    </td>
                    <td>{row.score == null ? '—' : row.score.toFixed(3)}</td>
                    <td>{stateLabel(row.hmmCurrentState)}</td>
                    <td>
                      {stateLabel(row.hmmNextState)}
                      {row.hmmNextStateProbability == null ? '' : ` ${formatPercent(row.hmmNextStateProbability, false)}`}
                    </td>
                    <td>{row.gnnScore == null ? '—' : row.gnnScore.toFixed(2)}</td>
                    <td className={(row.return5d || 0) >= 0 ? 'positive' : 'negative'}>{formatPercent(row.return5d, false)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {selected ? (
            <div className="ranking-connections">
              <strong>{selected.ticker} connections</strong>
              {selected.neighbors.length ? (
                <ul>
                  {selected.neighbors.map((neighbor) => (
                    <li key={neighbor.ticker}>
                      <button type="button" onClick={() => onSelectSymbol(neighbor.ticker)}>{neighbor.ticker}</button>
                      <span>{neighbor.kinds.join(', ') || 'linked'}{neighbor.weight == null ? '' : ` · ${neighbor.weight.toFixed(2)}`}</span>
                    </li>
                  ))}
                </ul>
              ) : <p>No stored sector, holder, or correlation links for this name yet.</p>}
            </div>
          ) : null}
          <p className="disclaimer">{data.note || 'Research ranking only. This never places orders.'}{data.method ? ` Method: ${data.method.replaceAll('_', ' ')}.` : ''}</p>
        </>
      ) : state === 'ready' ? <div className="movers-status">No ranking is available for this universe.</div> : null}
    </section>
  )
}
