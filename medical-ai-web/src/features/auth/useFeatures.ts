import { useQuery } from '@tanstack/react-query'
import { systemApi } from '@/shared/api/endpoints'

export function useFeatures() {
  const query = useQuery({ queryKey: ['features'], queryFn: systemApi.features, staleTime: 0, refetchInterval: 30_000, refetchOnWindowFocus: true, retry: false })
  return { ...query, data: query.isError ? undefined : query.data }
}
