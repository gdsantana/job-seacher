import { useEffect, useRef, useState } from 'react'
import { Badge, Button, Callout, Select, TextField } from '@radix-ui/themes'
import {
  ArrowLeftIcon,
  ArrowTopRightIcon,
  CalendarIcon,
  ChevronRightIcon,
  ClockIcon,
  ExclamationTriangleIcon,
  InfoCircledIcon,
  MagnifyingGlassIcon,
  MixerHorizontalIcon,
  SewingPinIcon,
} from '@radix-ui/react-icons'
import { deadlineLabel, matches, publicLink, statuses, type Filter, type Job } from './jobs'
import { dateTime, emptyMessage, hiddenNote, lastCollection, sourceNotices, type Source } from './sources'

const labels = { open: 'Aberta', review: 'A conferir', closed: 'Encerrada' }
const colors = { open: 'green', review: 'amber', closed: 'gray' } as const
const money = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })

function Details({ job }: { job: Job }) {
  const link = publicLink(job.source_url)
  return (
    <>
      <div className="detail-top">
        <Badge color={colors[job.status]} size="2" radius="full">
          {labels[job.status]}
        </Badge>
        <span>{job.source}</span>
      </div>
      <h2>{job.role}</h2>
      <p className="employer">{job.employer}</p>
      <p className="location">
        <SewingPinIcon /> {job.city}, {job.state}
      </p>
      <dl>
        <div>
          <dt>Modalidade</dt>
          <dd>{job.modality ?? 'Não informada'}</dd>
        </div>
        <div>
          <dt>Contrato</dt>
          <dd>{job.contract ?? 'Não informado'}</dd>
        </div>
        <div>
          <dt>Remuneração</dt>
          <dd>{job.salary_brl === null ? 'Não informada' : money.format(job.salary_brl)}</dd>
        </div>
        <div>
          <dt>Inscrições até</dt>
          <dd>{deadlineLabel(job.deadline)}</dd>
        </div>
      </dl>
      {job.note && (
        <Callout.Root size="1" color={job.status === 'review' ? 'amber' : 'gray'}>
          <Callout.Icon>
            <InfoCircledIcon />
          </Callout.Icon>
          <Callout.Text>{job.note}</Callout.Text>
        </Callout.Root>
      )}
      {link ? (
        <Button asChild size="3">
          <a href={link} target="_blank" rel="noopener noreferrer">
            Ver publicação original <ArrowTopRightIcon />
          </a>
        </Button>
      ) : (
        <p>Link indisponível</p>
      )}
    </>
  )
}

export function Dashboard({ jobs, asOf, hidden, sources, demo, loading, error, refresh }: { jobs: Job[]; asOf?: string; hidden: number; sources?: Source[]; demo: boolean; loading: boolean; error: string; refresh: () => void }) {
  const [query, setQuery] = useState('')
  const [source, setSource] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [selected, setSelected] = useState('')
  const [reading, setReading] = useState(false)
  const results = jobs.filter((job) => matches(job, query, source))
  const forStatus = (status: Filter) =>
    results.filter((job) => status === 'all' || job.status === status)
  const visible = forStatus(filter)
  const selectedVisible = visible.find((job) => job.id === selected)
  // Keep the job on screen when a refresh puts another one ahead of it.
  const shown = useRef('')
  const current = selectedVisible ?? visible.find((job) => job.id === shown.current) ?? visible[0]
  const empty = emptyMessage(sources, hidden)
  // With no source and no job, the empty list already says so.
  const notices = jobs.length || sources?.length ? sourceNotices(sources) : []
  const readingVisible = reading && !!selectedVisible

  useEffect(() => {
    shown.current = current?.id ?? ''
  }, [current?.id])

  useEffect(() => {
    if (reading && !selectedVisible) {
      setReading(false)
      requestAnimationFrame(() => document.getElementById('opportunities')?.focus())
    }
  }, [reading, selectedVisible])

  function showDetails(id: string) {
    setSelected(id)
    if (matchMedia('(max-width: 760px)').matches) {
      setReading(true)
      requestAnimationFrame(() => document.getElementById('back')?.focus())
    }
  }

  return (
    <>
      <header>
        <div className="wrap bar">
          <div className="brand">
            <span>
              <MagnifyingGlassIcon width="22" height="22" />
            </span>
            Job Searcher
          </div>
          <span className="sample">
            <CalendarIcon /> {demo ? 'Amostra de 18/12/2026' : asOf ? `Consulta: ${dateTime(asOf)}` : 'Consulta de vagas'}
          </span>
        </div>
      </header>
      <main className={readingVisible ? 'wrap reading' : 'wrap'}>
        <div className="refresh" aria-live="polite">
          {!demo && !error && <Button variant="soft" onClick={refresh} disabled={loading}>Atualizar</Button>}
          {loading && <span role="status">Carregando vagas…</span>}
          {error && <span role="alert">{error}{asOf && ' A lista é da última consulta bem-sucedida.'} <Button variant="soft" onClick={refresh}>Tentar novamente</Button></span>}
        </div>
        {asOf && (
          <>
            <div className="intro">
              <div>
                <h1 id="opportunities" tabIndex={-1}>Oportunidades</h1>
                {sources && <p className="collected">{lastCollection(sources)}</p>}
              </div>
              <div className="filters">
                <TextField.Root
                  size="3"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  type="search"
                  aria-label="Buscar vagas"
                  placeholder="Cargo, empresa ou cidade"
                >
                  <TextField.Slot>
                    <MagnifyingGlassIcon width="18" height="18" />
                  </TextField.Slot>
                </TextField.Root>
                <Select.Root
                  size="3"
                  value={source || 'all'}
                  onValueChange={(value) => setSource(value === 'all' ? '' : value)}
                >
                  <Select.Trigger aria-label="Filtrar por fonte" variant="surface">
                    <MixerHorizontalIcon /> {source || 'Todas as fontes'}
                  </Select.Trigger>
                  <Select.Content position="popper">
                    <Select.Item value="all">Todas as fontes</Select.Item>
                    {[...new Set(jobs.map((job) => job.source))].map((name) => (
                      <Select.Item key={name} value={name}>
                        {name}
                      </Select.Item>
                    ))}
                  </Select.Content>
                </Select.Root>
              </div>
            </div>
            <div className="notices" aria-live="polite">
              {notices.length > 0 && (
                <Callout.Root size="1" color="amber" highContrast>
                  <Callout.Icon>
                    <ExclamationTriangleIcon />
                  </Callout.Icon>
                  {notices.map((notice) => <Callout.Text key={notice}>{notice}</Callout.Text>)}
                </Callout.Root>
              )}
            </div>
            <div className="statuses" role="group" aria-label="Situação da vaga">
              {(Object.keys(statuses) as Filter[]).map((key) => (
                <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>
                  {statuses[key]} <span>{forStatus(key).length}</span>
                </button>
              ))}
            </div>
            {current ? (
              <div className="workspace">
                <section className="list" aria-label="Vagas encontradas">
                  {visible.map((job) => (
                    <button
                      key={job.id}
                      aria-pressed={job === current}
                      onClick={() => showDetails(job.id)}
                    >
                      <span className="item">
                        <strong>{job.role}</strong>
                        <span>{job.employer}</span>
                        <span className="meta">
                          <SewingPinIcon />
                          {job.city}
                          <span className="dot" />
                          {job.source}
                        </span>
                      </span>
                      <Badge color={colors[job.status]} radius="full">
                        {labels[job.status]}
                      </Badge>
                      <ChevronRightIcon className="chevron" />
                    </button>
                  ))}
                </section>
                <article aria-live="polite">
                  <button
                    id="back"
                    onClick={() => {
                      setReading(false)
                      requestAnimationFrame(() =>
                        document.querySelector<HTMLButtonElement>('.list [aria-pressed=true]')?.focus(),
                      )
                    }}
                  >
                    <ArrowLeftIcon />
                    Voltar à lista
                  </button>
                  <Details job={current} />
                </article>
              </div>
            ) : (
              <section className="empty" role="status">
                <ClockIcon width="26" height="26" />
                <h2>{jobs.length ? 'Nenhuma vaga encontrada' : empty.title}</h2>
                <p>{jobs.length ? 'Experimente outra situação, fonte ou busca.' : empty.text}</p>
                {jobs.length > 0 && (
                <Button
                  variant="soft"
                  onClick={() => {
                    setFilter('all')
                    setSource('')
                    setQuery('')
                  }}
                >
                  Limpar filtros
                </Button>
                )}
              </section>
            )}
            {hidden > 0 && <p className="hidden-note">{hiddenNote(hidden)}</p>}
          </>
        )}
      </main>
    </>
  )
}
