import type { Job } from './jobs.ts'

export type JobResponse = { as_of: string; jobs: Job[] }

function date(value: unknown, civil: boolean): boolean {
  if (typeof value !== 'string') return false
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))?$/.exec(value)
  if (!match || (!civil && value.length === 10)) return false
  const day = new Date(`${match[1]}-${match[2]}-${match[3]}T00:00:00Z`)
  return !Number.isNaN(day.getTime()) && day.toISOString().slice(0, 10) === value.slice(0, 10) && !Number.isNaN(Date.parse(value))
}

export function validateResponse(value: unknown): JobResponse {
  if (!value || typeof value !== 'object') throw new Error('Resposta inválida')
  const data = value as Record<string, unknown>
  if (!date(data.as_of, false) || !Array.isArray(data.jobs)) throw new Error('Resposta inválida')
  const ids = new Set<string>()
  for (const item of data.jobs) {
    if (!item || typeof item !== 'object') throw new Error('Vaga inválida')
    const job = item as Record<string, unknown>
    if (!['id', 'role', 'employer', 'city', 'state', 'source', 'source_url'].every((key) => typeof job[key] === 'string' && (job[key] as string).trim()) ||
      typeof job.note !== 'string' || !['open', 'review', 'closed'].includes(job.status as string) ||
      !(job.deadline === null || date(job.deadline, true)) ||
      !(job.salary_brl === null || (typeof job.salary_brl === 'number' && Number.isFinite(job.salary_brl) && job.salary_brl >= 0)) ||
      !['modality', 'contract'].every((key) => job[key] === null || typeof job[key] === 'string') || ids.has(job.id as string)) throw new Error('Vaga inválida')
    ids.add(job.id as string)
  }
  return data as JobResponse
}

export class DatabaseUnavailableError extends Error {}

export function errorMessage(error: unknown): string {
  return error instanceof DatabaseUnavailableError
    ? 'Banco de dados indisponível.'
    : 'Não foi possível consultar as vagas.'
}

export async function fetchJobs(): Promise<JobResponse> {
  const response = await fetch('/api/v1/jobs', { cache: 'no-store' })
  if (response.status === 503) throw new DatabaseUnavailableError()
  if (!response.ok) throw new Error('Falha na consulta')
  return validateResponse(await response.json())
}
