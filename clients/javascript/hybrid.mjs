const slotPattern = /\{([a-z][a-z0-9_]*)\}/g;
const maxInput = 256;
const maxCapture = 120;
const branchLimit = 200;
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

export class HybridGrammar {
  constructor(data, normalize) {
    this.normalize = normalize;
    this.classes = new Map(Object.entries({ ...data.classes, ...special }).map(([name, forms]) => {
      const names = Object.entries(forms).map(([key, text]) => [normalize(key, 'ja'), text]);
      return [name, new Map(names.sort((a, b) => b[0].length - a[0].length))];
    }));
    this.rules = data.rules.map(rule => ({
      ...rule,
      compiled: rule.patterns.map(pattern => ({ pattern, tokens: pieces(pattern, normalize) })),
    }));
    this.mixed = new Map(Object.entries(data.mixed ?? {}).map(([text, result]) => [normalize(text, 'ja'), result]));
  }

  async apply(input, direction, options, resolveSlot) {
    if (direction !== 'ja-en' || input.length > maxInput) return null;
    const key = this.normalize(input, 'ja');
    const mixed = this.mixed.get(key);
    if (mixed) return this.result(input, [mixed], options, { id: 'mixed.exact', role: 'mixed_language' });
    for (const rule of this.rules) {
      if (rule.direction && rule.direction !== direction) continue;
      if (rule.block?.some(tag => options.context.has(tag))) continue;
      for (const { pattern, tokens } of rule.compiled) {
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
