import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { matches, publicLink, deadlineLabel } from '../src/jobs.ts'
import { sample } from '../src/sample.ts'

test('busca sem acentos, combinada com a fonte', () => {
  const found = sample.filter((job) =>
    matches(job, 'cirurgiao PORTO', 'Prefeitura de Porto Alegre'),
  )
  assert.equal(found.length, 1)
  assert.equal(found[0].status, 'closed')
  assert.equal(sample.filter((job) => matches(job, 'dentista', 'Gupy')).length, 2)
  assert.equal(
    sample.some((job) => matches(job, 'dentista', 'Sistema Fecomércio')),
    false,
  )
})

test('links de publicações não aceitam scripts, credenciais ou caminhos relativos', () => {
  for (const url of ['javascript:void(0)', 'https://u:p@example.org/', '/local']) {
    assert.equal(publicLink(url), undefined)
  }
  assert.ok(sample.every((job) => publicLink(job.source_url) === job.source_url))
})

test('data inclusiva mantém o dia e hora explícita segue o fuso de Porto Alegre', () => {
  assert.equal(deadlineLabel('2026-12-19'), '19/12/2026')
  assert.match(deadlineLabel('2026-12-19T01:00:00Z'), /18\/12\/2026.*22:00/)
  assert.equal(deadlineLabel(null), 'Sem confirmação')
})
