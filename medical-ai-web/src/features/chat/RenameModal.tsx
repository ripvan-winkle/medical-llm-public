import { useEffect } from 'react'
import { Form, Input, Modal } from 'antd'

interface RenameModalProps {
  currentTitle: string
  isOpen: boolean
  isSaving: boolean
  onCancel: () => void
  onSubmit: (title: string) => void
}

interface RenameFormValues {
  title: string
}

export function RenameModal({ currentTitle, isOpen, isSaving, onCancel, onSubmit }: RenameModalProps) {
  const [form] = Form.useForm<RenameFormValues>()

  useEffect(() => {
    if (isOpen) {
      form.setFieldsValue({ title: currentTitle })
    }
  }, [currentTitle, form, isOpen])

  return (
    <Modal
      confirmLoading={isSaving}
      destroyOnHidden
      okText="保存"
      onCancel={onCancel}
      onOk={() => form.submit()}
      open={isOpen}
      title="重命名会话"
    >
      <Form form={form} layout="vertical" onFinish={(values) => onSubmit(values.title)} requiredMark={false}>
        <Form.Item
          label="会话标题"
          name="title"
          rules={[
            { required: true, message: '请输入会话标题' },
            { max: 120, message: '标题不能超过 120 个字符' },
            {
              validator: (_, value: string | undefined) =>
                value?.trim() ? Promise.resolve() : Promise.reject(new Error('标题不能只包含空格')),
            },
          ]}
        >
          <Input autoFocus maxLength={120} placeholder="请输入新的会话标题" />
        </Form.Item>
      </Form>
    </Modal>
  )
}
