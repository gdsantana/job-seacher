import type { Job } from './jobs.ts'
import type { Source } from './sources.ts'

export type JobResponse = { as_of: string; jobs: Job[]; hidden: number; sources?: Source[] }

const TIMEOUT = 15_000

function date(value: unknown, civil: boolean): boolean {
  if (typeof value !== 'string') return false
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))?$/.exec(value)
  if (!match || (!civil && value.length === 10)) return false
  const day = new Date(`${match[1]}-${match[2]}-${match[3]}T00:00:00Z`)
  return !Number.isNaN(day.getTime()) && day.toISOString().slice(0, 10) === value.slice(0, 10) && !Number.isNaN(Date.parse(value))
}

function validSource(item: unknown): item is Source {
  if (!item || typeof item !== 'object') return false
  const source = item as Record<string, unknown>
  return ['id', 'name'].every((key) => typeof source[key] === 'string' && (source[key] as string).trim()) &&
    ['last_success', 'last_attempt'].every((key) => source[key] === null || date(source[key], false)) &&
    ['ok', 'partial', 'failing', 'stale', 'never'].includes(source.status as string)
}

function validJob(item: unknown): item is Job {
  if (!item || typeof item !== 'object') return false
  const job = item as Record<string, unknown>
  return ['id', 'role', 'employer', 'city', 'state', 'source', 'source_url'].every((key) => typeof job[key] === 'string' && (job[key] as string).trim()) &&
    typeof job.note === 'string' && ['open', 'review', 'closed'].includes(job.status as string) &&
    (job.deadline === null || date(job.deadline, true)) &&
    (job.salary_brl === null || (typeof job.salary_brl === 'number' && Number.isFinite(job.salary_brl) && job.salary_brl >= 0)) &&
    ['modality', 'contract'].every((key) => job[key] === null || typeof job[key] === 'string')
}

/** Invalid or repeated jobs are skipped and counted, so one bad record does not hide the others. */
export function validateResponse(value: unknown): JobResponse {
  if (!value || typeof value !== 'object') throw new Error('Resposta inválida')
  const data = value as Record<string, unknown>
  if (!date(data.as_of, false) || !Array.isArray(data.jobs)) throw new Error('Resposta inválida')
  const ids = new Set<string>()
  const jobs = data.jobs.filter((job): job is Job => {
    if (!validJob(job) || ids.has(job.id)) return false
    ids.add(job.id)
    return true
  })
  const hidden = Number.isSafeInteger(data.hidden) && (data.hidden as number) > 0 ? (data.hidden as number) : 0
  return {
    as_of: data.as_of as string,
    jobs,
    hidden: hidden + data.jobs.length - jobs.length,
    // Older APIs omit it. A partly invalid list could hide a failing source, so ignore it whole.
    sources: Array.isArray(data.sources) && data.sources.every(validSource) ? data.sources : undefined,
  }
}

export class DatabaseUnavailableError extends Error {}

export function errorMessage(error: unknown): string {
  return error instanceof DatabaseUnavailableError
    ? 'Banco de dados indisponível.'
    : 'Não foi possível consultar as vagas.'
}

export async function fetchJobs(): Promise<JobResponse> {
  const response = await fetch('/api/v1/jobs', { cache: 'no-store', signal: AbortSignal.timeout(TIMEOUT) })
  if (response.status === 503) throw new DatabaseUnavailableError()
  if (!response.ok) throw new Error('Falha na consulta')
  return validateResponse(await response.json())
}
