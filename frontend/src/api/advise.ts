import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest, apiUpload } from './client'
import type { AdviseJobView, AdviseRequest } from './types'

interface RolesResponse {
  roles: string[]
}

export function useRoles() {
  return useQuery({
    queryKey: ['roles'],
    queryFn: () => apiRequest<RolesResponse>('/api/roles'),
  })
}

export function useStartAdvise() {
  return useMutation<AdviseJobView, Error, AdviseRequest>({
    mutationFn: (payload) =>
      apiRequest<AdviseJobView>('/api/advise', {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
  })
}

export function useAdviseJob(jobId: string | null) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: ['advise-job', jobId],
    queryFn: () => apiRequest<AdviseJobView>(`/api/advise/jobs/${jobId}`),
    enabled: !!jobId,
    retry: false,
    refetchInterval: (q) => {
      const status = q.state.data?.status
      return status === 'queued' || status === 'running' ? 1000 : false
    },
  })
  const status = query.data?.status
  const seenDone = useRef<string | null>(null)
  useEffect(() => {
    if (status !== 'done' || seenDone.current === jobId) return
    seenDone.current = jobId
    for (const key of ['journeys', 'competency-history', 'job-recommendations', 'interview-tips']) {
      queryClient.invalidateQueries({ queryKey: [key] })
    }
  }, [status, jobId, queryClient])
  return query
}

interface ExtractPdfResponse {
  text: string
}

export function useExtractPdf() {
  return useMutation({
    mutationFn: (file: File) => {
      const formData = new FormData()
      formData.append('file', file)
      return apiUpload<ExtractPdfResponse>('/api/extract_pdf', formData)
    },
  })
}
