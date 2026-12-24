export type Source = {
  id: string
  name: string
  last_success: string | null
  last_attempt: string | null
  status: 'ok' | 'partial' | 'failing' | 'stale' | 'never'
}

const problems = {
  failing: 'Falha na coleta',
  stale: 'Coleta atrasada',
  never: 'Ainda sem coleta',
  partial: 'Coleta com erros, algumas vagas podem faltar',
}

export function dateTime(value: string) {
  return new Date(value).toLocaleString('pt-BR', {
    timeZone: 'America/Sao_Paulo',
    dateStyle: 'short',
    timeStyle: 'short',
  })
}

export function lastCollection(sources: Source[]) {
  const latest = sources
    .flatMap((source) => source.last_success ?? [])
    .sort((a, b) => Date.parse(b) - Date.parse(a))[0]
  return `Última coleta: ${latest ? dateTime(latest) : 'nenhuma registrada'}`
}

/** One line per kind of problem, naming the sources. Without `sources` (older API) nothing is claimed. */
export function sourceNotices(sources?: Source[]): string[] {
  if (!sources) return []
  if (!sources.length) return ['Nenhuma fonte ativada. A coleta automática não busca novas vagas.']
  return (Object.keys(problems) as (keyof typeof problems)[]).flatMap((status) => {
    const names = sources
      .filter((source) => source.status === status)
      .map((source) => source.name + (source.last_success && status !== 'partial' ? ` (última em ${dateTime(source.last_success)})` : ''))
    return names.length ? [`${problems[status]}: ${names.join('; ')}.`] : []
  })
}

export function emptyMessage(sources: Source[] | undefined, hidden: number) {
  if (sources && !sources.length)
    return { title: 'Nenhuma fonte ativada', text: 'Ative uma fonte na configuração para coletar vagas.' }
  if (sources?.every((source) => source.status === 'never'))
    return { title: 'Nenhuma coleta realizada', text: 'As vagas aparecerão aqui após a primeira coleta.' }
  if (sources?.some((source) => source.status !== 'ok'))
    return { title: 'Coleta incompleta', text: 'Não há vagas no acervo, mas há fontes sem coleta recente ou com erros.' }
  if (hidden) return { title: 'Nenhuma vaga para exibir', text: 'Os registros encontrados não puderam ser exibidos.' }
  if (sources) return { title: 'Nenhuma vaga compatível', text: 'As fontes foram consultadas e não há vagas compatíveis no acervo.' }
  return { title: 'Acervo vazio', text: 'Não há vagas no acervo.' }
}

export function hiddenNote(hidden: number) {
  if (!hidden) return ''
  return hidden === 1
    ? '1 registro não exibido por dados inválidos ou proteção de privacidade.'
    : `${hidden} registros não exibidos por dados inválidos ou proteção de privacidade.`
}
