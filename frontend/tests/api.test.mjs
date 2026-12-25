import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { DatabaseUnavailableError, errorMessage, fetchJobs, validateResponse } from '../src/api.ts'
import { sample } from '../src/sample.ts'

const payload = () => ({ as_of: '2026-12-19T10:00:00-03:00', jobs: structuredClone(sample) })

test('valida contrato, datas, campos e IDs únicos', () => {
  assert.equal(validateResponse(payload()).jobs.length, 4)
  assert.deepEqual(validateResponse({ as_of: '2026-12-19T10:00:00Z', jobs: [] }).jobs, [])
  for (const mutate of [
    d => { d.as_of = '2026-12-19' },
    d => { d.jobs = {} },
  ]) {
    const data = payload(); mutate(data)
    assert.throws(() => validateResponse(data))
  }
})

test('ignora e conta somente as vagas inválidas ou repetidas', () => {
  assert.equal(validateResponse(payload()).hidden, 0)
  for (const mutate of [
    d => { d.jobs[0].deadline = '2026-02-30' },
    d => { d.jobs[0].status = 'unknown' },
    d => { d.jobs[0].salary_brl = '100' },
    d => { delete d.jobs[0].note },
    d => { d.jobs[0] = null },
    d => { d.jobs[0].id = d.jobs[1].id },
  ]) {
    const data = { ...payload(), hidden: 2 }; mutate(data)
    const result = validateResponse(data)
    assert.equal(result.jobs.length, 3)
    assert.equal(result.hidden, 3)
  }
})

test('aceita API antiga sem fontes e não confia em lista de fontes inválida', () => {
  const source = { id: 's', name: 'Fonte', last_success: '2026-12-19T09:00:00-03:00', last_attempt: null, status: 'ok' }
  assert.equal(validateResponse(payload()).sources, undefined)
  assert.deepEqual(validateResponse({ ...payload(), sources: [] }).sources, [])
  assert.deepEqual(validateResponse({ ...payload(), sources: [source] }).sources, [source])
  for (const patch of [{ status: 'novo' }, { name: '' }, { last_success: 1 }]) {
    const result = validateResponse({ ...payload(), sources: [source, { ...source, ...patch }] })
    assert.equal(result.sources, undefined)
    assert.equal(result.jobs.length, 4)
  }
})

test('consulta mesma origem e informa falha 503', async () => {
  const original = globalThis.fetch
  try {
    globalThis.fetch = async (url) => { assert.equal(url, '/api/v1/jobs'); return new Response(JSON.stringify(payload())) }
    assert.equal((await fetchJobs()).jobs.length, 4)
    globalThis.fetch = async () => new Response('', { status: 503 })
    await assert.rejects(fetchJobs(), DatabaseUnavailableError)
    globalThis.fetch = async () => { throw new TypeError('<private network details>') }
    await assert.rejects(fetchJobs(), TypeError)
    globalThis.fetch = async () => new Response('<invalid json>')
    await assert.rejects(fetchJobs(), SyntaxError)
    globalThis.fetch = async () => new Response('{}')
    await assert.rejects(fetchJobs(), /Resposta inválida/)
  } finally { globalThis.fetch = original }
})

test('mensagens de falha são seguras e em português', () => {
  assert.equal(errorMessage(new DatabaseUnavailableError()), 'Banco de dados indisponível.')
  for (const error of [new TypeError('<detalhes privados>'), new SyntaxError('<html>')]) {
    assert.equal(errorMessage(error), 'Não foi possível consultar as vagas.')
  }
})
