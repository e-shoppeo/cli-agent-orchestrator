export const topics = { payments: 'Connecteurs PSP', routing: 'Routage des MID', shopify: 'Thèmes Shopify', cms: 'CMS' }
type Topic = keyof typeof topics
export function suggestTopic(text: string): Topic | '' {
  const rules: Record<Topic, RegExp> = {
    payments: /\b(stripe|psp|hipay|truevo|google pay|apple pay|paypal)\b/i,
    routing: /\b(routage|routing|mids?)\b/i,
    shopify: /\b(shopify|liquid)\b/i,
    cms: /\bcms\b/i,
  }
  const matches = (Object.keys(rules) as Topic[]).filter(k => rules[k].test(text))
  return matches.length === 1 ? matches[0] : ''
}
