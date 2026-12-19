export const statuses = {
  all: 'Todas',
  open: 'Abertas',
  review: 'A conferir',
  closed: 'Encerradas',
}

export type Filter = keyof typeof statuses
export type Job = {
  id: string
  role: string
  employer: string
  city: string
  state: string
  source: string
  source_url: string
  status: Exclude<Filter, 'all'>
  deadline: string | null
  salary_brl: number | null
  modality: string | null
  contract: string | null
  note: string
}

function fold(text: string) {
  return text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')
}

export function matches(job: Job, query: string, source: string) {
  const text = fold([job.role, job.employer, job.city, job.state].join(' '))
  return (
    (!source || source === job.source) &&
    fold(query)
      .trim()
      .split(/\s+/)
      .every((word) => text.includes(word))
  )
}

export function publicLink(value: string) {
  try {
    const url = new URL(value)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password)
      return url.href
  } catch {
    return undefined
  }
}

export function deadlineLabel(value: string | null) {
  if (!value) return 'Sem confirmação'
  const dayOnly = /^\d{4}-\d{2}-\d{2}$/.test(value)
  const instant = new Date(value)
  if (Number.isNaN(instant.getTime())) return 'Sem confirmação'
  return instant.toLocaleString('pt-BR', {
    timeZone: dayOnly ? 'UTC' : 'America/Sao_Paulo',
    dateStyle: 'short',
    timeStyle: dayOnly ? undefined : 'short',
  })
}
