import assert from 'node:assert/strict'
import { test } from 'node:test'
import { setImmediate } from 'node:timers/promises'
import { Conversation, maxLength } from '../src/conversation.ts'

const accepted = id => ({ session_id: 'session', message_id: 'm' + id, run_id: id, status: 'queued' })
const answer = id => ({
  type: 'assistant.message', reply_to_message_id: 'm' + id, run_id: id,
  text: 'Ответ ' + id, outcome: 'answer', citations: [{ evidence_id: 'E1', title: 'Пример' }],
})
const page = (cursor, events, fields = {}) => ({
  next_event_id: cursor, events, session_state: 'active', has_more: false, handoff: null, ...fields,
})

function setup(t, replies) {
  const requests = []
  const updates = []
  const conversation = new Conversation(chat => updates.push(chat))
  t.after(() => conversation.dispose())
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push({ path, options, body: options.body && JSON.parse(options.body) })
    const result = await replies.shift()
    if (result instanceof Error) throw result
    return result instanceof Response ? result : Response.json(result)
  })
  return { conversation, requests, updates, last: () => updates.at(-1) }
}

test('FIFO, несколько страниц, статусы и привязка ответа к run_id', async t => {
  const { conversation, requests, updates, last } = setup(t, [
    accepted('a'), accepted('b'),
    page(4, [{ type: 'run.started', run_id: 'a' }, { type: 'run.retrying', run_id: 'a' }], { has_more: true }),
    page(6, [answer('a'), { type: 'run.failed', run_id: 'b', error_code: 'rag_unavailable' }]),
    accepted('c'), page(8, [answer('c')]),
  ])
  conversation.send('  Один  ')
  conversation.send('Два')
  await setImmediate()
  const [a, b, first, second] = requests
  assert.equal(a.body.session_id, null)
  assert.equal(a.body.text, 'Один')
  assert.equal(b.body.session_id, 'session')
  assert.equal(b.body.client_chat_id, a.body.client_chat_id)
  assert.notEqual(b.body.client_message_id, a.body.client_message_id)
  assert.equal(first.path, '/api/v1/get?session_id=session&after_event_id=0')
  assert.match(second.path, /after_event_id=4$/)
  assert.ok(updates.some(({ turns }) => turns[0].stage === 'retrying'))
  assert.equal(last().turns[0].answer.citations[0].title, 'Пример')
  assert.equal(last().turns[1].stage, 'failed')
  conversation.retry(last().turns[1])
  await setImmediate()
  assert.notEqual(requests[4].body.client_message_id, b.body.client_message_id)
  assert.equal(last().turns[2].answer.text, 'Ответ c')
})

test('Потеря POST сохраняет ключ, повтор GET продолжает чтение без отправки', async t => {
  const { conversation, requests, last } = setup(t, [
    new Error('timeout'), accepted('a'), page(2, [], { has_more: true }),
    new Response(null, { status: 503 }), page(3, [answer('a')]),
  ])
  conversation.send('Вопрос')
  await setImmediate()
  assert.equal(last().turns[0].stage, 'offline')
  conversation.retry(last().turns[0])
  await setImmediate()
  assert.deepEqual(requests[1].body, requests[0].body)
  assert.ok(last().readError)
  await conversation.sync()
  assert.equal(requests[4].path, requests[3].path)
  assert.equal(last().turns[0].stage, 'answered')
  assert.equal(last().readError, undefined)
})

test('При передаче оператору останавливаются ожидающие запуски, run_id может быть null', async t => {
  const pending = { session_state: 'human_pending', handoff: { status: 'unavailable', ticket_id: null } }
  const { conversation, last } = setup(t, [
    accepted('a'), accepted('b'), page(5, [{ ...answer('a'), outcome: 'handoff_requested' }], pending),
    { ...accepted(null), status: 'awaiting_operator' }, page(6, [], pending),
  ])
  conversation.send('Оператор')
  conversation.send('Следом')
  await setImmediate()
  assert.equal(last().handoff.status, 'unavailable')
  assert.equal(last().turns[1].stage, 'held')
  conversation.send('Дополнение')
  await setImmediate()
  assert.equal(last().turns[2].stage, 'held')
})

test('Сброс чата изолирует запоздалый ответ, новая сессия получает другой ключ', async t => {
  const delayed = Promise.withResolvers()
  const { conversation, requests, updates } = setup(t, [accepted('a'), delayed.promise, accepted('b'), page(3, [answer('b')])])
  conversation.send(' ')
  conversation.send('x'.repeat(maxLength + 1))
  assert.equal(requests.length, 0)
  conversation.send('Первый')
  await setImmediate()
  conversation.dispose()
  assert.ok(requests[1].options.signal.aborted)
  const count = updates.length
  delayed.resolve(page(3, [answer('a')]))
  const fresh = new Conversation(() => {})
  t.after(() => fresh.dispose())
  fresh.send('Второй')
  await setImmediate()
  assert.equal(updates.length, count)
  assert.notEqual(requests[2].body.client_chat_id, requests[0].body.client_chat_id)
  assert.equal(requests[2].body.session_id, null)
})

test('Сообщение во время чтения и повтор с потерянным подтверждением завершённого запуска', async t => {
  const delayed = Promise.withResolvers()
  const { conversation, requests, last } = setup(t, [
    accepted('a'), delayed.promise, new Error('timeout'), page(6, [answer('b')]),
    { ...accepted('b'), status: 'completed' }, page(6, [answer('a'), answer('b')]),
  ])
  conversation.send('Первый')
  await setImmediate()
  conversation.send('Второй')
  delayed.resolve(page(3, [answer('a')]))
  await setImmediate()
  assert.equal(last().turns[1].stage, 'offline')
  conversation.retry(last().turns[1])
  await setImmediate()
  assert.deepEqual(requests[2].body, requests[4].body)
  assert.match(requests[5].path, /after_event_id=0$/)
  assert.deepEqual(last().turns.map(t => t.answer.text), ['Ответ a', 'Ответ b'])
})
