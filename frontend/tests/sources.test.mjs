import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { emptyMessage, hiddenNote, lastCollection, sourceNotices } from '../src/sources.ts'

const source = (name, status, last_success = null) => ({ id: name, name, status, last_success, last_attempt: null })
const ok = source('Gupy', 'ok', '2026-12-19T10:00:00-03:00')

test('última coleta usa o sucesso mais recente, independentemente do fuso', () => {
  assert.match(lastCollection([source('A', 'ok', '2026-12-19T12:30:00Z'), ok]), /^Última coleta: 19\/12\/2026.*10:00$/)
  assert.equal(lastCollection([source('A', 'never')]), 'Última coleta: nenhuma registrada')
})

test('avisos nomeiam as fontes com problema e a data do último sucesso', () => {
  assert.deepEqual(sourceNotices([ok]), [])
  assert.deepEqual(sourceNotices(undefined), [])
  assert.match(sourceNotices([])[0], /^Nenhuma fonte ativada/)
  const notices = sourceNotices([
    ok,
    source('Sesc', 'failing', '2026-12-18T10:00:00-03:00'),
    source('Senac', 'failing'),
    source('Prefeitura', 'stale', '2026-12-17T10:00:00-03:00'),
    source('Sesi', 'never'),
    source('Fiergs', 'partial', '2026-12-19T10:00:00-03:00'),
  ])
  assert.equal(notices.length, 4)
  assert.match(notices[0], /^Falha na coleta: Sesc \(última em 18\/12\/2026.*10:00\); Senac\.$/)
  assert.match(notices[1], /^Coleta atrasada: Prefeitura \(última em 17\/12\/2026.*\)\.$/)
  assert.equal(notices[2], 'Ainda sem coleta: Sesi.')
  assert.equal(notices[3], 'Coleta com erros, algumas vagas podem faltar: Fiergs.')
})

test('acervo vazio distingue configuração, falha e ausência de vagas', () => {
  const title = (sources, hidden = 0) => emptyMessage(sources, hidden).title
  assert.equal(title([]), 'Nenhuma fonte ativada')
  assert.equal(title([source('A', 'never')]), 'Nenhuma coleta realizada')
  for (const status of ['failing', 'stale', 'partial', 'never']) {
    assert.equal(title([ok, source('A', status)]), 'Coleta incompleta')
  }
  assert.equal(title([ok]), 'Nenhuma vaga compatível')
  assert.equal(title([ok], 1), 'Nenhuma vaga para exibir')
  assert.equal(title(undefined), 'Acervo vazio')
})

test('registros ocultos só são mencionados quando existem', () => {
  assert.equal(hiddenNote(0), '')
  assert.match(hiddenNote(1), /^1 registro não exibido/)
  assert.match(hiddenNote(2), /^2 registros não exibidos/)
})
