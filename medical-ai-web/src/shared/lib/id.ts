/** crypto.randomUUID() 兼容封装，覆盖 Node 旧版本和非 HTTPS 场景 */
export function generateId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  // fallback: crypto.getRandomValues（Node 14+ / 所有现代浏览器）
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = crypto.getRandomValues(new Uint8Array(1))[0]
    return c === 'x' ? (r & 0xf).toString(16) : ((r & 0x3) | 0x8).toString(16)
  })
}
