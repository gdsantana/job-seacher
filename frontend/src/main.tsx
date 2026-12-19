import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Theme } from '@radix-ui/themes'
import '@fontsource-variable/inter/index.css'
import '@radix-ui/themes/styles.css'
import './style.css'
import { Dashboard } from './Dashboard'
import { sample } from './sample'
import { errorMessage, fetchJobs, type JobResponse } from './api'

function App() {
  const demo = new URLSearchParams(location.search).get('demo') === '1'
  const [data, setData] = useState<JobResponse | null>(
    demo ? { as_of: '2026-12-18T00:00:00-03:00', jobs: sample } : null,
  )
  const [loading, setLoading] = useState(!demo)
  const [error, setError] = useState('')
  async function refresh() {
    setLoading(true)
    setError('')
    try {
      setData(await fetchJobs())
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    if (!demo) void refresh()
  }, [])
  return (
    <Dashboard jobs={data?.jobs ?? []} asOf={data?.as_of} demo={demo}
      loading={loading} error={error} refresh={refresh} />
  )
}

createRoot(document.getElementById('root')!).render(
  <Theme accentColor="iris" grayColor="slate" radius="medium">
    <App />
  </Theme>,
)
