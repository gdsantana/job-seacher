export const REFRESH_INTERVAL = 5 * 60_000

/** Share the pending request instead of starting another one. */
export function singleFlight<T>(load: () => Promise<T>): () => Promise<T> {
  let pending: Promise<T> | undefined
  return () => (pending ??= load().finally(() => { pending = undefined }))
}

/** Refresh when the page becomes visible and periodically while it stays visible. */
export function autoRefresh(refresh: () => void, page: Pick<Document, 'visibilityState' | 'addEventListener' | 'removeEventListener'>, interval = REFRESH_INTERVAL) {
  const run = () => { if (page.visibilityState === 'visible') refresh() }
  const timer = setInterval(run, interval)
  page.addEventListener('visibilitychange', run)
  return () => {
    clearInterval(timer)
    page.removeEventListener('visibilitychange', run)
  }
}
