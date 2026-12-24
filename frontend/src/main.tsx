import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Theme } from '@radix-ui/themes'
import '@fontsource-variable/inter/index.css'
import '@radix-ui/themes/styles.css'
import './style.css'
import { Dashboard } from './Dashboard'
import { sample } from './sample'
import { errorMessage, fetchJobs, type JobResponse } from './api'
import { autoRefresh, singleFlight } from './refresh'

const load = singleFlight(fetchJobs)

function App() {
  const demo = new URLSearchParams(location.search).get('demo') === '1'
  const [data, setData] = useState<JobResponse | null>(
    demo ? { as_of: '2026-12-18T00:00:00-03:00', jobs: sample, hidden: 0 } : null,
  )
  const [loading, setLoading] = useState(!demo)
  const [error, setError] = useState('')
  async function refresh(background = false) {
    if (!background) {
      setLoading(true)
      setError('')
    }
    try {
      setData(await load())
      setError('')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      if (!background) setLoading(false)
    }
  }
  useEffect(() => {
    if (demo) return
    void refresh()
    return autoRefresh(() => void refresh(true), document)
  }, [])
  return (
    <Dashboard jobs={data?.jobs ?? []} asOf={data?.as_of} hidden={data?.hidden ?? 0} sources={data?.sources} demo={demo}
      loading={loading} error={error} refresh={() => void refresh()} />
  )
}

createRoot(document.getElementById('root')!).render(
  <Theme accentColor="iris" grayColor="slate" radius="medium">
    <App />
  </Theme>,
)
