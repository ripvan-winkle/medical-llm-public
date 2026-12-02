export type PaperGuidanceKey = 'preRead' | 'closeRead' | 'methodRead' | 'aiDraft' | 'notFound' | 'researchNote'

export const paperGuidance: Record<PaperGuidanceKey, { title: string; description: string }> = {
  preRead: { title: 'AI 快速预读', description: '适合先判断论文是否值得投入时间。它会给出摘要、相关性和推荐片段；重要结论仍应回原文核对。' },
  closeRead: { title: '精读原文', description: '打开与当前结论对应的英文原文片段，适合核对证据和上下文。原文是唯一证据。' },
  methodRead: { title: '方法精读', description: '从已解析原文整理数据、设计、验证和局限，帮助判断能否复用；不是全文翻译。' },
  aiDraft: { title: 'AI 草稿', description: '这是便于理解的 AI 生成内容，可能重新生成；请与英文原文和证据链接一起使用。' },
  notFound: { title: '原文未找到', description: '表示系统没有在已解析原文中找到可靠依据，不会用 AI 猜测补全。' },
  researchNote: { title: '研究笔记', description: '记录你的判断、启发和后续问题。笔记属于你，不会被 AI 重新分析覆盖。' },
}
