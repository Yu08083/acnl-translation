const worker = new Worker(new URL('./worker.mjs', import.meta.url), { type: 'module' });
const requests = new Map();
let requestNumber = 0;

worker.addEventListener('message', ({ data }) => {
  const pending = requests.get(data.id);
  if (!pending) return;
  if (data.progress) {
    pending.onProgress?.(data.progress);
    return;
  }
  requests.delete(data.id);
  if (data.error) pending.reject(new Error(data.error));
  else pending.resolve(data.result);
});

worker.addEventListener('error', () => {
  for (const request of requests.values()) request.reject(new Error('Dictionary worker failed'));
  requests.clear();
});

function request(action, payload, onProgress) {
  return new Promise((resolve, reject) => {
    const id = ++requestNumber;
    requests.set(id, { resolve, reject, onProgress });
    worker.postMessage({ id, action, payload });
  });
}

const element = id => document.getElementById(id);
const source = element('source');
const output = element('output');
const direction = element('direction');
const mode = element('mode');
const clear = element('clear');
const copy = element('copy');
const query = element('search-query');
const category = element('search-category');
const searchResults = element('search-results');
const searchPages = element('search-pages');
const previousPage = element('previous-page');
const nextPage = element('next-page');
const offline = element('offline');
const numberFormat = new Intl.NumberFormat('ja');
const categoryLabels = {
  general: '一般辞書',
  conversation: '日常会話',
  greetings: '挨拶',
  reactions: 'リアクション',
  slang: 'ネットスラング',
  gaming: 'ゲーム',
  multiplayer: '通信・マルチプレイ',
  trading: '取引',
  villagers: '住民',
  npcs: 'NPC',
  items: 'アイテム',
  furniture: '家具',
  clothing: '衣服',
  facilities: '施設',
  events: 'イベント',
  terminology: '用語',
  tools: '道具',
  flowers: '花',
  fruit: '果物',
  fish: '魚',
  bugs: '虫',
  fossils: '化石',
  colors: '色',
  'media.anime': 'アニメ作品',
  'media.manga': '漫画作品',
  'media.light_novel': 'ライトノベル',
  'media.tokusatsu': '特撮作品',
  'media.character': '登場人物',
  'media.ability': '技・能力',
  'media.organization': '組織',
  'media.location': '地名',
  'media.setting': '舞台・地名',
  'media.terminology': '作品用語',
  'media.fandom': 'ファン用語',
  'domain.gaming': 'ゲーム作品',
  'domain.movies': '映画・テレビ',
  'domain.music': '音楽',
  'domain.geography': '地理',
  'domain.animals': '動物',
  'domain.plants': '植物',
  'domain.people': '人物',
  'domain.sports': 'スポーツ',
  'domain.brands': 'ブランド',
  'domain.food': '食べ物',
};
const languages = { ja: '日本語', en: 'English' };
let translateVersion = 0;
let searchVersion = 0;
let searchPage = 0;
let searchActive = false;
let timer;
let lastTranslation;

function setStatus(id, text, error = false) {
  const target = element(id);
  target.textContent = text;
  target.hidden = !text;
  target.classList.toggle('error', error);
}

function showTranslation(result) {
  output.replaceChildren();
  output.classList.toggle('empty', !result?.text);
  if (!result?.text) output.textContent = '翻訳結果';
  else {
    for (const segment of result.segments) {
      if (segment.translated || segment.separator) {
        output.append(document.createTextNode(segment.text));
        continue;
      }
      const span = document.createElement('span');
      span.className = 'unknown';
      span.textContent = segment.text;
      span.title = '未翻訳';
      output.append(span);
    }
  }
  const alternativeList = element('alternatives');
  alternativeList.replaceChildren();
  for (const alternative of (result?.alternatives ?? []).slice(0, 30)) {
    const item = document.createElement('li');
    item.textContent = alternative;
    alternativeList.append(item);
  }
  element('alternatives-section').hidden = !alternativeList.childElementCount;
  element('output-count').textContent = numberFormat.format([...(result?.text ?? '')].length) + ' 文字';
  copy.disabled = !result?.text;
  lastTranslation = result;
}

function translate() {
  clearTimeout(timer);
  const version = ++translateVersion;
  const text = source.value;
  element('source-count').textContent = numberFormat.format([...text].length) + ' 文字';
  setStatus('translation-status', '');
  clear.disabled = !text;
  if (!text) {
    showTranslation();
    return;
  }
  timer = setTimeout(async () => {
    try {
      const result = await request('translate', { text, direction: direction.value, mode: mode.value });
      if (version === translateVersion) {
        showTranslation(result);
        setStatus('translation-status', result.complete ? '' : '下線は未翻訳箇所です。');
      }
    } catch {
      if (version !== translateVersion) return;
      showTranslation({ text, alternatives: [], complete: false, segments: [{ text, translated: false }] });
      setStatus('translation-status', '必要な辞書を読み込めませんでした。', true);
    }
  }, 120);
}

function updateDirection() {
  const forward = direction.value === 'ja-en';
  source.lang = forward ? 'ja' : 'en';
  source.placeholder = forward ? 'チャットを入力' : 'Enter chat text';
  output.lang = forward ? 'en' : 'ja';
  element('source-language').textContent = languages[source.lang];
  element('target-language').textContent = languages[output.lang];
  query.lang = source.lang;
}

function categoryName(name) {
  if (Object.hasOwn(categoryLabels, name)) return categoryLabels[name];
  const [group, ...parts] = name.split('.');
  const suffix = parts.at(-1);
  if (group === 'acnl' && suffix) return 'ACNL・' + (categoryLabels[suffix] ?? suffix);
  return name;
}

function showRows(rows) {
  const fragment = document.createDocumentFragment();
  for (const row of rows) {
    const item = document.createElement('div');
    item.className = 'dictionary-entry';
    const sourceCell = document.createElement('strong');
    sourceCell.textContent = row.source;
    sourceCell.lang = source.lang;
    const target = document.createElement('span');
    target.lang = output.lang;
    target.textContent = row.text;
    const details = document.createElement('small');
    details.textContent = categoryName(row.category) + (row.flags?.includes('offensive') ? '・罵倒表現' : '');
    item.append(sourceCell, target, details);
    fragment.append(item);
  }
  searchResults.replaceChildren(fragment);
  searchResults.hidden = rows.length === 0;
}

async function search(page = 0) {
  const version = ++searchVersion;
  const text = query.value.trim();
  const selected = category.value;
  searchPages.hidden = true;
  searchActive = Boolean(text || selected);
  if (!searchActive) {
    showRows([]);
    setStatus('search-status', '検索語かカテゴリを指定してください。');
    return;
  }
  setStatus('search-status', '検索中…');
  try {
    const result = await request('search', { text, category: selected, direction: direction.value, mode: mode.value, page });
    if (version !== searchVersion) return;
    showRows(result.rows);
    setStatus('search-status', result.rows.length ? '' : '一致する語句がありません。');
    searchPages.hidden = result.pages < 2;
    searchPage = result.page;
    previousPage.disabled = result.page === 0;
    nextPage.disabled = result.page >= result.pages - 1;
    element('page-count').textContent = (result.page + 1) + ' / ' + result.pages;
  } catch {
    if (version !== searchVersion) return;
    showRows([]);
    setStatus('search-status', '必要な辞書を読み込めませんでした。', true);
  }
}

async function initialize() {
  try {
    const result = await request('initialize');
    const version = result.manifest.version ?? '不明';
    element('dictionary-status').textContent = '辞書 ' + version + '・' + numberFormat.format(result.stats.entries) + ' 件';
    if (Object.hasOwn(result.manifest.files, 'packs/grammar/rules.json')) mode.add(new Option('Literal', 'literal'));
    for (const [name, metadata] of Object.entries(result.categories).sort(([a], [b]) => categoryName(a).localeCompare(categoryName(b), 'ja'))) {
      const label = categoryName(name) + ' (' + numberFormat.format(metadata.count) + ')';
      category.add(new Option(label, name));
    }
    offline.hidden = !result.offline;
  } catch {
    element('dictionary-status').textContent = '辞書情報を読み込めませんでした。';
  }
}

source.addEventListener('input', translate);
clear.addEventListener('click', () => {
  source.value = '';
  source.focus();
  translate();
});
copy.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(lastTranslation.text);
    setStatus('translation-status', '翻訳結果をコピーしました。');
  } catch {
    setStatus('translation-status', 'コピーできませんでした。', true);
  }
});
direction.addEventListener('change', () => {
  updateDirection();
  translate();
  if (searchActive) search();
});
element('swap').addEventListener('click', () => {
  if (lastTranslation?.complete && lastTranslation.segments.map(segment => segment.source).join('') === source.value) {
    source.value = lastTranslation.text;
  }
  direction.value = direction.value === 'ja-en' ? 'en-ja' : 'ja-en';
  direction.dispatchEvent(new Event('change'));
});
mode.addEventListener('change', () => {
  translate();
  if (searchActive) search(searchPage);
});
element('search-form').addEventListener('submit', event => {
  event.preventDefault();
  search();
});
category.addEventListener('change', () => search());
previousPage.addEventListener('click', () => search(searchPage - 1));
nextPage.addEventListener('click', () => search(searchPage + 1));
offline.addEventListener('click', async () => {
  offline.disabled = true;
  try {
    await request('offline', {}, ({ done, total }) => {
      element('offline-status').textContent = '保存中 ' + done + ' / ' + total;
    });
    element('offline-status').textContent = 'オフライン用辞書を保存しました。';
  } catch {
    element('offline-status').textContent = '保存が中断されました。再試行できます。';
  } finally {
    offline.disabled = false;
  }
});

updateDirection();
initialize();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('./sw.mjs', { type: 'module' }).catch(() => {});
