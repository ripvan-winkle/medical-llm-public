export function removeUnavailableDrafts<T>(drafts: Map<string, T>, scope: { userId: number; conversationId: number; workspaceKey: string }, messages: Array<{ id: string; role: string; usedKnowledgeBase?: boolean; citations?: unknown[]; fallbackReason?: string | null }>) {
  for (const message of messages) {
    if (message.role === 'assistant' && (!message.usedKnowledgeBase || !message.citations?.length || message.fallbackReason)) {
      drafts.delete(`${scope.userId}:${scope.conversationId}:${scope.workspaceKey}:${message.id}`)
    }
  }
}

export function isDefinitiveReviewDenial(status: number | undefined) {
  return status === 403 || status === 404 || status === 409
}
