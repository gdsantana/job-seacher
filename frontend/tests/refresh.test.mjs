import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { autoRefresh, singleFlight } from '../src/refresh.ts'

test('consultas simultâneas compartilham a mesma requisição', async () => {
  let calls = 0
  let finish
  const load = singleFlight(() => { calls++; return new Promise((resolve, reject) => { finish = { resolve, reject } }) })
  const first = load()
  assert.equal(load(), first)
  finish.resolve('ok')
  assert.equal(await first, 'ok')
  const failed = load()
  finish.reject(new Error('falha'))
  await assert.rejects(failed)
  void load()
  assert.equal(calls, 3)
})

test('atualiza ao voltar à aba e em intervalos, somente enquanto visível', (t) => {
  t.mock.timers.enable({ apis: ['setInterval'] })
  const page = Object.assign(new EventTarget(), { visibilityState: 'visible' })
  let calls = 0
  const stop = autoRefresh(() => { calls++ }, page, 1000)
  assert.equal(calls, 0)
  t.mock.timers.tick(1000)
  assert.equal(calls, 1)
  page.visibilityState = 'hidden'
  page.dispatchEvent(new Event('visibilitychange'))
  t.mock.timers.tick(3000)
  assert.equal(calls, 1)
  page.visibilityState = 'visible'
  page.dispatchEvent(new Event('visibilitychange'))
  assert.equal(calls, 2)
  stop()
  t.mock.timers.tick(1000)
  page.dispatchEvent(new Event('visibilitychange'))
  assert.equal(calls, 2)
})
