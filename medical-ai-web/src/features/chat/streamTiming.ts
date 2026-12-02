export function streamDurationSeconds(startedAt: number | null, finishedAt: number): number | undefined {
  if (startedAt == null || finishedAt < startedAt) return undefined
  return Math.round((finishedAt - startedAt) / 100) / 10
}
