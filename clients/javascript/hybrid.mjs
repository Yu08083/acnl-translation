const slotPattern = /\{([a-z][a-z0-9_]*)\}/g;
const maxInput = 256;
const maxCapture = 120;
const branchLimit = 200;
const questionEnd = /[?？][!?！？]*\s*$/u;
const politeQuestionEnd = /(?:ですか|ますか|ませんか|でしょうか|だろうか)\s*$/u;
const special = {
  weed_verb: { 抜く: 'Pull', 抜いた: 'Pulled', 抜いて: 'Pull' },
  laughter_ending: { 生えた: 'laughter', 生える: 'laughter' },
};

function pieces(pattern, normalize) {
  const tokens = [];
  const normalized = normalize(pattern, 'ja');
  let cursor = 0;
  for (const match of normalized.matchAll(slotPattern)) {
    if (match.index > cursor) tokens.push({ literal: normalized.slice(cursor, match.index) });
    tokens.push({ name: match[1] });
    cursor = match.index + match[0].length;
  }
  if (cursor < normalized.length) tokens.push({ literal: normalized.slice(cursor) });
  return tokens;
}

function* candidates(text, type, lexical, next) {
  if (lexical) {
    for (const key of lexical.keys()) {
      if (text.startsWith(key)) yield key;
    }
    return;
  }
  if (type === 'quantity_plural') {
    const number = text.match(/^[0-9]{1,9}/)?.[0];
    if (number && Number(number) >= 2) yield number;
    return;
  }
  if (!next) {
    if (text.length <= maxCapture) yield text;
    return;
  }
  const limit = Math.min(maxCapture, text.length - 1);
  for (let index = 1; index <= limit; index++) {
    if (!next.literal || text.startsWith(next.literal, index)) yield text.slice(0, index);
  }
}

function* matchTokens(tokens, text, types, classes, budget, index = 0, captures = {}) {
  if (budget.remaining-- <= 0) return;
  if (index === tokens.length) {
    if (!text) yield captures;
    return;
  }
  const token = tokens[index];
  if (token.literal) {
    if (text.startsWith(token.literal)) {
      yield* matchTokens(tokens, text.slice(token.literal.length), types, classes, budget, index + 1, captures);
    }
    return;
  }
  const type = types[token.name];
  for (const value of candidates(text, type, classes.get(type), tokens[index + 1])) {
    if (budget.remaining <= 0) return;
    if (!value.trim()) continue;
    yield* matchTokens(tokens, text.slice(value.length), types, classes, budget, index + 1, { ...captures, [token.name]: value });
  }
}

function render(pattern, values) {
  return pattern.replace(slotPattern, (_, key) => values[key] ?? '');
}

function optionsFor(rule, pattern, mode) {
  if (Object.hasOwn(rule.overrides ?? {}, pattern)) return [rule.overrides[pattern]];
  return [...new Set([rule.output[mode], rule.output.standard, ...Object.values(rule.output)].filter(Boolean))];
}

function grammaticalQuestion(text) {
  return questionEnd.test(text) || politeQuestionEnd.test(text);
}

export class HybridGrammar {
  constructor(data, normalize) {
    this.normalize = normalize;
    this.classes = new Map(Object.entries({ ...data.classes, ...special }).map(([name, forms]) => {
      const names = Object.entries(forms).map(([key, text]) => [normalize(key, 'ja'), text]);
      return [name, new Map(names.sort((a, b) => b[0].length - a[0].length))];
    }));
    this.rules = data.rules.map(rule => ({
      ...rule,
      compiled: rule.patterns.map(pattern => ({
        pattern, tokens: pieces(pattern, normalize), question: grammaticalQuestion(pattern),
      })),
    }));
    this.mixed = new Map(Object.entries(data.mixed ?? {}).map(([text, result]) => [normalize(text, 'ja'), result]));
  }

  async apply(input, direction, options, resolveSlot) {
    if (direction !== 'ja-en' || input.length > maxInput) return null;
    const key = this.normalize(input, 'ja');
    const asks = grammaticalQuestion(input);
    const mixed = this.mixed.get(key);
    if (mixed && !asks) return this.result(input, [mixed], options, { id: 'mixed.exact', role: 'mixed_language' });
    for (const rule of this.rules) {
      if (rule.direction && rule.direction !== direction) continue;
      if (rule.block?.some(tag => options.context.has(tag))) continue;
      for (const { pattern, tokens, question } of rule.compiled) {
        if (question !== asks) continue;
        for (const captures of matchTokens(tokens, key, rule.types, this.classes, { remaining: branchLimit })) {
          const fill = Object.create(null);
          for (const [name, value] of Object.entries(captures)) {
            const type = rule.types[name];
            const lexical = this.classes.get(type);
            fill[name] = lexical?.get(value);
            if (type === 'quantity_plural') fill[name] = value;
            if (type === 'camera' && options.mode === 'gaming' && value === '写真') fill[name] = 'a pic';
            if (!fill[name]) fill[name] = (await resolveSlot(value, type, direction, options))?.text;
            if (!fill[name]) break;
          }
          if (Object.keys(captures).some(name => !fill[name])) continue;
          const rendered = optionsFor(rule, pattern, options.mode).map(choice => render(choice, fill));
          const result = this.result(input, rendered, options, rule);
          if (result) return result;
        }
      }
    }
    return null;
  }

  result(input, candidates, options, rule) {
    const text = candidates.find(value => [...value].length <= options.limit);
    if (!text) return null;
    return {
      source: input, text, translated: true, method: 'grammar', id: rule.id,
      role: rule.role, lemma: rule.lemma, alternatives: candidates.filter(value => value !== text),
    };
  }
}

export const compositionInputLimit = 96;
const parseLimit = 128;
const lookupLimit = 6;
const futureTime = /^(?:tomorrow\b|the day after tomorrow\b|later\b|next\b)/i;
const firstWordAdverb = /^(?:already|still|just|probably|really|always|never)$/i;
const dynamicKinds = new Map([
  ['trade', ['item', 'food']], ['sendable', ['item']], ['pickable', ['item']],
  ['viewing', ['anime']], ['visible', ['resident', 'npc']], ['person', ['person', 'resident', 'npc', 'character']],
  ['fish', ['item']],
]);

function byLength(entries) {
  return [...entries].sort((a, b) => b[0].length - a[0].length);
}

function subjectFor(text, plural = false) {
  const lower = text.toLowerCase();
  const third = !plural && !['i', 'you', 'we', 'they'].includes(lower);
  return { text, third, be: lower === 'i' ? 'am' : third ? 'is' : 'are' };
}

function capitalized(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function colorNoun(text, color) {
  if (!color) return text;
  const article = text.match(/^(a|an|the|some)\s+/i);
  if (!article) return color + ' ' + text;
  const determiner = /^[a]n?$/i.test(article[1]) ? (/^[aeiou]/i.test(color) ? 'an' : 'a') : article[1];
  return [determiner, color, text.slice(article[0].length)].join(' ');
}

function describeNoun(noun, color, quantity) {
  if (!noun || typeof noun.text !== 'string') return null;
  if (!quantity) return { text: colorNoun(noun.text, color), lexical: true, plural: noun.subjectPlural === true };
  if (!noun.counters?.includes(quantity.counter)) return null;
  const plural = Number(quantity.number) > 1;
  const word = plural ? noun.plural : noun.singular ?? noun.text;
  if (!word || typeof word !== 'string') return null;
  return {
    text: [quantity.number, color, word.replace(/^(?:a|an|the|some)\s+/i, '')].filter(Boolean).join(' '),
    lexical: true,
    plural,
  };
}

function quantityAtStart(text, counters) {
  const number = text.match(/^(?:[1-9][0-9]{0,3})(?![0-9])/u)?.[0];
  if (!number) return null;
  const rest = text.slice(number.length);
  const counter = counters.find(value => rest.startsWith(value));
  return counter ? { number, counter, rest: rest.slice(counter.length) } : null;
}

function sameQuantity(a, b) {
  return !a || !b || (a.number === b.number && a.counter === b.counter);
}

function takeModifiers(text, classes, limit = 14) {
  const states = [{ rest: text }];
  for (let at = 0; at < states.length && states.length < limit; at++) {
    const state = states[at];
    for (const [kind, entries] of classes) {
      if (state[kind]) continue;
      for (const [source, value] of entries) {
        if (!state.rest.startsWith(source)) continue;
        let rest = state.rest.slice(source.length).trimStart();
        if (kind === 'subject') {
          if (!/^[はが]/u.test(rest)) continue;
          rest = rest.slice(1).trimStart();
        } else if (kind === 'time' && rest.startsWith('は')) {
          rest = rest.slice(1).trimStart();
        }
        states.push({ ...state, rest, [kind]: value });
        if (states.length >= limit) return states;
      }
    }
  }
  return states;
}

function* argumentSplits(text, argumentsList, counters, budget, slots = []) {
  if (budget.left-- <= 0) return;
  const pending = argumentsList.filter(({ index }) => !slots.some(slot => slot.index === index));
  if (!text) {
    if (!pending.some(argument => !argument.optional)) yield slots;
    return;
  }
  for (const entry of pending) {
    for (const marker of entry.particles ?? []) {
      let at = text.lastIndexOf(marker);
      while (at > 0 && budget.left > 0) {
        const noun = text.slice(0, at).trim();
        const tail = text.slice(at + marker.length).trim();
        if (noun) {
          const quantity = quantityAtStart(tail, counters);
          if (quantity) {
            yield* argumentSplits(quantity.rest.trim(), argumentsList, counters, budget,
              [...slots, { index: entry.index, entry, noun, quantity }]);
          }
          yield* argumentSplits(tail, argumentsList, counters, budget, [...slots, { index: entry.index, entry, noun }]);
        }
        at = text.lastIndexOf(marker, at - 1);
      }
    }
    if (entry.bare && !pending.some(value => value !== entry && !value.optional)) {
      yield* argumentSplits('', argumentsList, counters, budget, [...slots, { index: entry.index, entry, noun: text }]);
    }
  }
}

function finishClause(parts, time, question) {
  const text = [...parts, time].filter(Boolean).join(' ');
  return text ? capitalized(text) + (question ? '?' : '') : '';
}

function realizeVerb(predicate, aspect, modifiers, argumentsList, style, question) {
  const { base, past, participle, progressive, third } = predicate.english;
  if (!base) return '';
  const explicit = modifiers.subject ?? argumentsList.find(value => value.entry.asSubject)?.subject;
  const subject = explicit ?? subjectFor(question && aspect !== 'permission' ? 'you' : predicate.defaultSubject || 'I');
  const contracted = style !== 'formal' && style !== 'literal';
  const s = subject.text;
  const auxiliary = subject.third ? 'does' : 'do';
  const have = subject.third ? 'has' : 'have';
  const activeAdverb = firstWordAdverb.test(modifiers.adverb ?? '') ? modifiers.adverb : '';
  const endAdverb = activeAdverb ? '' : modifiers.adverb;
  const tail = argumentsList.filter(value => !value.entry.asSubject && !value.entry.suppress)
    .map(({ entry, text }) => [entry.prefix === 'to' && text === 'home' ? '' : entry.prefix, text].filter(Boolean).join(' '));
  const finish = (parts, form, asks = false) => finishClause([...parts, form, ...tail, endAdverb], modifiers.time, asks);
  const will = !question && futureTime.test(modifiers.time ?? '');
  const negative = (aux, marker) => contracted ? marker : aux + ' not';
  const was = subject.be === 'are' ? 'were' : 'was';
  if (predicate.progressiveState && ['progressive', 'past_progressive', 'perfect_negative', 'negative'].includes(aspect)) {
    const be = aspect === 'past_progressive' ? was : subject.be;
    const denied = aspect === 'perfect_negative' || aspect === 'negative';
    const state = predicate.progressiveState;
    if (question) return finish([be, s, denied ? 'not' : '', activeAdverb], state, true);
    const contractedBe = be === 'am' ? 'am not' : negative(be, be + "n't");
    return finish([s, denied ? contractedBe : be, activeAdverb], state);
  }
  if (predicate.progressiveResult && ['progressive', 'past_progressive'].includes(aspect)) {
    if (!participle) return '';
    const result = aspect === 'past_progressive' ? 'had' : have;
    return question ? finish([result, s, activeAdverb], participle, true)
      : finish([s, result, activeAdverb], participle);
  }
  switch (aspect) {
    case 'polite':
    case 'plain': {
      if (question) return finish([auxiliary, s, activeAdverb], base, true);
      if (will) {
        const canContract = contracted && ['I', 'you', 'he', 'she', 'we', 'they'].includes(s);
        return finish(canContract ? [s + "'ll", activeAdverb] : [s, 'will', activeAdverb], base);
      }
      return subject.third && !third ? '' : finish([s, activeAdverb], subject.third ? third : base);
    }
    case 'polite_past':
    case 'past':
      return question ? finish(['did', s, activeAdverb], base, true)
        : past ? finish([s, activeAdverb], past) : '';
    case 'negative':
      if (question && !explicit) return '';
      return question ? finish([auxiliary, s, 'not', activeAdverb], base, true)
        : will ? finish([s, negative('will', "won't"), activeAdverb], base)
          : finish([s, negative(auxiliary, subject.third ? "doesn't" : "don't"), activeAdverb], base);
    case 'past_negative':
      return question ? finish(['did', s, 'not', activeAdverb], base, true)
        : finish([s, negative('did', "didn't"), activeAdverb], base);
    case 'progressive': {
      if (predicate.progressiveAsPlain) {
        return question ? finish([auxiliary, s, activeAdverb], base, true)
          : subject.third && !third ? '' : finish([s, activeAdverb], subject.third ? third : base);
      }
      if (!progressive) return '';
      return question ? finish([subject.be, s, activeAdverb], progressive, true)
        : finish([s, subject.be, activeAdverb], progressive);
    }
    case 'past_progressive': {
      if (predicate.progressiveAsPlain) {
        return question ? finish(['did', s, activeAdverb], base, true)
          : past ? finish([s, activeAdverb], past) : '';
      }
      if (!progressive) return '';
      return question ? finish([was, s, activeAdverb], progressive, true)
        : finish([s, was, activeAdverb], progressive);
    }
    case 'perfect_negative':
      if (!participle) return '';
      return question ? finish([have, s, 'not', activeAdverb], participle, true)
        : finish([s, negative(have, subject.third ? "hasn't" : "haven't"), activeAdverb], participle);
    case 'potential':
      return question ? finish(['can', s, activeAdverb], base, true) : finish([s, 'can', activeAdverb], base);
    case 'potential_negative':
      return question ? finish(['can', s, 'not', activeAdverb], base, true)
        : finish([s, contracted ? "can't" : 'cannot', activeAdverb], base);
    case 'potential_past_negative':
      return question ? finish(['could', s, 'not', activeAdverb], base, true)
        : finish([s, negative('could', "couldn't"), activeAdverb], base);
    case 'want':
      return question ? finish([auxiliary, s, activeAdverb, 'want to'], base, true)
        : finish([s, activeAdverb, subject.third ? 'wants to' : 'want to'], base);
    case 'volitional':
      if (question || (explicit && !['i', 'we'].includes(explicit.text.toLowerCase()))) return '';
      if (explicit?.text === 'I') return finish([contracted ? "I'll" : 'I will', activeAdverb], base);
      return finish(["let's", activeAdverb], base);
    case 'never':
      if (!participle) return '';
      return question ? finish([have, s, activeAdverb], participle, true)
        : finish([s, have, 'never', activeAdverb], participle);
    case 'just':
      if (!predicate.justAsRecent) return '';
      return question ? finish(['did', s, 'just', activeAdverb], base, true)
        : past ? finish([s, 'just', activeAdverb], past) : '';
    case 'unnecessary': {
      if (question) {
        const person = explicit ?? subjectFor('I');
        const deny = negative(person.third ? 'does' : 'do', person.third ? "doesn't" : "don't");
        return finish(['is it okay if', person.text, deny, activeAdverb], base, true);
      }
      return finish([s, negative(auxiliary, subject.third ? "doesn't" : "don't"), activeAdverb, 'have to'], base);
    }
    case 'obligation':
      return question ? finish([auxiliary, s, activeAdverb, 'have to'], base, true)
        : finish([s, activeAdverb, subject.third ? 'has to' : 'have to'], base);
    case 'request':
    case 'polite_request':
      if (explicit && explicit.text.toLowerCase() !== 'you') return '';
      return question ? finish(['could you', activeAdverb], base, true) : finish(['please', activeAdverb], base);
    case 'permission':
      return finish(['can', explicit?.text ?? 'I', activeAdverb], base, true);
    case 'prohibition':
      return question || (explicit && explicit.text.toLowerCase() !== 'you')
        ? '' : finish([negative('do', "don't"), activeAdverb], base);
    default:
      return '';
  }
}

export class ChatComposition {
  constructor(data, normalize) {
    if (data.version !== 1) throw new Error('Unsupported composition data');
    this.normalize = normalize;
    this.forms = byLength(Object.entries(data.forms).filter(([key]) => key));
    this.predicates = new Map(Object.entries(data.predicates).map(([key, predicate]) => [key, {
      ...predicate,
      arguments: (predicate.arguments ?? []).map((argument, index) => ({ ...argument, index })),
    }]));
    this.nouns = new Map(Object.entries(data.nouns).map(([kind, words]) => [kind, new Map(Object.entries(words))]));
    const nounPairs = [...this.nouns.values()].flatMap(words => [...words.entries()]);
    const subjects = new Map(nounPairs.filter(([, noun]) => noun.subject && noun.text)
      .map(([key, noun]) => [key, subjectFor(noun.text, noun.subjectPlural === true)]));
    for (const [key, value] of Object.entries(data.subjects ?? {})) {
      subjects.set(key, { ...subjectFor(value.text), ...value });
    }
    this.modifiers = [
      ['subject', byLength(subjects)],
      ['time', byLength(Object.entries(data.times ?? {}))],
      ['adverb', byLength(Object.entries(data.adverbs ?? {}))],
    ];
    this.colors = byLength(Object.entries(data.colors ?? {}));
    const counters = new Set(nounPairs.flatMap(([, noun]) => noun.counters ?? []));
    this.counters = [...counters].sort((a, b) => b.length - a.length);
  }

  lexicalNoun(value, kind, detachedQuantity) {
    const words = this.nouns.get(kind);
    if (!words) return null;
    const direct = describeNoun(words.get(value), '', detachedQuantity);
    if (direct) return direct;
    const start = quantityAtStart(value, this.counters);
    if (start?.rest.startsWith('の') && sameQuantity(start, detachedQuantity)) {
      const prefixed = this.namedNoun(start.rest.slice(1), words, start);
      if (prefixed) return prefixed;
    }
    return this.namedNoun(value, words, detachedQuantity);
  }

  namedNoun(value, words, quantity) {
    const colors = this.colors.filter(([source]) => value.startsWith(source));
    for (const [prefix, color] of [...colors, ['', '']]) {
      const plain = value.slice(prefix.length);
      const noun = describeNoun(words.get(plain), color, quantity);
      if (noun) return noun;
      for (const [key, word] of words) {
        if (!plain.startsWith(key)) continue;
        const quantityAfter = quantityAtStart(plain.slice(key.length), this.counters);
        if (!quantityAfter || quantityAfter.rest || !sameQuantity(quantity, quantityAfter)) continue;
        const counted = describeNoun(word, color, quantityAfter);
        if (counted) return counted;
      }
    }
    return null;
  }

  async resolveArgument(slot, direction, options, resolveSlot, dynamic) {
    const lexical = this.lexicalNoun(slot.noun, slot.entry.kind, slot.quantity);
    if (lexical) return lexical;
    if (slot.quantity) return null;
    const senses = new Map();
    for (const kind of dynamicKinds.get(slot.entry.kind) ?? [slot.entry.kind]) {
      const key = JSON.stringify([kind, slot.noun, [...options.context].sort()]);
      if (!dynamic.has(key) && dynamic.size < lookupLimit) {
        dynamic.set(key, await resolveSlot(slot.noun, kind, direction, options).catch(() => null));
      }
      const match = dynamic.get(key);
      if (!match?.text) continue;
      if (slot.entry.kind === 'fish' && !/^acnl\.fish(?:[.]|$)/.test(match.row?.category ?? '')) continue;
      const text = [match.forms?.article, match.text].filter(Boolean).join(' ');
      senses.set(text.normalize('NFKC').toLowerCase(), { text, lexical: false });
    }
    return senses.size === 1 ? senses.values().next().value : null;
  }

  async apply(input, direction, options, resolveSlot) {
    if (direction !== 'ja-en' || input.length > compositionInputLimit) return null;
    const normalized = this.normalize(input, 'ja');
    const asks = questionEnd.test(input);
    const budget = { left: parseLimit };
    const dynamic = new Map();
    let bestScore = -1;
    const best = new Map();
    for (const [suffix, descriptions] of this.forms) {
      if (!normalized.endsWith(suffix) || budget.left <= 0) continue;
      const body = normalized.slice(0, -suffix.length).trim();
      const modifiers = takeModifiers(body, this.modifiers);
      for (const description of descriptions) {
        const predicate = this.predicates.get(description.id);
        if (!predicate || (options.category && options.category !== predicate.category)) continue;
        const question = asks || description.question === true;
        const aspect = predicate.aspectOverride?.[description.aspect] ?? description.aspect;
        if (question && predicate.statementOnly) continue;
        const tags = predicate.context ?? [];
        const tagged = new Set([...options.context, ...tags]);
        const affinity = tags.filter(tag => options.context.has(tag)).length;
        for (const state of modifiers) {
          for (const slots of argumentSplits(state.rest, predicate.arguments, this.counters, budget)) {
            const resolved = [];
            for (const slot of slots) {
              const value = await this.resolveArgument(slot, direction, { ...options, context: tagged }, resolveSlot, dynamic);
              if (!value) break;
              resolved.push({ ...slot, ...value, subject: subjectFor(value.text, value.plural) });
            }
            if (resolved.length !== slots.length || (state.subject && resolved.some(value => value.entry.asSubject))) continue;
            resolved.sort((a, b) => (a.entry.order ?? a.index) - (b.entry.order ?? b.index));
            const variants = [...new Set([options.mode, 'gaming', 'formal'].map(mode =>
              realizeVerb(predicate, aspect, state, resolved, mode, question)).filter(Boolean))];
            const text = variants.find(value => [...value].length <= options.limit);
            if (!text) continue;
            const lexical = resolved.filter(value => value.lexical).length;
            const score = affinity * 16 + suffix.length * 8 + lexical * 3 + Object.keys(state).length - 1;
            if (score < bestScore) continue;
            if (score > bestScore) best.clear();
            bestScore = score;
            best.set(text, { text, description, aspect, predicate, alternatives: variants.filter(value => value !== text) });
          }
        }
      }
    }
    if (best.size !== 1) return null;
    const { text, description, aspect, predicate, alternatives } = best.values().next().value;
    return { source: input, text, translated: true, method: 'composition', id: description.id,
      aspect, role: predicate.role, alternatives };
  }
}

const englishContractions = new Map(Object.entries({
  "don't": 'do not', "doesn't": 'does not', "didn't": 'did not', "can't": 'can not', cannot: 'can not',
  "couldn't": 'could not', "won't": 'will not', "isn't": 'is not', "aren't": 'are not',
  "i'm": 'i am', "you're": 'you are', "they're": 'they are', "we're": 'we are', "he's": 'he is', "she's": 'she is',
  "i'll": 'i will', "you'll": 'you will', "we'll": 'we will', "they'll": 'they will',
}));
const englishSubjects = new Map(Object.entries({
  i: '', you: 'そっちは', we: '私たちは', they: 'あの人たちは', he: '彼は', she: '彼女は',
}));
const englishObjects = new Map(Object.entries({ me: '私', you: 'あなた', us: '私たち', him: '彼', her: '彼女' }));
const englishPointers = new Map(Object.entries({ it: 'それ', this: 'これ', that: 'それ', them: 'それら', these: 'これら', those: 'それら' }));
const englishDemonstratives = new Map(Object.entries({ this: 'この', that: 'その', these: 'この', those: 'その' }));
const englishAuxiliaries = new Set('do does did can could will would may am is are was were'.split(' '));
const englishBe = new Set(['am', 'is', 'are', 'was', 'were']);
const englishTimes = new Map(Object.entries({ now: '今', tomorrow: '明日', later: 'あとで', today: '今日', yesterday: '昨日', tonight: '今夜' }));
const placeParticles = new Map(Object.entries({ at: 'で', in: 'で', on: 'に', from: 'から', by: 'の近くで', to: 'に' }));
const recipientParticles = new Map(Object.entries({ to: 'に', with: 'と', for: 'を' }));
const japaneseGodan = new Map(Object.entries({
  う: ['わ', 'い', 'お', 'って'], く: ['か', 'き', 'こ', 'いて'], ぐ: ['が', 'ぎ', 'ご', 'いで'],
  す: ['さ', 'し', 'そ', 'して'], つ: ['た', 'ち', 'と', 'って'], ぬ: ['な', 'に', 'の', 'んで'],
  ぶ: ['ば', 'び', 'ぼ', 'んで'], む: ['ま', 'み', 'も', 'んで'], る: ['ら', 'り', 'ろ', 'って'],
}));

function jaVerb(lemma, kind) {
  if (kind === 'godan') {
    const endings = japaneseGodan.get(lemma.slice(-1));
    if (!endings) return null;
    const stem = lemma.slice(0, -1);
    return [stem + endings[0], stem + endings[1], stem + endings[2] + 'う',
      stem + (/(?:行く|いく)$/.test(lemma) ? 'って' : endings[3])];
  }
  if (kind === 'ichidan' && lemma.endsWith('る')) {
    const stem = lemma.slice(0, -1);
    return [stem, stem, stem + 'よう', stem + 'て'];
  }
  if (kind === 'suru' && lemma.endsWith('する')) {
    const stem = lemma.slice(0, -2);
    return [stem + 'し', stem + 'し', stem + 'しよう', stem + 'して'];
  }
  if (kind === 'kuru' && lemma.endsWith('来る')) {
    const stem = lemma.slice(0, -1);
    return [stem, stem, stem + 'よう', stem + 'て'];
  }
  if (kind === 'kuru' && lemma.endsWith('くる')) {
    const stem = lemma.slice(0, -2);
    return [stem + 'こ', stem + 'き', stem + 'こよう', stem + 'きて'];
  }
  return null;
}

function englishClause(words, question) {
  let subject = '';
  let auxiliary = '';
  let mood = '';
  let negative = false;
  let time = '';
  if (words[0] === 'please') words.shift();
  if (words.at(-1) === 'please') words.pop();
  if (words.length > 1 && englishTimes.has(words[0])) time = englishTimes.get(words.shift());
  if (!time && words.length > 1 && englishTimes.has(words.at(-1))) time = englishTimes.get(words.pop());
  if (words[0] === "let's") {
    words.shift();
    mood = 'proposal';
  } else if (words[0] === 'do' && words[1] === 'not') {
    words.splice(0, 2);
    mood = 'imperative';
    negative = true;
  } else if (englishAuxiliaries.has(words[0])) {
    auxiliary = words.shift();
    if (words[0] === 'not') return null;
    if (!englishSubjects.has(words[0])) return null;
    subject = words.shift();
    if (['can', 'could', 'would', 'will'].includes(auxiliary) && subject === 'you') mood = 'request';
    else if (['can', 'could', 'may'].includes(auxiliary) && ['i', 'we'].includes(subject)) mood = 'permission';
    else mood = 'question';
  } else {
    if (englishSubjects.has(words[0])) subject = words.shift();
    if (subject && englishAuxiliaries.has(words[0])) auxiliary = words.shift();
    if (['can', 'could', 'would', 'may'].includes(auxiliary)) return null;
    mood = subject ? (question ? 'question' : 'statement') : (question ? 'request' : 'imperative');
  }
  if (words[0] === 'not') {
    if (negative || (!auxiliary && mood !== 'proposal')) return null;
    words.shift();
    negative = true;
  }
  const head = words.shift();
  return head ? { head, tail: words, subject, auxiliary, mood, negative, time } : null;
}

function realizeEnglishFrame(frame, clause, form, noun, extra, mode) {
  const towards = frame.towards && ['me', 'us'].includes(noun?.pronoun);
  const goOver = frame.id === 'come.over' && clause.subject === 'i';
  const lemma = towards ? frame.towards : goOver ? '遊びに行く' : frame.jp;
  const verb = jaVerb(lemma, towards ? 'kuru' : goOver ? 'godan' : frame.kind);
  if (!verb) return '';
  const [negative, polite, volitional, te] = verb;
  const past = te.slice(0, -1) + (te.endsWith('で') ? 'だ' : 'た');
  const formal = mode === 'formal';
  const positive = clause.negative ? negative + 'ないで' : te;
  const subject = ['statement', 'question'].includes(clause.mood) ? englishSubjects.get(clause.subject) ?? '' : '';
  const omitObject = ['pick.ride', 'drop.ride'].includes(frame.id) && ['me', 'you', 'us'].includes(noun?.pronoun);
  const object = noun && !omitObject ? noun.text + (frame.case ?? 'を') : '';
  const start = subject + clause.time + extra + object;
  if (clause.mood === 'request') return start + positive + (formal ? 'いただけますか？' : 'くれる？');
  if (clause.mood === 'permission') return start + (clause.negative ? negative + 'なくて' : te) + (formal ? 'もよろしいですか？' : 'もいい？');
  if (clause.mood === 'imperative') return start + positive + (formal ? 'ください' : '');
  if (clause.mood === 'proposal') return clause.negative ? '' : start + (formal ? polite + 'ましょう' : volitional);
  const progression = englishBe.has(clause.auxiliary);
  const earlier = ['did', 'was', 'were'].includes(clause.auxiliary) || form === 'past';
  let ending;
  if (progression) {
    if (formal) ending = te + 'い' + (earlier ? (clause.negative ? 'ませんでした' : 'ました') : (clause.negative ? 'ません' : 'ます'));
    else ending = te + (earlier ? (clause.negative ? 'いなかった' : 'いた') : (clause.negative ? 'いない' : 'いる'));
  } else if (formal) {
    ending = polite + (earlier ? (clause.negative ? 'ませんでした' : 'ました') : (clause.negative ? 'ません' : 'ます'));
  } else {
    ending = clause.negative ? negative + (earlier ? 'なかった' : 'ない') : earlier ? past : lemma;
  }
  const question = clause.mood === 'question' ? (formal ? 'か？' : '？') : '';
  return start + ending + question;
}

export class EnglishChatComposition {
  constructor(data, normalize) {
    this.normalize = normalize;
    this.lexicon = new Map(Object.entries(data.nouns).map(([role, entries]) => [role,
      new Map(entries.flatMap(([aliases, text, counter]) => aliases.map(alias => [alias, { text, counter }])))]));
    this.contexts = new Map(Object.entries(data.referenceContexts));
    this.frames = new Map();
    for (const frame of data.frames) {
      if (!this.frames.has(frame.head)) this.frames.set(frame.head, []);
      this.frames.get(frame.head).push(frame);
    }
    this.heads = new Map();
    for (const [head, [third, past, progressive]] of Object.entries(data.verbs)) {
      for (const [word, form] of [[head, 'base'], [third, 'third'], [past, 'past'], [progressive, 'progressive']]) {
        if (!this.heads.has(word)) this.heads.set(word, []);
        this.heads.get(word).push([head, form]);
      }
    }
  }

  noun(words, role, context) {
    const key = words.join(' ');
    if (role === 'person' && englishObjects.has(key)) return { text: englishObjects.get(key), pronoun: key };
    if (englishPointers.has(key) && this.contexts.get(role)?.some(tag => context.has(tag))) {
      return { text: englishPointers.get(key), pronoun: key };
    }
    let demonstrative = '';
    if (words.length > 1 && ['a', 'an', 'the', 'some', 'any', 'this', 'that', 'these', 'those'].includes(words[0])) {
      demonstrative = englishDemonstratives.get(words[0]) ?? '';
      words = words.slice(1);
    }
    const amount = words.length > 1 && /^[1-9][0-9]{0,7}$/.test(words[0]) ? words[0] : '';
    const noun = this.lexicon.get(role)?.get((amount ? words.slice(1) : words).join(' '));
    if (!noun || (amount && !noun.counter)) return null;
    if (!amount) return { text: demonstrative + noun.text };
    const counted = noun.counter === 'currency' ? amount + noun.text : noun.text + amount + noun.counter;
    return { text: demonstrative + counted };
  }

  complements(frame, words, context) {
    if (!words.length) return frame.placeRequired ? null : '';
    const marker = words[0];
    const place = frame.place?.split('|').includes(marker);
    const membership = [
      [place, 'place', frame.placeCase ?? placeParticles.get(marker)],
      [marker === frame.recipient, 'person', recipientParticles.get(marker)],
      [marker === frame.exchange, 'item', 'と'],
      [marker === frame.price, 'price', 'で'],
    ];
    const values = new Set();
    for (const [enabled, role, particle] of membership) {
      if (!enabled || !particle) continue;
      const noun = this.noun(words.slice(1), role, context);
      if (frame.id === 'give.item' && ['me', 'us'].includes(noun?.pronoun)) continue;
      if (noun) values.add(noun.text + particle);
    }
    return values.size === 1 ? values.values().next().value : null;
  }

  *arguments(frame, tail, context) {
    const roles = frame.object?.split('|') ?? [];
    const separators = frame.particle
      ? tail.flatMap((word, index) => word === frame.particle && (index === 0 || frame.separable !== false) ? [index] : [])
      : [-1];
    for (const index of separators) {
      const separated = index > 0 ? tail.slice(0, index) : null;
      const rest = tail.slice(index + 1);
      if (!roles.length && !separated) {
        const extra = this.complements(frame, rest, context);
        if (extra !== null) yield [null, extra];
      }
      const cuts = separated ? [[separated, rest]] : rest.slice(0, 9).map((_, at) => [rest.slice(0, at + 1), rest.slice(at + 1)]);
      for (const [words, complement] of cuts) {
        const extra = this.complements(frame, complement, context);
        if (extra === null) continue;
        for (const role of roles) {
          const noun = this.noun(words, role, context);
          if (noun) yield [noun, extra];
        }
      }
    }
  }

  apply(input, direction, options) {
    if (direction !== 'en-ja' || options.category || input.length > 160) return null;
    const key = this.normalize(input.replace(/,\s*please(?=[.!?]*$)/i, ' please'), 'en');
    if (!/^[\p{L}\p{N}'\- ]+$/u.test(key)) return null;
    const words = key.split(' ').flatMap(word => (englishContractions.get(word) ?? word).split(' '));
    if (words.length > 24) return null;
    const clause = englishClause(words, questionEnd.test(input));
    if (!clause) return null;
    const outcomes = new Map();
    let unresolvedFrame = false;
    for (const [head, form] of this.heads.get(clause.head) ?? []) {
      if (clause.auxiliary && (englishBe.has(clause.auxiliary) ? form !== 'progressive' : form !== 'base')) continue;
      if (!clause.auxiliary && !clause.subject && form !== 'base') continue;
      if (!clause.auxiliary && form === 'progressive') continue;
      if (form === 'third' && !['he', 'she'].includes(clause.subject)) continue;
      for (const frame of this.frames.get(head) ?? []) {
        if (frame.particle && clause.tail.includes(frame.particle)) unresolvedFrame = true;
        for (const [noun, extra] of this.arguments(frame, clause.tail, options.context)) {
          const text = realizeEnglishFrame(frame, clause, form, noun, extra, options.mode);
          if (text && [...text].length <= options.limit) outcomes.set(text, frame.id);
        }
      }
    }
    if (outcomes.size !== 1) {
      if (!unresolvedFrame && !outcomes.size) return null;
      return { source: input, text: input, translated: false,
        reason: outcomes.size ? 'ambiguous' : 'unregistered', alternatives: [...outcomes.keys()] };
    }
    const [text, id] = outcomes.entries().next().value;
    return { source: input, text, translated: true, method: 'composition', id, role: clause.mood, alternatives: [] };
  }
}
