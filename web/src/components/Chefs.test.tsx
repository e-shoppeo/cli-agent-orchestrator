import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { it, expect, vi } from 'vitest'
import { api, type Terminal } from '../api'
import { Chefs } from './Chefs'

it('opens a chef and saves the automatic message', async () => {
  vi.spyOn(api, 'chefs').mockResolvedValue([{ name: 'cms', directory: '/srv/cms', terminal: 't1', session: 'cao-chef-cms',
    reminder: { enabled: true, schedule: '0 */2 * * *', prompt_template: 'Où en est-on ?' } }])
  const start = vi.spyOn(api, 'openChef').mockResolvedValue({ id: 't1', session_name: 'cao-chef-cms', provider: 'claude_code' } as Terminal)
  const save = vi.spyOn(api, 'setChefReminder').mockResolvedValue()
  const open = vi.fn().mockResolvedValue(undefined)
  render(<Chefs open={open} />)
  fireEvent.click(await screen.findByText('Parler au chef cms'))
  await waitFor(() => expect(open).toHaveBeenCalledWith('cao-chef-cms', 't1', 'claude_code'))
  expect(start).toHaveBeenCalledWith('cms', '/srv/cms')
  await waitFor(() => expect(screen.queryByText('En cours…')).toBeNull())
  fireEvent.change(screen.getByLabelText('Fréquence cms'), { target: { value: '*/30 * * * *' } })
  fireEvent.change(screen.getByLabelText('Message cms'), { target: { value: 'Avance' } })
  fireEvent.click(screen.getByText('Enregistrer'))
  await waitFor(() => expect(save).toHaveBeenCalledWith('cms', '*/30 * * * *', 'Avance'))
})
