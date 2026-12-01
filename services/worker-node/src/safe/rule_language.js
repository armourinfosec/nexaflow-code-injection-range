'use strict';
/**
 * NexaFlow rule language: a small, allow-listed subset of JavaScript expression syntax.
 *
 * Rules are tokenised, parsed into a syntax tree and interpreted here. Nothing is ever compiled or
 * executed as JavaScript: there is no access to globals, prototypes, constructors or functions other
 * than the ones listed in the options. Every value the interpreter handles is a primitive.
 *
 *   value.length === 22 && value.startsWith('GB')
 *   record.country !== 'GB' || matches(value, 'POSTCODE_UK')
 */

class RuleLanguageError extends Error {
  constructor(message, line) {
    super(message);
    this.name = 'RuleLanguageError';
    this.line = line || null;
  }
}

const PUNCTUATION = ['===', '!==', '==', '!=', '<=', '>=', '&&', '||', '<', '>', '!', '+', '-', '(', ')', '.', ','];
const STATEMENT_PUNCTUATION = ['{', '}', ';'];
const IDENT = /^[A-Za-z_][A-Za-z0-9_]*/;
const NUMBER = /^(?:\d+(?:\.\d+)?|\.\d+)/;
const FORBIDDEN_NAMES = new Set(['__proto__', 'prototype', 'constructor']);
const STRING_ESCAPES = { n: '\n', t: '\t', r: '\r', '\\': '\\', "'": "'", '"': '"', '`': '`', $: '$' };

function readQuoted(src, start, quote, line) {
  let i = start + 1;
  let out = '';
  while (i < src.length) {
    const ch = src[i];
    if (ch === quote) return { value: out, end: i + 1 };
    if (ch === '\n') break;
    if (ch === '\\') {
      const next = src[i + 1];
      if (!(next in STRING_ESCAPES)) throw new RuleLanguageError('unsupported escape', line);
      out += STRING_ESCAPES[next];
      i += 2;
      continue;
    }
    out += ch;
    i += 1;
  }
  throw new RuleLanguageError('unterminated string', line);
}

/** Template literal: plain text and `${record.field}` placeholders only. */
function readTemplate(src, start, line) {
  let i = start + 1;
  const parts = [];
  let text = '';
  let lines = 0;
  while (i < src.length) {
    const ch = src[i];
    if (ch === '`') {
      if (text) parts.push({ text });
      return { parts, end: i + 1, lines };
    }
    if (ch === '\\') {
      const next = src[i + 1];
      if (!(next in STRING_ESCAPES)) throw new RuleLanguageError('unsupported escape', line);
      text += STRING_ESCAPES[next];
      i += 2;
      continue;
    }
    if (ch === '$' && src[i + 1] === '{') {
      const close = src.indexOf('}', i + 2);
      if (close === -1) throw new RuleLanguageError('unterminated placeholder', line);
      const m = /^\s*record\.([A-Za-z_][A-Za-z0-9_]*)\s*$/.exec(src.slice(i + 2, close));
      if (!m || FORBIDDEN_NAMES.has(m[1]) || m[1].startsWith('__')) {
        throw new RuleLanguageError('unsupported placeholder', line);
      }
      if (text) parts.push({ text });
      text = '';
      parts.push({ field: m[1] });
      i = close + 1;
      continue;
    }
    if (ch === '\n') lines += 1;
    text += ch;
    i += 1;
  }
  throw new RuleLanguageError('unterminated template', line);
}

/**
 * Split source text into tokens. With `statements` the tokenizer also accepts braces, semicolons,
 * template literals, `//` comments and reports newlines (statement separators).
 */
function tokenize(src, { statements = false } = {}) {
  const tokens = [];
  const punct = statements ? [...PUNCTUATION, ...STATEMENT_PUNCTUATION] : PUNCTUATION;
  let i = 0;
  let line = 1;
  while (i < src.length) {
    const ch = src[i];
    if (ch === '\n') {
      if (statements) tokens.push({ type: 'nl', line });
      line += 1;
      i += 1;
      continue;
    }
    if (ch === ' ' || ch === '\t' || ch === '\r') {
      i += 1;
      continue;
    }
    if (statements && ch === '/' && src[i + 1] === '/') {
      while (i < src.length && src[i] !== '\n') i += 1;
      continue;
    }
    const rest = src.slice(i);
    let m = NUMBER.exec(rest);
    if (m) {
      tokens.push({ type: 'num', value: Number(m[0]), line });
      i += m[0].length;
      continue;
    }
    m = IDENT.exec(rest);
    if (m) {
      tokens.push({ type: 'ident', value: m[0], line });
      i += m[0].length;
      continue;
    }
    if (ch === "'" || ch === '"') {
      const { value, end } = readQuoted(src, i, ch, line);
      tokens.push({ type: 'str', value, line });
      i = end;
      continue;
    }
    if (statements && ch === '`') {
      const { parts, end, lines } = readTemplate(src, i, line);
      tokens.push({ type: 'tpl', parts, line });
      line += lines;
      i = end;
      continue;
    }
    const p = punct.find((op) => src.startsWith(op, i));
    if (!p) throw new RuleLanguageError(`unexpected character '${ch}'`, line);
    tokens.push({ type: 'punct', value: p, line });
    i += p.length;
  }
  tokens.push({ type: 'eof', line });
  return tokens;
}

class TokenStream {
  constructor(tokens) {
    this.tokens = tokens;
    this.pos = 0;
    this.skipNewlines = false;
  }

  peek() {
    let p = this.pos;
    while (this.skipNewlines && this.tokens[p].type === 'nl') p += 1;
    return this.tokens[p];
  }

  next() {
    while (this.skipNewlines && this.tokens[this.pos].type === 'nl') this.pos += 1;
    const tok = this.tokens[this.pos];
    if (tok.type !== 'eof') this.pos += 1;
    return tok;
  }

  isPunct(value) {
    const tok = this.peek();
    return tok.type === 'punct' && tok.value === value;
  }

  expectPunct(value) {
    const tok = this.next();
    if (tok.type !== 'punct' || tok.value !== value) throw new RuleLanguageError(`expected '${value}'`, tok.line);
    return tok;
  }
}

const BINARY_PRECEDENCE = {
  '||': 1,
  '&&': 2,
  '===': 3, '!==': 3, '==': 3, '!=': 3,
  '<': 4, '<=': 4, '>': 4, '>=': 4,
  '+': 5, '-': 5,
};
const UNARY_PRECEDENCE = 6;
const MAX_NODES = 200;
const MAX_DEPTH = 40;

/**
 * Pratt parser for one expression.
 *   options.roots      names that may start a path: 'value', 'record'
 *   options.functions  callable names: 'Number', 'matches'
 *   options.methods    string methods: 'startsWith', 'trim', ...
 *   options.length     whether `.length` is allowed
 */
class ExpressionParser {
  constructor(stream, options) {
    this.s = stream;
    this.roots = new Set(options.roots || []);
    this.functions = new Set(options.functions || []);
    this.methods = new Set(options.methods || []);
    this.allowLength = options.length !== false;
    this.nodes = 0;
    this.depth = 0;
  }

  node(n, line) {
    this.nodes += 1;
    if (this.nodes > MAX_NODES) throw new RuleLanguageError('expression too complex', line);
    return n;
  }

  parse(minPrecedence = 0) {
    this.depth += 1;
    if (this.depth > MAX_DEPTH) throw new RuleLanguageError('expression too deeply nested', this.s.peek().line);
    let left = this.postfix(this.prefix());
    for (;;) {
      const tok = this.s.peek();
      const prec = tok.type === 'punct' ? BINARY_PRECEDENCE[tok.value] : undefined;
      if (prec === undefined || prec <= minPrecedence) break;
      this.s.next();
      const right = this.parse(prec);
      left = this.node({ type: 'binary', op: tok.value, left, right }, tok.line);
    }
    this.depth -= 1;
    return left;
  }

  prefix() {
    const tok = this.s.next();
    switch (tok.type) {
      case 'num':
        return this.node({ type: 'literal', value: tok.value }, tok.line);
      case 'str':
        return this.node({ type: 'literal', value: tok.value }, tok.line);
      case 'ident':
        return this.identifier(tok);
      case 'punct':
        if (tok.value === '!') return this.node({ type: 'not', expr: this.parse(UNARY_PRECEDENCE) }, tok.line);
        if (tok.value === '-') return this.node({ type: 'neg', expr: this.parse(UNARY_PRECEDENCE) }, tok.line);
        if (tok.value === '(') {
          const inner = this.parse(0);
          this.s.expectPunct(')');
          return inner;
        }
        break;
      default:
        break;
    }
    throw new RuleLanguageError('unexpected token', tok.line);
  }

  identifier(tok) {
    const name = tok.value;
    if (name === 'true' || name === 'false') return this.node({ type: 'literal', value: name === 'true' }, tok.line);
    if (name === 'null') return this.node({ type: 'literal', value: null }, tok.line);
    if (name === 'record' && this.roots.has('record')) {
      // `record` is only ever used to read one of its fields.
      this.s.expectPunct('.');
      const field = this.s.next();
      if (field.type !== 'ident' || FORBIDDEN_NAMES.has(field.value) || field.value.startsWith('__')) {
        throw new RuleLanguageError('unsupported field', field.line);
      }
      return this.node({ type: 'field', name: field.value }, tok.line);
    }
    if (this.roots.has(name)) return this.node({ type: 'root', name }, tok.line);
    if (this.functions.has(name)) {
      return this.node({ type: 'call', name, args: this.args() }, tok.line);
    }
    throw new RuleLanguageError(`unknown name '${name}'`, tok.line);
  }

  args() {
    this.s.expectPunct('(');
    const list = [];
    if (!this.s.isPunct(')')) {
      for (;;) {
        list.push(this.parse(0));
        if (this.s.isPunct(',')) {
          this.s.next();
          continue;
        }
        break;
      }
    }
    this.s.expectPunct(')');
    return list;
  }

  postfix(target) {
    let node = target;
    while (this.s.isPunct('.')) {
      const dot = this.s.next();
      const name = this.s.next();
      if (name.type !== 'ident') throw new RuleLanguageError('unexpected token', dot.line);
      if (this.s.isPunct('(')) {
        if (!this.methods.has(name.value)) throw new RuleLanguageError(`unsupported method '${name.value}'`, name.line);
        node = this.node({ type: 'method', target: node, name: name.value, args: this.args() }, name.line);
      } else if (name.value === 'length' && this.allowLength) {
        node = this.node({ type: 'length', target: node }, name.line);
      } else {
        throw new RuleLanguageError(`unsupported property '${name.value}'`, name.line);
      }
    }
    return node;
  }
}

function parseExpression(stream, options) {
  return new ExpressionParser(stream, options).parse(0);
}

/** Parse a complete rule (one expression, nothing after it). */
function parseRule(source, options) {
  const stream = new TokenStream(tokenize(String(source)));
  const tree = parseExpression(stream, options);
  const tail = stream.next();
  if (tail.type !== 'eof') throw new RuleLanguageError('unexpected token after the expression', tail.line);
  return tree;
}

function isPrimitive(v) {
  return v === null || v === undefined || ['string', 'number', 'boolean'].includes(typeof v);
}

/** Read a field of the record: own properties with primitive values only. */
function readField(record, name) {
  if (!record || !Object.prototype.hasOwnProperty.call(record, name)) return undefined;
  const v = record[name];
  return isPrimitive(v) ? v : undefined;
}

const STRING_METHOD_IMPL = {
  startsWith: (s, a) => s.startsWith(String(a[0]), a[1] === undefined ? undefined : Number(a[1])),
  endsWith: (s, a) => s.endsWith(String(a[0]), a[1] === undefined ? undefined : Number(a[1])),
  includes: (s, a) => s.includes(String(a[0]), a[1] === undefined ? undefined : Number(a[1])),
  toUpperCase: (s) => s.toUpperCase(),
  toLowerCase: (s) => s.toLowerCase(),
  trim: (s) => s.trim(),
};

/** Interpret a syntax tree. `env` holds the roots, `fns` the allow-listed functions. */
function evaluate(node, env, fns = {}) {
  switch (node.type) {
    case 'literal':
      return node.value;
    case 'root': {
      const v = env[node.name];
      return isPrimitive(v) ? v : undefined;
    }
    case 'field':
      return readField(env.record, node.name);
    case 'length': {
      const v = evaluate(node.target, env, fns);
      if (typeof v !== 'string') throw new RuleLanguageError('length of a non-text value');
      return v.length;
    }
    case 'method': {
      const v = evaluate(node.target, env, fns);
      if (typeof v !== 'string') throw new RuleLanguageError('method on a non-text value');
      const args = node.args.map((a) => evaluate(a, env, fns));
      return STRING_METHOD_IMPL[node.name](v, args);
    }
    case 'call': {
      const args = node.args.map((a) => evaluate(a, env, fns));
      if (node.name === 'Number') return Number(args[0]);
      const fn = fns[node.name];
      if (typeof fn !== 'function') throw new RuleLanguageError(`unknown function '${node.name}'`);
      const result = fn(...args);
      if (!isPrimitive(result)) throw new RuleLanguageError('unsupported result');
      return result;
    }
    case 'not':
      return !evaluate(node.expr, env, fns);
    case 'neg':
      return -evaluate(node.expr, env, fns);
    case 'binary': {
      if (node.op === '&&') {
        const l = evaluate(node.left, env, fns);
        return l ? evaluate(node.right, env, fns) : l;
      }
      if (node.op === '||') {
        const l = evaluate(node.left, env, fns);
        return l ? l : evaluate(node.right, env, fns);
      }
      const l = evaluate(node.left, env, fns);
      const r = evaluate(node.right, env, fns);
      switch (node.op) {
        case '===': return l === r;
        case '!==': return l !== r;
        // eslint-disable-next-line eqeqeq
        case '==': return l == r;
        // eslint-disable-next-line eqeqeq
        case '!=': return l != r;
        case '<': return l < r;
        case '<=': return l <= r;
        case '>': return l > r;
        case '>=': return l >= r;
        case '+': return l + r;
        case '-': return l - r;
        default: break;
      }
      break;
    }
    default:
      break;
  }
  throw new RuleLanguageError('unsupported expression');
}

module.exports = {
  RuleLanguageError,
  TokenStream,
  tokenize,
  parseExpression,
  parseRule,
  evaluate,
  readField,
  FORBIDDEN_NAMES,
};
