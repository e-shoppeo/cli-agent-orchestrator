import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, type Project } from '../api'
import { ProjectsPanel } from './ProjectsPanel'

const project: Project = {
  id: 'aaaaaaaaaaaa', name: 'CMS', directory: '/srv/cms', repos: { api: '/srv/cms/api' }, pushed: {},
  branch: 'cao/cms-aaaaaa', memory: '', batches: [],
}
const claude = { provider: 'claude_code', alias: 'un', login: '', identity: 'a@example.org', duplicate_of: '' }

beforeEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  vi.spyOn(api, 'personalAccounts').mockResolvedValue([claude])
  vi.spyOn(api, 'projects').mockResolvedValue({ folders: ['/srv/cms'], projects: [{ id: project.id, name: 'CMS', directory: '/srv/cms', repos: ['api'] }] })
  vi.spyOn(api, 'project').mockResolvedValue(project)
})

describe('ProjectsPanel', () => {
  it('sends one message and shows who does each task', async () => {
    localStorage.setItem('cao.project', project.id)
    const task = { number: 1, title: 'Ajouter le prix', repo: 'api', phase: 'coding', account: 'Codex deux', reviewer: '', passes: 1, tokens: 0, detail: '', instructions: 'x' }
    const send = vi.spyOn(api, 'sendToProject').mockResolvedValue({
      ...project, batches: [{ id: 'b', text: 'fais tout', at: '', phase: 'working', account: '', reply: 'Une tâche.', detail: '', tokens: 0, active: true, tasks: [task] }],
    })
    render(<ProjectsPanel />)
    fireEvent.change(await screen.findByLabelText('Message'), { target: { value: 'fais tout' } })
    fireEvent.click(screen.getByText('Envoyer'))
    await waitFor(() => expect(send).toHaveBeenCalledWith(project.id, 'fais tout'))
    expect(await screen.findByText(/Ajouter le prix · Codex deux/)).toBeTruthy()
    expect(screen.queryByText(/sur GitHub/)).toBeNull()
  })

  it('connects an account with the link and the pasted code', async () => {
    vi.spyOn(api, 'personalAccounts').mockResolvedValue([{ ...claude, identity: '' }])
    vi.spyOn(api, 'startLogin').mockResolvedValue({ active: true, ok: false, url: 'https://claude.ai/x', code: '', needs_code: true })
    const code = vi.spyOn(api, 'sendLoginCode').mockResolvedValue({ active: false, ok: true, url: '', code: '', needs_code: true })
    render(<ProjectsPanel />)
    fireEvent.click(await screen.findByText('Connecter'))
    expect((await screen.findByText(/Ouvrir la page/)).getAttribute('href')).toBe('https://claude.ai/x')
    fireEvent.change(screen.getByLabelText('Code de connexion'), { target: { value: 'abc#def' } })
    fireEvent.click(screen.getByText('Valider'))
    await waitFor(() => expect(code).toHaveBeenCalledWith(expect.objectContaining({ alias: 'un' }), 'abc#def'))
  })
})
