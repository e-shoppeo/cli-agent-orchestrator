import { describe, it, expect } from 'vitest'
import { suggestTopic } from './PersonalAgents'

describe('personal routing', () => {
  it.each([
    ['Modifier le thème Shopify', 'shopify'],
    ['Intégrer Google Pay à Stripe', 'payments'],
    ['Ajuster les MID', 'routing'],
    ['Modifier le CMS', 'cms'],
    ['Stripe et Shopify', ''],
    ['Écrire des tests', ''],
  ])('%s', (task, expected) => expect(suggestTopic(task)).toBe(expected))
})
