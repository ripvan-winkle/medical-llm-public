import { Button, Card, Steps, Typography } from 'antd'
import { useState } from 'react'

const guideStorageKey = 'medical-ai-paper-study-guide-dismissed'

export function PaperStudyGuide() {
  const [visible, setVisible] = useState(() => window.localStorage.getItem(guideStorageKey) !== 'true')
  if (!visible) return null
  const dismiss = () => { window.localStorage.setItem(guideStorageKey, 'true'); setVisible(false) }
  return <Card className="paper-study-guide" title="从一篇论文开始"><Typography.Paragraph>这里帮助你快速判断一篇英文论文值不值得读、方法能否借鉴，并保存自己的研究结论。</Typography.Paragraph><Steps current={0} direction="vertical" items={[{ title: '上传论文', description: '选择 PDF，确认隐私后开始解析。' }, { title: '查看快速预读', description: '先看 AI 摘要、相关性和推荐片段。' }, { title: '核对英文原文', description: '从精读片段回到证据，不把 AI 草稿当原文。' }, { title: '使用方法精读', description: '集中查看数据、设计、验证和局限。' }, { title: '记录研究笔记', description: '保存可复用做法和自己的判断。' }]} /><Button className="paper-study-guide-dismiss" onClick={dismiss}>我知道了，开始使用</Button></Card>
}
