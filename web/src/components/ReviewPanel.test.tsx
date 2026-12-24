import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { it, expect, vi } from 'vitest'
import { api } from '../api'
import { ReviewPanel } from './ReviewPanel'

it('binds two personal Claude aliases and sends Shopify to the second, without API by default', async () => {
  localStorage.clear()
  const accounts = ['one','two','review'].map(alias => ({alias,provider:alias==='review'?'codex':'claude_code',login:''}))
  vi.spyOn(api,'personalReviews').mockResolvedValue([])
  const start = vi.spyOn(api,'startReview').mockRejectedValue({detail:'Dépôt occupé'})
  render(<ReviewPanel accounts={accounts} open={vi.fn()} />)
  fireEvent.click(screen.getByText(/Superviseur/))
  const selects = screen.getAllByRole('combobox')
  const change = (el: HTMLElement,value: string) => fireEvent.change(el,{target:{value}})
  accounts.forEach((a,i) => change(selects[i],a.alias))
  change(screen.getByPlaceholderText(/Stripe/),'Adapter le thème Shopify')
  change(screen.getByPlaceholderText('/srv/projet'),'/srv/projet')
  change(selects[4],'npm')
  fireEvent.click(screen.getByText('Lancer two → review'))
  await waitFor(() => expect(start).toHaveBeenCalledWith(expect.objectContaining({
    claude1:'one', claude2:'two', codex:'review', topic:'shopify', connectors:[], tests:'npm',
  })))
  expect(await screen.findByRole('alert')).toHaveTextContent('Dépôt occupé')
  vi.restoreAllMocks()
})
