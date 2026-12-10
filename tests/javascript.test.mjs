import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { DictionaryClient, normalize, shardBucket } from '../clients/javascript/client.mjs';

const base = 'https://acnl.test/api/v1/';

function row(source, target, fields = {}) {
  return {
    id: source,
    source,
    category: 'greetings',
    kind: 'phrase',
    priority: 100,
    rank: 100,
    modes: { standard: target },
    ...fields,
  };
}

function fixture(grammar) {
  const payloads = {
    'stats.json': { entries: 12 },
    'categories/index.json': {
      greetings: { count: 1, paths: { 'ja-en': ['categories/greetings/ja-en.0000.json'] } },
      conversation: { count: 1, paths: { 'ja-en': ['categories/conversation/ja-en.0000.json'] } },
    },
    'categories/greetings/ja-en.0000.json': { 'こんにちは': [row('こんにちは', 'Hello')] },
    'categories/conversation/ja-en.0000.json': { '質問': ['質問', 'Question'] },
    'templates.json': [
      { id: 'want', direction: 'ja-en', pattern: '{item}ほしい', slots: { item: 'item' }, category: 'trading', modes: { standard: 'I want {item}', gaming: 'LF {item}' } },
      { id: 'trade', direction: 'en-ja', pattern: 'Do you have {item}?', slots: { item: 'item' }, category: 'trading', modes: { standard: '{item}ある？' } },
      { id: 'obtained', direction: 'en-ja', pattern: 'Got {item}', slots: { item: 'item' }, category: 'trading', priority: 100, modes: { standard: '{item}手に入れた' } },
      { id: 'has-item', direction: 'en-ja', pattern: 'Got {item}?', slots: { item: 'item' }, category: 'trading', priority: 50, modes: { standard: '{item}ある？' } },
      { id: 'i-got', direction: 'en-ja', pattern: 'I got {item}', slots: { item: 'item' }, category: 'trading', modes: { standard: '{item}手に入れた' } },
      { id: 'wait', direction: 'ja-en', pattern: '{minutes}分まって', slots: { minutes: 'number' }, category: 'conversation', modes: { standard: 'Wait {minutes} min' } },
      { id: 'trees-count', direction: 'ja-en', pattern: '{count}本ください', slots: { count: 'quantity_plural' }, category: 'trading', modes: { standard: '{count}, please' } },
      { id: 'visit', direction: 'ja-en', pattern: '{who}の村いこ', slots: { who: 'name' }, category: 'multiplayer', modes: { standard: "Let's visit {who}'s town" } },
      { id: 'trees', direction: 'ja-en', pattern: '{item}をください', slots: { item: 'item' }, category: 'trading', modes: { standard: '{item|plural}, please' } },
      { id: 'watched', direction: 'ja-en', pattern: '{title}みた', slots: { title: 'anime' }, category: 'media.anime', modes: { standard: 'I watched {title}' } },
      { id: 'character-from', direction: 'ja-en', pattern: '{title}の{who}', slots: { title: 'anime', who: 'character' }, category: 'media.character', modes: { standard: '{who} from {title}' } },
    ],
  };
  if (grammar) payloads['packs/grammar/rules.json'] = grammar;
  const sides = { 'ja-en': { rawShards: {}, shards: {} }, 'en-ja': { rawShards: {}, shards: {} } };
  function add(direction, key, rows, raw = false) {
    const bucket = shardBucket(key);
    const path = 'shards/' + direction + '/' + (raw ? 'raw-' : '') + bucket + '.json';
    sides[direction][raw ? 'rawShards' : 'shards'][bucket] = path;
    payloads[path] ??= Object.create(null);
    payloads[path][key] = rows;
    return path;
  }
  const greetings = add('ja-en', 'こんにちは', [row('こんにちは', 'Hello', { modes: { standard: 'Hello', casual: 'Hey', compact: 'Hi', gaming: 'Hello' } })]);
  add('ja-en', 'こん', [row('こん', 'Hey')]);
  add('ja-en', 'こんちゃ', [row('こんちゃ', 'Hi')]);
  add('ja-en', 'おk', [row('おk', 'OK')]);
  add('ja-en', 'おけ', [row('おけ', 'OK')]);
  add('ja-en', 'ok', [row('OK', 'OK')]);
  add('ja-en', 'wwwww', [row('wwwww', 'LMAO')]);
  add('ja-en', 'ww', [row('ww', 'LOL')]);
  add('ja-en', 'wwww', [row('wwww', 'LMAO')], true);
  add('ja-en', '草', [
    row('草', 'LOL', { id: 'laugh', category: 'reactions', context: ['laughter'] }),
    row('草', 'grass', { id: 'plant', category: 'plants', context: ['botany'], priority: 50, rank: 50 }),
  ]);
  add('ja-en', 'りんご', [row('リンゴ', 'apple', { category: 'acnl.fruit', kind: 'name', forms: { plural: 'apples' } })]);
  add('ja-en', 'しま', [row('島', 'island'), row('縞', 'stripe')]);
  add('ja-en', 'むかつく', [row('むかつく', 'Pisses me off', { flags: ['offensive'] })]);
  add('ja-en', '鬼滅', [row('鬼滅', 'Demon Slayer', { category: 'media.anime', kind: 'name', slotTypes: ['anime', 'work'] })]);
  add('ja-en', 'なると', [row('ナルト', 'Naruto', { id: 'naruto', category: 'media.anime', kind: 'name' })]);
  if (grammar) {
    add('ja-en', '草生えた', [row('草生えた', 'Grass grew', { priority: 4, rank: 4 })]);
    add('ja-en', 'みかさ', [row('ミカサ', 'Mikasa', { category: 'media.character', slotTypes: ['character'] })]);
  }
  add('ja-en', 'さくら', [
    row('さくら', 'Sakura Kinomoto', { id: 'sakura_kinomoto', category: 'media.character', seriesId: 'cardcaptor' }),
    row('さくら', 'Sakura Haruno', { id: 'sakura_haruno', category: 'media.character', seriesId: 'naruto', priority: 50, rank: 50 }),
  ]);
  add('en-ja', 'hello', [row('hello', 'こんにちは')]);
  add('en-ja', 'thx', [row('thx', 'あり')]);
  add('en-ja', 'apple', [row('apple', 'リンゴ', { category: 'acnl.fruit', kind: 'name' })]);
  const encoded = Object.fromEntries(Object.entries(payloads).map(([path, payload]) => [path, Buffer.from(JSON.stringify(payload))]));
  const files = Object.fromEntries(Object.entries(encoded).map(([path, bytes]) => [path, {
    size: bytes.length,
    sha256: createHash('sha256').update(bytes).digest('hex'),
  }]));
  encoded['manifest.json'] = Buffer.from(JSON.stringify({ apiVersion: 1, version: '1.0.0', minimumClientVersion: '1.0.0', directions: sides, files }));
  return { encoded, greetings };
}

class CacheStorage {
  constructor() {
    const responses = new Map();
    this.cache = {
      async put(url, response) {
        responses.set(String(url), response.clone());
      },
      async match(url) {
        return responses.get(String(url))?.clone();
      },
    };
  }

  async open() {
    return this.cache;
  }
}

function transport(files) {
  const server = {
    online: true,
    calls: [],
    async fetch(url) {
      server.calls.push(String(url));
      if (!server.online) throw new Error('offline');
      assert.equal(url.origin, 'https://acnl.test');
      const bytes = files[url.pathname.slice('/api/v1/'.length)];
      return bytes ? new Response(bytes) : new Response(null, { status: 404 });
    },
  };
  return server;
}

test('normalization keeps UTF-8 shard selection deterministic across scripts', () => {
  for (const [source, expected] of [
    ['おｋ', 'おk'], ['おk', 'おk'], ['オケ', 'おけ'], ['ｶﾞ', 'が'],
    ['ＯＫ', 'ok'], ['THX', 'thx'], ['ｗｗｗｗｗ', 'wwwww'], ['wwww', 'ww'],
    ['　Ｗｅ’re！', "we're"], ['(^_^)', '(^_^)'], ['', ''], ['\ud800', ''], ['🍎', '🍎'],
  ]) assert.equal(normalize(source), expected);
  assert.equal(normalize('ｶﾞ', 'en'), 'ガ');
  assert.equal(shardBucket('hello'), 'ab');
  assert.equal(shardBucket('こん'), '54');
});

test('browser client translates exact and normalized forms without arbitrary substitution', async () => {
  const { encoded } = fixture();
  const server = transport(encoded);
  const client = new DictionaryClient(base, { fetch: server.fetch });
  for (const [input, expected, side] of [
    ['こん', 'Hey'], ['こんにちは', 'Hello'], ['こんちゃ', 'Hi'],
    ['おｋ', 'OK'], ['おけ', 'OK'], ['オケ', 'OK'], ['ＯＫ', 'OK'],
    ['草', 'LOL'], ['ｗｗｗｗｗ', 'LMAO'], ['wwww', 'LMAO'],
    ['THX', 'あり', 'en-ja'], ['HELLO', 'こんにちは', 'en-ja'],
    ['こんぶ', 'こんぶ'], ['めずらしい未知の文', 'めずらしい未知の文'], ['しま', 'しま'],
  ]) assert.equal((await client.translate(input, side)).text, expected, input);
  assert.equal((await client.translate('こんにちは', 'ja-en', { mode: 'standard', maxChars: 2 })).text, 'Hi');
  assert.equal((await client.translate('草', 'ja-en', { context: ['botany'] })).text, 'grass');
  assert.match((await client.translate('庭の草が生えている。 草')).text, /grass$/);
  assert.doesNotMatch((await client.translate('庭の草が生えている。 草')).text, /LOL/);
  assert.equal((await client.translate('むかつく')).text, 'むかつく');
  assert.equal((await client.translate('むかつく', 'ja-en', { allowOffensive: true })).text, 'Pisses me off');
  assert.equal((await client.translate('')).complete, true);
  assert.equal((await client.translate('\ud800')).segments[0].reason, 'unicode');
  assert.equal((await client.translate('あ'.repeat(10000))).segments[0].reason, 'length');
  const mixture = await client.translate('こん。未知の語句');
  assert.equal(mixture.text, 'Hey。未知の語句');
  assert.equal(mixture.complete, false);
  const before = server.calls.length;
  await client.translate('こんにちは');
  assert.equal(server.calls.length, before);
});

test('templates resolve typed dictionary terms, numbers and supplied entity names', async () => {
  const server = transport(fixture().encoded);
  const client = new DictionaryClient(base, { fetch: server.fetch });
  assert.equal((await client.translate('リンゴほしい')).text, 'LF apple');
  assert.equal((await client.translate('DO YOU HAVE APPLE?', 'en-ja')).text, 'リンゴある？');
  assert.notEqual((await client.translate('DO YOU HAVE APPLE', 'en-ja')).text, 'リンゴある？');
  assert.equal((await client.translate('Got apple?', 'en-ja')).text, 'リンゴある？');
  assert.equal((await client.translate('GOT APPLE？', 'en-ja')).text, 'リンゴある？');
  assert.equal((await client.translate('Got apple', 'en-ja')).text, 'リンゴ手に入れた');
  assert.doesNotMatch((await client.translate('I got apple?', 'en-ja')).text, /手に入れた/);
  assert.equal((await client.translate('３分まって')).text, 'Wait 3 min');
  assert.equal((await client.translate('３本ください')).text, '3, please');
  assert.equal((await client.translate('１本ください')).complete, false);
  assert.equal((await client.translate('リンゴをください')).text, 'apples, please');
  assert.equal((await client.translate('鬼滅みた')).text, 'I watched Demon Slayer');
  const character = await client.translate('さくら');
  assert.equal(character.text, 'さくら');
  assert.deepEqual(character.alternatives, ['Sakura Kinomoto', 'Sakura Haruno']);
  assert.equal((await client.translate('さくら', 'ja-en', { seriesId: 'naruto' })).text, 'Sakura Haruno');
  assert.equal((await client.translate('ナルトのさくら')).text, 'Sakura Haruno from Naruto');
  assert.equal((await client.translate('架空素材ほしい')).text, '架空素材ほしい');
  assert.equal((await client.translate('ユウの村いこ')).text, 'ユウの村いこ');
  const named = await client.translate('ユウの村いこ', 'ja-en', { entities: [{ type: 'player', source: 'ユウ', target: 'Yu' }] });
  assert.equal(named.text, "Let's visit Yu's town");
});

test('category browsing, exact search, offline startup and SHA-256 validation', async () => {
  const { encoded, greetings } = fixture();
  const cacheStorage = new CacheStorage();
  const server = transport(encoded);
  const online = new DictionaryClient(base, { fetch: server.fetch, cacheStorage });
  assert.equal((await online.search('', { category: 'greetings' })).rows[0].text, 'Hello');
  assert.deepEqual((await online.search('', { category: 'conversation', mode: 'formal' })).rows, [
    { key: '質問', source: '質問', text: 'Question', category: 'conversation', preview: true },
  ]);
  assert.equal((await online.search('こん')).rows[0].text, 'Hey');
  assert.equal((await online.search('こん', { category: 'trading' })).rows.length, 0);
  const progress = [];
  await online.saveOffline((done, total) => progress.push([done, total]));
  assert.equal(progress.at(-1)[0], progress[0][1]);
  server.online = false;
  const offline = new DictionaryClient(base, { fetch: server.fetch, cacheStorage });
  assert.equal((await offline.translate('こんにちは')).text, 'Hello');
  assert.equal((await offline.translate('リンゴほしい')).text, 'LF apple');

  const corrupt = transport({ ...encoded, [greetings]: Buffer.alloc(encoded[greetings].length, 0x61) });
  const retry = new DictionaryClient(base, { fetch: corrupt.fetch });
  await assert.rejects(retry.translate('こんにちは'), /failed verification/);
  assert.equal(corrupt.calls.filter(url => url.includes(greetings)).length, 2);

  const tooNew = { ...JSON.parse(encoded['manifest.json']), minimumClientVersion: '2.0.0' };
  const unavailable = transport({ ...encoded, 'manifest.json': JSON.stringify(tooNew) });
  await assert.rejects(new DictionaryClient(base, { fetch: unavailable.fetch }).manifest(), /newer client/);
});

test('verified hybrid grammar resolves word sense, clause roles and mode differences locally', async () => {
  const grammar = JSON.parse(await readFile(new URL('../data/hybrid/grammar.json', import.meta.url), 'utf-8'));
  const server = transport(fixture(grammar).encoded);
  const client = new DictionaryClient(base, { fetch: server.fetch });
  for (const [input, expected, mode] of [
    ['通信落ちた', 'Got disconnected'],
    ['試験落ちた', 'Failed the exam'],
    ['写真とって', 'Take a pic'],
    ['写真とって', 'Take a photo', 'literal'],
    ['アイテムとって', 'Pick up the item'],
    ['草生えた', 'LOL'],
    ['庭に草が生えた', 'Grass grew in the garden'],
    ['ワンピース着てる', 'Wearing a dress'],
    ['ミカサが好きじゃない', "I don't like Mikasa"],
    ['明日友達に青いバラを３本あげる', "I'll give my friend 3 blue roses tomorrow."],
    ['thx あり', 'Thanks'],
  ]) {
    const result = await client.translate(input, 'ja-en', { mode });
    assert.equal(result.text, expected, input);
    assert.equal(result.segments[0].method, 'grammar', input);
  }
  assert.equal((await client.translate('こんぶ')).text, 'こんぶ');
  assert.equal((await client.translate('青いバラ１本ほしい')).complete, false);
});

const generated = new URL('../docs/api/v1/manifest.json', import.meta.url);
const hasGenerated = await readFile(generated).then(() => true, () => false);

test('current distribution integrates with the browser client', { skip: !hasGenerated }, async () => {
  const directory = new URL('./', generated);
  const client = new DictionaryClient(base, {
    fetch: async url => {
      const path = url.pathname.slice('/api/v1/'.length);
      const bytes = await readFile(new URL(path, directory));
      return new Response(bytes);
    },
  });
  for (const [input, expected, side] of [
    ['こん', 'Hey'], ['こんにちは', 'Hello'], ['あり', 'Thx'], ['おか', 'WB'],
    ['草', 'LOL'], ['りょ', 'Got it'], ['フレぼ', 'LF friends'],
    ['改札あけた', "Gate's open"], ['THX', 'あり', 'en-ja'],
  ]) assert.equal((await client.translate(input, side)).text, expected, input);
  assert.equal((await client.translate('これは訳に載っていなそうな文面です')).complete, false);
  assert.doesNotMatch((await client.translate('草が生えている')).text, /LOL/);
  assert.doesNotMatch((await client.translate('こんぶ')).text, /Hey/);
  const categories = await client.categories();
  const named = await client.search('', { category: 'acnl.villagers' });
  assert.ok(categories['acnl.villagers'].count > 0);
  assert.ok(named.rows.length > 0);
  if (Object.hasOwn(categories, 'media.anime')) {
    assert.equal((await client.translate('鬼滅みた？')).text, 'Seen Demon Slayer?');
    assert.equal((await client.translate('ミカサすき')).text, 'I like Mikasa');
    assert.equal((await client.translate('ナルトのサクラ')).text, 'Sakura from Naruto');
    const ambiguous = await client.translate('ワンピース');
    assert.equal(ambiguous.text, 'ワンピース');
    assert.ok(ambiguous.alternatives.includes('One Piece'));
    assert.ok(ambiguous.alternatives.includes('Dress'));
  }
  const manifest = await client.manifest();
  if (Object.hasOwn(manifest.files, 'packs/grammar/rules.json')) {
    assert.equal((await client.translate('写真とって')).text, 'Take a pic');
    assert.equal((await client.translate('写真とって', 'ja-en', { mode: 'literal' })).text, 'Take a photo');
    assert.equal((await client.translate('庭に草が生えた')).text, 'Grass grew in the garden');
    assert.equal((await client.translate('草生えた')).text, 'LOL');
  }
});
