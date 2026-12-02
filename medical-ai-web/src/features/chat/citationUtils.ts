/**
 * V2.3 引用工具函数
 * - highlightTerms: 在文本中高亮 query 关键词
 * - matchScoreColor: 根据匹配度返回 Ant Design Tag 颜色
 */
import type { ReactNode } from 'react'
import { createElement } from 'react'

const EN_STOPWORDS = new Set(['about', 'does', 'from', 'have', 'into', 'that', 'them', 'they', 'this', 'what', 'when', 'where', 'which', 'with'])

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function englishVariants(term: string) {
  const normalized = term.toLowerCase()
  const variants = new Set([normalized])
  if (normalized.endsWith('ies') && normalized.length > 4) variants.add(`${normalized.slice(0, -3)}y`)
  if (normalized.endsWith('es') && normalized.length > 4) variants.add(normalized.slice(0, -2))
  if (normalized.endsWith('s') && normalized.length > 3) variants.add(normalized.slice(0, -1))
  if (normalized.endsWith('ing') && normalized.length > 5) variants.add(normalized.slice(0, -3))
  if (normalized.endsWith('ed') && normalized.length > 4) variants.add(normalized.slice(0, -2))
  return [...variants]
}

function queryTerms(query: string) {
  const normalized = query.trim()
  if (!normalized) return []

  const zhTerms = normalized.match(/[\u4e00-\u9fff]{2,}/g) ?? []
  const enTerms = normalized.match(/[A-Za-z][A-Za-z-]{2,}/g) ?? []
  const variants = new Set<string>()

  zhTerms.forEach((term) => variants.add(term))
  enTerms
    .map((term) => term.toLowerCase())
    .filter((term) => !EN_STOPWORDS.has(term))
    .forEach((term) => englishVariants(term).forEach((variant) => variants.add(variant)))

  return [...variants].sort((left, right) => right.length - left.length)
}

/**
 * 在 text 中高亮 query 关键词（长度 >= 2 的词）。
 * 返回 (string | ReactNode)[] 供 JSX 渲染。
 */
export function highlightTerms(text: string, query: string): (string | ReactNode)[] {
  if (!query || !text) return [text]

  const terms = queryTerms(query)
  if (!terms.length) return [text]

  const escaped = terms.map(escapeRegExp)
  const pattern = new RegExp(`(${escaped.join('|')})`, 'gi')

  const parts = text.split(pattern)
  return parts.map((part, i) => {
    if (part && pattern.test(part)) {
      pattern.lastIndex = 0
      return createElement('mark', { key: i, className: 'citation-term-highlight' }, part)
    }
    pattern.lastIndex = 0
    return part
  })
}

/**
 * 根据 match_score 返回 Ant Design Tag 颜色。
 * - >= 0.7: green（高相关）
 * - >= 0.4: blue（中等）
 * - <  0.4: 返回 undefined（不显示 Badge）
 */
export function matchScoreColor(score: number): 'green' | 'blue' | undefined {
  if (score >= 0.7) return 'green'
  if (score >= 0.4) return 'blue'
  return undefined
}
