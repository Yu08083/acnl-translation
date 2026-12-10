import { ChatComposition, EnglishChatComposition, HybridGrammar, compositionInputLimit } from './hybrid.mjs';

const encoder = new TextEncoder();
const decoder = new TextDecoder('utf-8', { fatal: true });
export const modes = ['standard', 'casual', 'compact', 'gaming', 'formal', 'literal'];
export const clientVersion = '1.2.0';
const maxInput = 4096;
const maxAsset = 100 * 1024 * 1024;
const grammarPath = 'packs/grammar/rules.json';
const compositionPath = 'packs/grammar/composition.json';
const englishCompositionPath = 'packs/grammar/english-frames.json';
const cacheName = 'acnl-translation-verified-v1';
const slotPattern = /\{([a-z][a-z0-9_]*)(?:\|(article|plural))?\}/g;
const separatorPattern = /([。！？，、!?;；]+|(?<!\d)[,.](?!\d)|[\r\n]+)/;
const botanyPattern = /雑草|植物|芝生|草花|草むしり|草(?:が生え|を(?:植|刈|抜|取))|(?:庭|村|畑|公園|道端|庭先)(?:に|で|の)草|\b(?:botany|garden|gardening|grass|lawn|plant|plants|weeds)\b/i;
const workSlots = new Set(['anime', 'manga', 'light_novel', 'work']);
const slotAliases = {
  item: ['item', 'items', 'furniture', 'clothing', 'tool', 'tools', 'fruit', 'fish', 'insects', 'bugs', 'flowers', 'shells', 'seashells', 'fossils', 'gyroids', 'sea_creatures', 'plants', 'ore', 'food'],
  resident: ['resident', 'villager', 'villagers'],
  npc: ['npc', 'npcs'],
  player: ['player', 'players'],
  town: ['town', 'towns'],
  place: ['location', 'locations', 'place', 'places', 'facilities'],
  color: ['color', 'colors', 'colour', 'colours'],
  action: ['action', 'actions', 'verb'],
  state: ['state', 'states', 'status'],
  anime: ['anime'],
  character: ['character', 'characters'],
  manga: ['manga'],
  light_novel: ['light_novel', 'lightnovels'],
  work: ['anime', 'manga', 'light_novel', 'lightnovels', 'work'],
  game: ['game', 'gaming'],
  person: ['person', 'people'],
  song: ['song', 'songs'],
  artist: ['artist', 'artists'],
  film: ['film', 'movies'],
  species: ['species', 'animals', 'plants'],
  animal: ['animal', 'animals'],
  team: ['team', 'sports'],
  brand: ['brand', 'brands'],
};

function katakanaToHiragana(character) {
  return String.fromCodePoint(character.codePointAt(0) - 0x60);
}

function validString(value) {
  return typeof value === 'string' && !/[\ud800-\udfff]/u.test(value);
}

export function normalize(value, language = 'ja') {
  if (!validString(value)) return '';
  let key = value.normalize('NFKC')
    .replace(/[A-Z]/g, character => character.toLowerCase())
    .replace(/[\u2018\u2019\u02bc\uff07]/g, "'")
    .replace(/[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g, ' ')
    .replace(/^ | $/g, '');
  if (language === 'ja') key = key.replace(/[\u30a1-\u30f6\u30fd-\u30fe]/g, katakanaToHiragana);
  if (/[\p{L}\p{N}]/u.test(key)) key = key.replace(/[?!。、,.…！？，．]+$/u, '');
  if (/^w{2,}$/.test(key)) return key.length < 5 ? 'ww' : 'wwwww';
  return key;
}

export function shardBucket(key) {
  let hash = 2166136261;
  for (const byte of encoder.encode(key)) hash = Math.imul(hash ^ byte, 16777619);
  return (hash & 255).toString(16).padStart(2, '0');
}

function safePath(path) {
  return typeof path === 'string' && /^(?:[A-Za-z0-9._-]+\/)*[A-Za-z0-9._-]+$/.test(path)
    && !path.split('/').some(part => part === '.' || part === '..');
}

function object(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function supportsVersion(minimum) {
  if (!/^(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}$/.test(minimum)) return false;
  const installed = clientVersion.split('.').map(Number);
  const required = minimum.split('.').map(Number);
  for (const [index, part] of installed.entries()) {
    if (part !== required[index]) return part > required[index];
  }
  return true;
}

function validateManifest(manifest) {
  if (!object(manifest) || manifest.apiVersion !== 1 || !object(manifest.directions) || !object(manifest.files)) {
    throw new Error('Invalid dictionary manifest');
  }
  if (!supportsVersion(manifest.minimumClientVersion)) throw new Error('Dictionary requires a newer client');
  for (const [path, metadata] of Object.entries(manifest.files)) {
    if (!safePath(path) || !object(metadata) || !Number.isSafeInteger(metadata.size)
      || metadata.size < 0 || metadata.size > maxAsset || !/^[\da-f]{64}$/.test(metadata.sha256)) {
      throw new Error('Invalid dictionary asset metadata');
    }
  }
  for (const direction of Object.values(manifest.directions)) {
    if (!object(direction) || !object(direction.shards) || !object(direction.rawShards)) {
      throw new Error('Invalid shard list');
    }
    for (const path of [...Object.values(direction.shards), ...Object.values(direction.rawShards)]) {
      if (!Object.hasOwn(manifest.files, path)) throw new Error('Missing shard metadata');
    }
  }
  return manifest;
}

function unique(values) {
  return [...new Set(values.filter(value => typeof value === 'string' && value.length > 0))];
}

function uniqueTranslations(values) {
  const seen = new Set();
  return unique(values).filter(value => {
    const key = value.normalize('NFKC').toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function candidateList(record, mode) {
  const values = record.modes ?? {};
  const fallback = mode === 'gaming' ? [values.compact, values.casual]
    : mode === 'compact' ? [values.gaming, values.casual] : [];
  return uniqueTranslations([values[mode], ...fallback, values.standard, ...Object.values(values), ...(record.alternatives ?? [])]);
}

function settings(options) {
  const mode = String(options.mode ?? 'gaming').toLowerCase();
  const limit = options.maxChars ?? Infinity;
  if (!modes.includes(mode) || !(limit === Infinity || (Number.isInteger(limit) && limit >= 0))) {
    throw new TypeError('Invalid translation options');
  }
  return {
    ...options, mode, limit,
    context: new Set(options.context ?? []),
    seriesIds: new Set(options.seriesId ? [options.seriesId] : []),
  };
}

function rowSeries(row) {
  return unique([row.id, row.seriesId, ...(row.relatedSeriesIds ?? [])]);
}

function matchesSeries(row, options) {
  return options.seriesIds.size > 0 && rowSeries(row).some(id => options.seriesIds.has(id));
}

function contextScore(row, options) {
  const labels = new Set([row.category, ...(row.context ?? []), ...(row.flags ?? [])]);
  return [...options.context].filter(label => labels.has(label)).length;
}

function compatible(row, options) {
  if (options.category && row.category !== options.category) return false;
  if (options.seriesIds.size && row.seriesId && !matchesSeries(row, options)) return false;
  const flags = row.flags ?? [];
  if (flags.includes('offensive') && !options.allowOffensive) return false;
  if (flags.includes('context-required') && contextScore(row, options) === 0) return false;
  const labels = [row.category, ...(row.context ?? []), ...flags].join(' ');
  if (options.context.has('botany') && normalize(row.source) === '草' && /slang|reaction|laugh|chat/i.test(labels)) return false;
  if (options.safeOnly && !['name', 'phrase'].includes(row.kind) && !flags.includes('slang')) return false;
  return true;
}

function orderRows(rows, options) {
  return rows.sort((a, b) => Number(matchesSeries(b, options)) - Number(matchesSeries(a, options))
    || contextScore(b, options) - contextScore(a, options)
    || (b.priority ?? 0) - (a.priority ?? 0) || (b.rank ?? 0) - (a.rank ?? 0));
}

function choose(rows, source, options) {
  const ranked = orderRows(rows.filter(row => compatible(row, options)), options);
  const preferred = ranked[0];
  if (!preferred) return null;
  const primary = candidateList(preferred, options.mode);
  const knownSeries = matchesSeries(preferred, options);
  const tied = ranked.filter(row => contextScore(row, options) === contextScore(preferred, options)
    && matchesSeries(row, options) === knownSeries
    && row.priority === preferred.priority && (row.rank ?? row.priority) === (preferred.rank ?? preferred.priority));
  const characters = ranked.filter(row => row.category === 'media.character' && contextScore(row, options) === contextScore(preferred, options));
  const potential = !knownSeries && preferred.category === 'media.character' && new Set(characters.map(row => row.seriesId ?? row.id)).size > 1
    ? characters : tied;
  if (uniqueTranslations(potential.map(row => candidateList(row, options.mode)[0])).length > 1) {
    return { ...unknown(source, 'ambiguous'), alternatives: uniqueTranslations(potential.flatMap(row => candidateList(row, options.mode))) };
  }
  const text = primary.find(value => [...value].length <= options.limit);
  if (!text) return null;
  const alternatives = uniqueTranslations([text, ...ranked.flatMap(row => candidateList(row, options.mode))]).slice(1);
  return { text, source, translated: true, id: preferred.id, alternatives, row: preferred };
}

function escapeRegex(input) {
  return input.replace(/[$.*+?^{}()|[\]\\]/g, '\\$&');
}

function compilePattern(pattern) {
  const tokens = [...pattern.matchAll(slotPattern)];
  if (tokens.length === 0 || tokens.length > 4 || tokens.some(token => token[2])) return null;
  let expression = '^';
  let cursor = 0;
  const names = new Set();
  for (const [index, token] of tokens.entries()) {
    const name = token[1];
    const literal = pattern.slice(cursor, token.index);
    if (index > 0 && !literal) return null;
    expression += escapeRegex(literal);
    expression += names.has(name) ? '\\k<' + name + '>' : '(?<' + name + '>.{1,128}?)';
    names.add(name);
    cursor = token.index + token[0].length;
  }
  expression += escapeRegex(pattern.slice(cursor)) + '$';
  return new RegExp(expression, 'u');
}

function compileTemplates(templates) {
  return templates.map(template => ({
    ...template,
    question: hasQuestion(template.pattern),
    raw: compilePattern(template.pattern),
    normalized: compilePattern(normalize(template.pattern, template.direction.split('-')[0])),
  })).filter(template => template.raw && template.normalized)
    .sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0));
}

function hasQuestion(text) {
  return /[?？][!?！？]*\s*$/u.test(text);
}

function numericSlot(input, type, direction) {
  const value = normalize(input, direction.split('-')[0]);
  if (type === 'quantity_plural') return /^[0-9]{1,9}$/.test(value) && Number(value) >= 2 ? value : null;
  if (type === 'price') {
    const price = value.match(/^([0-9]{1,9})べる$/);
    return price && direction === 'ja-en' ? price[1] + (Number(price[1]) === 1 ? ' Bell' : ' Bells') : null;
  }
  if (type === 'hour') {
    const hour = value.match(/^(午前|午後)?([01]?[0-9]|2[0-3])時(?:([0-5]?[0-9])分)?$/);
    if (!hour || (hour[1] && Number(hour[2]) > 12) || direction !== 'ja-en') return null;
    const minutes = hour[3] ? ':' + hour[3].padStart(2, '0') : '';
    const period = hour[1] ? (hour[1] === '午前' ? ' am' : ' pm') : '';
    const clockHour = hour[1] ? Number(hour[2]) || 12 : Number(hour[2]);
    return clockHour + minutes + period;
  }
  if (['number', 'quantity', 'money', 'amount', 'duration', 'integer'].includes(type)) {
    if (/^(?:[0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{3}){1,3})(?:\.[0-9]{1,3})?$/.test(value)) return value;
    const units = value.match(/^([0-9]{1,5}(?:\.[0-9]{1,2})?)万$/);
    if (units && ['money', 'amount'].includes(type)) return String(Math.round(Number(units[1]) * 10000));
  }
  if (type === 'time') {
    if (/^(?:[01]?[0-9]|2[0-3]):[0-5][0-9]$/.test(value)) return value;
    const japanese = value.match(/^([01]?[0-9]|2[0-3])時(?:([0-5]?[0-9])分)?$/);
    if (japanese) return direction.startsWith('ja-') ? japanese[1] + ':' + (japanese[2] ?? '0').padStart(2, '0') : value;
    const english = value.match(/^(0?[1-9]|1[0-2])(?::([0-5][0-9]))? ?([ap])\.?m$/);
    if (english && direction.endsWith('-ja')) return (english[3] === 'a' ? '午前' : '午後') + Number(english[1]) + '時' + (english[2] ? Number(english[2]) + '分' : '');
  }
  if (type === 'date') {
    if (/^[0-9]{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])$/.test(value)) return value;
    const japanese = value.match(/^(0?[1-9]|1[0-2])月(0?[1-9]|[12][0-9]|3[01])日$/);
    if (japanese) return direction.startsWith('ja-') ? Number(japanese[1]) + '/' + Number(japanese[2]) : value;
    const english = value.match(/^(0?[1-9]|1[0-2])\/(0?[1-9]|[12][0-9]|3[01])$/);
    if (english && direction.endsWith('-ja')) return Number(english[1]) + '月' + Number(english[2]) + '日';
  }
  return null;
}

function slotMatches(row, type) {
  const accepted = slotAliases[type] ?? (type === 'name' ? ['name', 'player', 'town', 'villager', 'resident', 'npc', 'villagers', 'npcs'] : [type]);
  const categories = String(row.category).split(/[._/-]/);
  return (row.slotTypes ?? []).some(label => accepted.includes(label)) || categories.some(label => accepted.includes(label));
}

function suppliedEntity(input, type, entities) {
  if (!Array.isArray(entities)) return null;
  const entity = entities.find(value => (type === 'name' || value.type === type)
    && normalize(value.source) === normalize(input));
  if (!entity) return null;
  const text = entity.target ?? entity.source;
  return validString(text) && text.length <= 128 ? { text } : null;
}

function renderTemplate(pattern, slots, direction) {
  let available = true;
  const text = pattern.replace(slotPattern, (_, name, form) => {
    const value = slots[name];
    if (!value) {
      available = false;
      return '';
    }
    if (!direction.endsWith('-en') || !form) return value.text;
    if (form === 'article' && typeof value.forms?.article === 'string') return value.forms.article + (value.forms.article ? ' ' : '') + value.text;
    if (form === 'plural' && typeof value.forms?.plural === 'string') return value.forms.plural;
    available = false;
    return '';
  });
  return available ? text : '';
}

function unknown(source, reason = 'unregistered') {
  return { source, text: source, translated: false, reason, alternatives: [] };
}

async function readBytes(response, size) {
  if (!response.body) return null;
  const bytes = new Uint8Array(size);
  const reader = response.body.getReader();
  let position = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return position === size ? bytes : null;
      if (position + value.byteLength > size) {
        await reader.cancel();
        return null;
      }
      bytes.set(value, position);
      position += value.byteLength;
    }
  } finally {
    reader.releaseLock();
  }
}

export class DictionaryClient {
  constructor(baseUrl, options = {}) {
    this.base = new URL(baseUrl, globalThis.location?.href);
    if (!this.base.pathname.endsWith('/')) this.base.pathname += '/';
    this.network = options.fetch ?? globalThis.fetch.bind(globalThis);
    this.storage = options.cacheStorage ?? globalThis.caches;
    this.memoryLimit = options.memoryLimit ?? 16 * 1024 * 1024;
    this.memory = new Map();
    this.lookupCache = new Map();
    this.lookupCacheLimit = Math.min(256, Math.floor(this.memoryLimit / (32 * 1024)));
    this.inflight = new Map();
    this.memorySize = 0;
    this.manifestPromise = null;
    this.templatePromise = null;
    this.grammarPromise = null;
    this.compositionPromises = new Map();
  }

  async cache() {
    if (!this.storage) return null;
    this.cachePromise ??= this.storage.open(cacheName).catch(() => null);
    return this.cachePromise;
  }

  async manifest() {
    this.manifestPromise ??= this.loadManifest().catch(error => {
      this.manifestPromise = null;
      throw error;
    });
    return this.manifestPromise;
  }

  async loadManifest() {
    const url = new URL('manifest.json', this.base);
    const cache = await this.cache();
    try {
      const response = await this.network(url, { cache: 'no-cache' });
      if (!response.ok) throw new Error('Dictionary manifest is unavailable');
      const manifest = validateManifest(await response.clone().json());
      if (cache) await cache.put(url, response).catch(() => {});
      return manifest;
    } catch (error) {
      const saved = await cache?.match(url);
      if (saved) return validateManifest(await saved.json());
      throw error;
    }
  }

  async fetchAsset(path, metadata, persist = false) {
    const url = new URL(path, this.base);
    const cache = await this.cache();
    if (persist && !cache) throw new Error('Offline storage is unavailable');
    const cacheKey = new URL(url);
    cacheKey.searchParams.set('acnl-sha256', metadata.sha256);
    const saved = await cache?.match(cacheKey);
    for (const attempt of [0, 1, 2]) {
      if (attempt === 0 && !saved) continue;
      let response = saved;
      if (attempt > 0) {
        if (attempt === 2) url.searchParams.set('sha256', metadata.sha256);
        try {
          response = await this.network(url, { cache: attempt === 2 ? 'reload' : 'default' });
        } catch {
          continue;
        }
      }
      if (!response?.ok) continue;
      const declared = Number(response.headers.get('content-length'));
      if (declared > maxAsset) continue;
      const bytes = await readBytes(response, metadata.size).catch(() => null);
      if (!bytes) continue;
      if (!globalThis.crypto?.subtle) throw new Error('Dictionary verification requires a secure context');
      const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
      const hash = [...digest].map(byte => byte.toString(16).padStart(2, '0')).join('');
      if (hash !== metadata.sha256) continue;
      if (attempt && cache) {
        const saving = cache.put(cacheKey, new Response(bytes));
        await (persist ? saving : saving.catch(() => {}));
      }
      return bytes;
    }
    throw new Error('Dictionary asset failed verification');
  }

  remember(path, data, size) {
    if (size > this.memoryLimit) return;
    while (this.memory.size && (this.memorySize + size > this.memoryLimit || this.memory.size >= 24)) {
      const key = this.memory.keys().next().value;
      this.memorySize -= this.memory.get(key).size;
      this.memory.delete(key);
    }
    this.memory.set(path, { data, size });
    this.memorySize += size;
  }

  async read(path) {
    const manifest = await this.manifest();
    if (!safePath(path) || !Object.hasOwn(manifest.files, path)) throw new Error('Unknown dictionary asset');
    const cached = this.memory.get(path);
    if (cached) {
      this.memory.delete(path);
      this.memory.set(path, cached);
      return cached.data;
    }
    if (!this.inflight.has(path)) {
      const pending = this.fetchAsset(path, manifest.files[path]).then(bytes => {
        const data = JSON.parse(decoder.decode(bytes));
        this.remember(path, data, bytes.byteLength);
        return data;
      }).finally(() => this.inflight.delete(path));
      this.inflight.set(path, pending);
    }
    return this.inflight.get(path);
  }

  async categories() {
    return this.read('categories/index.json');
  }

  async stats() {
    return this.read('stats.json');
  }

  async saveOffline(progress = () => {}, directions = []) {
    const manifest = await this.manifest();
    const selected = directions.length ? directions : Object.keys(manifest.directions);
    const paths = new Set(['stats.json', 'templates.json', 'categories/index.json', grammarPath, compositionPath, englishCompositionPath]);
    for (const direction of selected) {
      if (!Object.hasOwn(manifest.directions, direction)) continue;
      const { shards, rawShards } = manifest.directions[direction];
      for (const path of [...Object.values(shards), ...Object.values(rawShards)]) paths.add(path);
    }
    const categories = await this.categories();
    for (const metadata of Object.values(categories)) {
      for (const direction of selected) {
        for (const path of metadata.paths?.[direction] ?? []) paths.add(path);
      }
    }
    const available = [...paths].filter(path => Object.hasOwn(manifest.files, path));
    let done = 0;
    let cursor = 0;
    progress(done, available.length);
    const save = async () => {
      while (cursor < available.length) {
        const path = available[cursor++];
        await this.fetchAsset(path, manifest.files[path], true);
        progress(++done, available.length);
      }
    };
    await Promise.all([save(), save()]);
  }

  async entriesFor(input, direction, raw = false) {
    const manifest = await this.manifest();
    if (!Object.hasOwn(manifest.directions, direction)) throw new TypeError('Unsupported translation direction');
    const key = raw ? input : normalize(input, direction.split('-')[0]);
    if (!key) return [];
    const index = JSON.stringify([direction, raw, key]);
    if (this.lookupCache.has(index)) {
      const saved = this.lookupCache.get(index);
      this.lookupCache.delete(index);
      this.lookupCache.set(index, saved);
      return saved;
    }
    const side = manifest.directions[direction];
    const path = (raw ? side.rawShards : side.shards)[shardBucket(key)];
    const shard = path ? await this.read(path) : null;
    const rows = shard && Object.hasOwn(shard, key) ? shard[key] : [];
    if (this.lookupCacheLimit > 0 && key.length <= 128 && rows.length <= 8
      && (!rows.length || JSON.stringify(rows).length <= 4096)) {
      this.lookupCache.set(index, rows);
      if (this.lookupCache.size > this.lookupCacheLimit) this.lookupCache.delete(this.lookupCache.keys().next().value);
    }
    return rows;
  }

  async search(input, { direction = 'ja-en', category = '', page = 0, mode = 'gaming', seriesId } = {}) {
    if (!validString(input) || input.length > 128) return { rows: [], page: 0, pages: 0 };
    const manifest = await this.manifest();
    if (!Object.hasOwn(manifest.directions, direction)) throw new TypeError('Unsupported translation direction');
    const project = (key, row) => ({ key, ...row, text: candidateList(row, mode)[0] ?? '' });
    if (input.trim()) {
      const [exact, normalized] = await Promise.all([this.entriesFor(input, direction, true), this.entriesFor(input, direction)]);
      const seen = new Set();
      const key = normalize(input, direction.split('-')[0]);
      const rows = [...exact, ...normalized].filter(row => {
        if (category && row.category !== category) return false;
        if (seriesId && !rowSeries(row).includes(seriesId)) return false;
        const identity = JSON.stringify([row.id, row.source]);
        if (seen.has(identity)) return false;
        seen.add(identity);
        return true;
      }).map(row => project(key, row));
      return { rows, page: 0, pages: rows.length ? 1 : 0 };
    }
    if (!category) return { rows: [], page: 0, pages: 0 };
    const categories = await this.categories();
    const pages = Object.hasOwn(categories, category) ? categories[category].paths?.[direction] ?? [] : [];
    if (!pages.length) return { rows: [], page: 0, pages: 0 };
    const selected = Math.max(0, Math.min(Math.trunc(page) || 0, pages.length - 1));
    const payload = await this.read(pages[selected]);
    const rows = [];
    for (const [key, values] of Object.entries(payload)) {
      const compact = typeof values[0] === 'string' && typeof values[1] === 'string';
      if (compact && !seriesId) {
        rows.push({ key, source: values[0], text: values[1], category, preview: true });
        continue;
      }
      const entries = compact ? await this.entriesFor(key, direction) : values;
      for (const row of entries) {
        if (seriesId && (row.category !== category || !rowSeries(row).includes(seriesId))) continue;
        rows.push(project(key, row));
      }
    }
    return { rows, page: selected, pages: pages.length };
  }

  async lookup(input, direction, options) {
    const raw = await this.entriesFor(input, direction, true);
    const exact = choose(raw, input, options);
    if (exact && (options.category || exact.row?.context?.some(tag => options.context.has(tag)) ||
      raw.some(row => !(row.flags ?? []).includes('community-label')))) return { ...exact, method: 'exact' };
    const rows = await this.entriesFor(input, direction);
    const matched = choose(rows, input, options);
    return matched ? { ...matched, method: matched.row?.source === input ? 'exact' : 'normalized' } : null;
  }

  async resolveSlot(input, type, direction, options) {
    const supplied = suppliedEntity(input, type, options.entities);
    if (supplied) return supplied;
    const numeric = numericSlot(input, type, direction);
    if (numeric !== null) return { text: numeric };
    const [raw, normalized] = await Promise.all([this.entriesFor(input, direction, true), this.entriesFor(input, direction)]);
    const slotOptions = { ...options, category: '', limit: Infinity, safeOnly: false, mode: 'standard' };
    for (const entries of [raw, normalized]) {
      const typed = entries.filter(row => slotMatches(row, type));
      const match = choose(typed, input, slotOptions);
      if (match?.translated) return { text: match.text, forms: match.row.forms, row: match.row };
    }
    return null;
  }

  async templates(input, direction, options) {
    if (input.length > 256) return null;
    this.templatePromise ??= this.read('templates.json').then(compileTemplates).catch(error => {
      this.templatePromise = null;
      throw error;
    });
    const templates = (await this.templatePromise)
      .filter(template => template.direction === direction && (!options.category || options.category === template.category));
    const normalized = normalize(input, direction.split('-')[0]);
    const question = hasQuestion(input);
    const passes = [
      { rule: 'raw', text: input, question },
      { rule: 'normalized', text: normalized, question },
    ];
    for (const pass of passes) {
      for (const template of templates) {
        if (template.question !== pass.question) continue;
        const groups = template[pass.rule].exec(pass.text)?.groups;
        if (!groups) continue;
        const slots = await this.templateSlots(template, groups, direction, options);
        if (!slots) continue;
        const results = uniqueTranslations(candidateList(template, options.mode).map(pattern => renderTemplate(pattern, slots, direction)));
        const text = results.find(value => [...value].length <= options.limit);
        if (text) return { text, source: input, translated: true, id: template.id, method: 'template', alternatives: results.filter(value => value !== text) };
      }
    }
    return null;
  }

  async templateSlots(template, groups, direction, options) {
    const slots = Object.create(null);
    const slotOrder = Object.entries(groups).sort(([a], [b]) =>
      Number(workSlots.has(template.slots[b])) - Number(workSlots.has(template.slots[a])));
    let scope = options;
    for (const [name, value] of slotOrder) {
      const type = template.slots[name];
      const matched = type && await this.resolveSlot(value, type, direction, scope);
      if (!matched) return null;
      slots[name] = matched;
      if (workSlots.has(type) && matched.row) {
        scope = { ...scope, seriesIds: new Set([...scope.seriesIds, ...rowSeries(matched.row)]) };
      }
    }
    return slots;
  }

  async grammar(input, direction, options) {
    if (direction !== 'ja-en' || input.length > 256) return null;
    const manifest = await this.manifest();
    if (!Object.hasOwn(manifest.files, grammarPath)) return null;
    this.grammarPromise ??= this.read(grammarPath).then(data => new HybridGrammar(data, normalize)).catch(() => {
      this.grammarPromise = null;
      return null;
    });
    const grammar = await this.grammarPromise;
    return grammar?.apply(input, direction, options, this.resolveSlot.bind(this)) ?? null;
  }

  async compose(input, direction, options) {
    if (!['ja-en', 'en-ja'].includes(direction)) return null;
    const japanese = direction === 'ja-en';
    if (input.length > (japanese ? compositionInputLimit : 160)) return null;
    const path = japanese ? compositionPath : englishCompositionPath;
    const manifest = await this.manifest();
    if (!Object.hasOwn(manifest.files, path)) return null;
    if (!this.compositionPromises.has(path)) {
      const Engine = japanese ? ChatComposition : EnglishChatComposition;
      this.compositionPromises.set(path, this.read(path).then(data => new Engine(data, normalize)).catch(() => {
        this.compositionPromises.delete(path);
        return null;
      }));
    }
    const composition = await this.compositionPromises.get(path);
    return composition?.apply(input, direction, options, this.resolveSlot.bind(this)) ?? null;
  }

  async whole(input, direction, options) {
    const matched = await this.lookup(input, direction, options);
    const manifest = await this.manifest();
    const hasRules = (direction === 'ja-en' ? [grammarPath, compositionPath] : [englishCompositionPath])
      .some(path => Object.hasOwn(manifest.files, path));
    if (matched?.translated && (matched.row.priority >= 80 || matched.row.verified || !hasRules)) return matched;
    const template = await this.templates(input, direction, options).catch(error => {
      if (!matched) throw error;
      return null;
    });
    return template ?? await this.grammar(input, direction, options) ?? await this.compose(input, direction, options) ?? matched;
  }

  async split(input, direction, options) {
    const clauses = input.split(separatorPattern);
    if (clauses.length > 25) return [unknown(input)];
    const result = [];
    for (const [index, clause] of clauses.entries()) {
      if (!clause) continue;
      if (index % 2 || !clause.trim()) {
        result.push({ source: clause, text: clause, separator: true, translated: false, alternatives: [] });
        continue;
      }
      const trimmed = clause.trim();
      const next = clauses[index + 1] ?? '';
      const questionMark = hasQuestion(next) ? next : '';
      const parts = index === 0 && clauses.length === 1 ? null
        : await this.whole(trimmed + questionMark, direction, options);
      if (parts) {
        const leading = clause.slice(0, clause.indexOf(trimmed));
        const trailing = clause.slice(leading.length + trimmed.length);
        const text = questionMark ? parts.text.replace(/[?？][!?！？]*\s*$/u, '') : parts.text;
        result.push({ ...parts, source: clause, text: leading + text + trailing });
        continue;
      }
      const words = clause.split(/([\t \u3000]+)/);
      if (words.length < 2 || words.length > 23) {
        result.push(unknown(clause));
        continue;
      }
      for (const [wordIndex, word] of words.entries()) {
        if (!word) continue;
        if (wordIndex % 2) {
          result.push({ source: word, text: word, separator: true, translated: false, alternatives: [] });
          continue;
        }
        result.push(await this.lookup(word, direction, { ...options, safeOnly: true }) ?? unknown(word));
      }
    }
    return result.some(segment => segment.translated || segment.alternatives.length) ? result : [unknown(input)];
  }

  async translate(input, direction = 'ja-en', options = {}) {
    if (typeof input !== 'string') throw new TypeError('Translation input must be a string');
    const config = settings(options);
    let segments;
    if (!input) segments = [];
    else if (input.length > maxInput) segments = [unknown(input, 'length')];
    else if (!validString(input)) segments = [unknown(input, 'unicode')];
    else {
      if (botanyPattern.test(input)) config.context.add('botany');
      const matched = await this.whole(input, direction, config);
      segments = matched ? [matched] : await this.split(input, direction, config);
      if ([...segments.map(segment => segment.text).join('')].length > config.limit) segments = [unknown(input, 'length')];
    }
    return {
      text: segments.map(segment => segment.text).join(''),
      segments,
      alternatives: uniqueTranslations(segments.flatMap(segment => segment.alternatives)),
      complete: segments.every(segment => segment.translated || segment.separator),
    };
  }
}
