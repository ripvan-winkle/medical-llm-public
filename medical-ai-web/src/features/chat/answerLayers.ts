export type AnswerLayer = Record<'结论' | '查看证据', string>

export function parseAnswerLayers(content: string, fallbackReason?: string | null): AnswerLayer | null {
  const matches = [...content.matchAll(/^##\s+(结论|查看证据)\s*$/gm)]
  if (matches.length === 0) {
    return fallbackReason === 'safety_risk'
      ? { 结论: content, 查看证据: '' }
      : null
  }
  const layers: AnswerLayer = { 结论: '', 查看证据: '' }
  for (const [index, match] of matches.entries()) {
    const title = match[1] as keyof AnswerLayer
    const start = match.index! + match[0].length
    const end = matches[index + 1]?.index ?? content.length
    layers[title] = content.slice(start, end).trim()
  }
  const prefix = content.slice(0, matches[0].index).trim()
  if (prefix) layers.结论 = [prefix, layers.结论].filter(Boolean).join('\n\n')
  return layers
}
