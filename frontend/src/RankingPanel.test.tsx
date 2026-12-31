import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { RankingPanel } from './RankingPanel'

vi.mock('./api', () => ({
  api: {
    ranking: vi.fn(async () => ({
      horizon: '5d',
      method: 'xgboost_ranker',
      universe: ['NVDA', 'AAPL'],
      note: 'Research ranking only.',
      ranked: [
        {
          rank: 1,
          ticker: 'NVDA',
          score: 1.25,
          hmmCurrentState: 'BULL',
          hmmNextState: 'BULL',
          hmmNextStateProbability: 0.71,
          gnnScore: 0.88,
          return5d: 0.04,
          neighbors: [{ ticker: 'AAPL', weight: 0.6, kinds: ['correlation'] }],
        },
        {
          rank: 2,
          ticker: 'AAPL',
          score: 0.4,
          hmmCurrentState: 'SIDEWAYS',
          hmmNextState: 'BULL',
          hmmNextStateProbability: 0.52,
          gnnScore: 0.41,
          return5d: 0.01,
          neighbors: [{ ticker: 'NVDA', weight: 0.6, kinds: ['correlation'] }],
        },
      ],
    })),
  },
}))

describe('RankingPanel', () => {
  it('renders HMM next state, GNN marks, and company connections', async () => {
    render(<RankingPanel symbol="NVDA" favoriteTickers={['AAPL']} onSelectSymbol={() => undefined} />)
    expect(await screen.findByText('Universe ranking')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'NVDA' })).toBeInTheDocument()
    expect(screen.getAllByText(/BULL/).length).toBeGreaterThan(0)
    expect(screen.getByText('0.88')).toBeInTheDocument()
    expect(screen.getByText('NVDA connections')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'AAPL' }).length).toBeGreaterThan(0)
  })
})
