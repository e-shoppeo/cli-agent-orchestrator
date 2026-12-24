export const topics = { payments: 'Connecteurs PSP', routing: 'Routage des MID', shopify: 'Thèmes Shopify', cms: 'CMS' }
type Topic = keyof typeof topics
// Same ranks as TOPIC_RANK in personal_review.py: the account is rank modulo account count.
const ranks: Record<Topic, number> = { payments: 0, shopify: 1, routing: 2, cms: 3 }
export const writerFor = (claudes: string[], topic: string) =>
  claudes.length && topic in ranks ? claudes[ranks[topic as Topic] % claudes.length] : ''
export const topicsFor = (claudes: string[], alias: string) =>
  (Object.keys(topics) as Topic[]).filter(t => writerFor(claudes, t) === alias).map(t => topics[t])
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
