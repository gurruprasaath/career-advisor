import { useQuery } from '@tanstack/react-query'
import { apiRequest } from './client'
import type { JobRecommendation } from './types'

export function useJobRecommendations(journeyId?: number) {
  return useQuery({
    queryKey: ['job-recommendations', journeyId],
    queryFn: () =>
      apiRequest<JobRecommendation[]>(
        `/api/jobs/recommendations${journeyId != null ? `?journey_id=${journeyId}` : ''}`,
      ),
    retry: false,
  })
}
