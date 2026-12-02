import { Alert, App, Button, Checkbox, Form, Input, Select, Typography, Upload } from 'antd'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { papersApi } from '@/shared/api/papers'
import { PaperHelpTip } from './PaperHelpTip'

export function PaperUploadPage() {
  const navigate = useNavigate()
  const { message } = App.useApp()
  const [file, setFile] = useState<File | null>(null)
  const [presetDirection, setPresetDirection] = useState<string>()
  const [customDirection, setCustomDirection] = useState('')
  const [acknowledged, setAcknowledged] = useState(false)
  const [uploading, setUploading] = useState(false)
  const submit = async () => { if (!file || !acknowledged) return; setUploading(true); try { const direction = customDirection.trim() || presetDirection; const paper = await papersApi.upload(file, direction); message.success('论文已上传，正在解析'); navigate(`/papers/${paper.id}`) } catch { message.error('论文上传失败') } finally { setUploading(false) } }
  return <div className="papers-page papers-upload-page papers-upload-workspace"><section className="papers-upload-heading"><Typography.Title level={2}>上传论文</Typography.Title><Typography.Paragraph>确认文件、研究方向与隐私后，AI 将进行快速预读。</Typography.Paragraph></section><Form className="papers-upload-form" layout="vertical"><Form.Item label="PDF 文件" required><Upload.Dragger accept="application/pdf,.pdf" beforeUpload={(candidate) => { if (candidate.size > 100 * 1024 * 1024) { message.error('PDF 文件不能超过 100MB'); return Upload.LIST_IGNORE }; setFile(candidate as unknown as File); return false }} maxCount={1} onRemove={() => setFile(null)}><p>拖拽 PDF 到此处，或点击选择文件</p><Typography.Text type="secondary">仅支持不超过 100MB 的 PDF</Typography.Text></Upload.Dragger></Form.Item><Form.Item label="预设关注方向"><Select allowClear onChange={setPresetDirection} options={['AI+临床', 'AI+医学影像', 'AI+药学'].map((value) => ({ value, label: value }))} placeholder="不设置则使用通用相关性评估" value={presetDirection} /></Form.Item><Form.Item label="自定义关注方向"><Input maxLength={100} onChange={(event) => setCustomDirection(event.target.value)} placeholder="例如：药物发现与药代动力学" value={customDirection} /></Form.Item><section className="papers-upload-support"><Alert message="上传后会得到什么" description={<span>AI 会生成摘要、方法、结果、局限、相关性与推荐精读片段。<PaperHelpTip guidanceKey="preRead" /></span>} showIcon type="info" /><Checkbox checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)}>我已知晓：论文内容将发送到外部解析/分析服务，且仅自己可见。</Checkbox></section><Button disabled={!file || !acknowledged} loading={uploading} onClick={submit} type="primary">开始上传并预读</Button>{uploading ? <Typography.Text type="secondary">上传中，请勿重复提交。</Typography.Text> : null}</Form><p className="papers-privacy-notice">论文内容仅自己可见；解析与分析使用外部 API 服务。</p></div>
}
