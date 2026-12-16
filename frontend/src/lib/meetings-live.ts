import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import api, { ApiError } from '@/lib/api'
import type { LiveState, LiveUnchanged, Phase } from '@/lib/meetings-types'

export const POLL_MS = 2500

type LiveReply = Omit<LiveState, 'received_at'> | LiveUnchanged

/**
 * The live state of a meeting. The server only sends data when something changed (`since`); after a lost connection
 * the next successful request returns the current state, so nothing is missed.
 */
export function useLiveMeeting(meetingId: string, enabled: boolean) {
  const qc = useQueryClient()
  const key = ['meeting-live', meetingId]
  const query = useQuery<LiveState, ApiError>({
    queryKey: key,
    enabled,
    refetchInterval: POLL_MS,
    refetchIntervalInBackground: false,
    retry: true,
    retryDelay: POLL_MS,
    queryFn: async () => {
      const previous = qc.getQueryData<LiveState>(key)
      const res = await api.get<LiveReply>(`/meetings/${meetingId}/live`, { params: previous ? { since: previous.rev } : {} })
      if (!res.data.changed && previous) return previous
      if (!res.data.changed) throw new Error('Unexpected empty live state')
      return { ...res.data, received_at: Date.now() }
    },
  })
  return { live: query.data, connectionLost: query.failureCount > 0, isLoading: query.isLoading }
}

/** Re-renders every second while `active`, so timers tick without asking the server. */
export function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return undefined
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [active])
  return now
}

/** Seconds the current phase has been running, corrected by the time since the server told us. */
export function phaseElapsed(live: LiveState, now: number): number {
  if (live.meeting.paused || live.meeting.status !== 'in_progress') return live.phase_elapsed_s
  return live.phase_elapsed_s + Math.max(0, (now - live.received_at) / 1000)
}

export function meetingElapsed(live: LiveState, now: number): number {
  if (live.meeting.status !== 'in_progress') return live.meeting_elapsed_s
  return live.meeting_elapsed_s + Math.max(0, (now - live.received_at) / 1000)
}

/** The timebox that applies right now: the item's own, else its phase's. */
export function currentTimebox(phases: Phase[], phaseKey: string | null, itemTimebox: number | null): number | null {
  if (itemTimebox) return itemTimebox
  return phases.find((p) => p.key === phaseKey)?.timebox_min ?? null
}
