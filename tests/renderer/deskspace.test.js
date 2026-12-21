'use strict'
// Deskspace: what was said → which widget (interfaces/desktop/src/renderer/apps/deskspace/app.js). Run: node --test <file>
const test = require('node:test')
const assert = require('node:assert/strict')
const { parse, addressed, stripWake } = require('../../interfaces/desktop/src/renderer/apps/deskspace/app.js')

const kind = text => parse(text).kind

test('news list', () => {
  for (const t of ['Pull up the latest news', 'Luna, show me the headlines', "what's the latest news", 'news', 'latest news please'])
    assert.equal(kind(t), 'news', t)
  assert.deepEqual(parse('pull up the latest tech news'), { kind: 'news', topic: 'tech' })
  assert.equal(parse('show me sports headlines').topic, 'sports')
  assert.equal(parse('get the latest news').topic, 'top')
})

test('live news', () => {
  assert.deepEqual(parse('look at the live news'), { kind: 'live', channel: 'abc' })
  assert.deepEqual(parse('put Sky News on live'), { kind: 'live', channel: 'sky' })
  assert.deepEqual(parse('watch Al Jazeera live'), { kind: 'live', channel: 'aljazeera' })
  assert.equal(parse('open the live Tamil news').channel, 'thanthi')
  assert.equal(kind('put the news on'), 'live')
  assert.equal(kind('Luna, watch the news'), 'live')
})

test('music', () => {
  for (const t of ['what music is playing', "what's this song", 'what song is this', 'show the music', 'now playing', "Luna what's playing"])
    assert.equal(kind(t), 'music', t)
})

test('controls', () => {
  assert.deepEqual(parse('pause'), { kind: 'control', action: 'pause' })
  assert.deepEqual(parse('Luna, pause the music.'), { kind: 'control', action: 'pause' })
  assert.equal(parse('next song').action, 'next')
  assert.equal(parse('skip').action, 'next')
  assert.equal(parse('play the previous song').action, 'prev')
  assert.equal(parse('resume').action, 'resume')
  // "play X" searches Spotify through Luna, not a control
  assert.equal(kind('play hot hits tamil'), 'chat')
})

test('close', () => {
  assert.deepEqual(parse('close the news'), { kind: 'close', what: 'news' })
  assert.deepEqual(parse('close the video'), { kind: 'close', what: 'live' })
  assert.deepEqual(parse('hide the music player'), { kind: 'close', what: 'music' })
  assert.deepEqual(parse('close everything'), { kind: 'close', what: 'all' })
})

test('everything else is a question for Luna', () => {
  assert.deepEqual(parse('Luna, what time is it?'), { kind: 'chat', text: 'what time is it' })
  assert.equal(kind('tell me about the news industry history'), 'chat')
  assert.equal(kind('what did the news say about the election'), 'chat')
})

test('screen commands go to the server; my day stays here', () => {
  assert.equal(kind('put the news on the left monitor'), 'chat')
  assert.equal(kind('turn off the screens'), 'chat')
  assert.equal(kind('make chrome full screen'), 'chat')
  assert.equal(kind('show my day'), 'day')
  assert.equal(kind('what did I do today'), 'day')
  assert.deepEqual(parse('close my day'), { kind: 'close', what: 'day' })
})

test('travel goes to the map', () => {
  for (const t of ['where am I', 'coffee near me', 'directions to the airport', 'how long to get to Denver by bike',
                   'how much is an uber to the airport', 'when should I leave', 'nearest gas station',
                   'how to reach denver tc', 'how do I get to MIT', 'best way to get to the airport'])
    assert.equal(kind(t), 'geo', t)
  assert.equal(kind('show the map'), 'map')
  assert.equal(kind('map'), 'map')
  assert.deepEqual(parse('close the map'), { kind: 'close', what: 'map' })
  assert.equal(kind('what music is playing'), 'music')       // still music, not the map
})

test('wake word', () => {
  assert.ok(addressed('Luna, close the video'))
  assert.ok(addressed('close the video, Luna'))
  assert.ok(!addressed('and in other news tonight'))
  assert.equal(stripWake('Hey Luna, pause'), 'pause')
})
