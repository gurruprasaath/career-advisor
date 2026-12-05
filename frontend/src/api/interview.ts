import { useQuery } from '@tanstack/react-query'
import { apiRequest } from './client'
import type { InterviewTips } from './types'

export function useInterviewTips(journeyId?: number) {
  return useQuery({
    queryKey: ['interview-tips', journeyId],
    queryFn: () =>
      apiRequest<InterviewTips>(`/api/interview-tips${journeyId != null ? `?journey_id=${journeyId}` : ''}`),
    retry: false,
  })
}
