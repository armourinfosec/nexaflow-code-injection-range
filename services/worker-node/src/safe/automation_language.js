'use strict';
/**
 * NexaFlow automation actions: the statements an automation may contain, parsed and dispatched to
 * fixed handlers. The syntax is a strict subset of JavaScript, so scripts written for the editor keep
 * working, but nothing is executed as JavaScript:
 *
 *   log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);
 *   actions.tag('paid-in-full');
 *   if (record.amount >= 10000) actions.notify('cfo', 'large-payment');
 *   actions.notify('finance', 'payment-received');
 *   actions.set('collection_status', 'closed');
 */
const {
  RuleLanguageError, TokenStream, tokenize, parseExpression, evaluate, readField,
} = require('./rule_language');

const CONDITION_OPTIONS = { roots: ['record'], functions: [], methods: [], length: false };
const ACTIONS = { tag: 1, notify: 2, set: 2 };
const MAX_STATEMENTS = 500;
const MAX_NESTING = 20;

class ScriptParser {
  constructor(source) {
    this.s = new TokenStream(tokenize(String(source), { statements: true }));
    this.count = 0;
  }

  skipSeparators() {
    for (;;) {
      const tok = this.s.peek();
      if (tok.type === 'nl' || (tok.type === 'punct' && tok.value === ';')) {
        this.s.next();
        continue;
      }
      return;
    }
  }

  program() {
    const body = this.statements(0, false);
    const tail = this.s.next();
    if (tail.type !== 'eof') throw new RuleLanguageError('unexpected token', tail.line);
    return body;
  }

  statements(depth, inBlock) {
    const list = [];
    for (;;) {
      this.skipSeparators();
      const tok = this.s.peek();
      if (tok.type === 'eof') break;
      if (inBlock && tok.type === 'punct' && tok.value === '}') break;
      list.push(this.statement(depth));
      // A statement must end with a separator, a closing brace or the end of the script.
      const after = this.s.peek();
      const ends = after.type === 'eof' || after.type === 'nl'
        || (after.type === 'punct' && (after.value === ';' || after.value === '}'));
      if (!ends) throw new RuleLanguageError('unexpected token', after.line);
    }
    return list;
  }

  statement(depth) {
    this.count += 1;
    const tok = this.s.next();
    if (this.count > MAX_STATEMENTS) throw new RuleLanguageError('script too long', tok.line);
    if (tok.type !== 'ident') throw new RuleLanguageError('unsupported statement', tok.line);

    if (tok.value === 'if') {
      if (depth >= MAX_NESTING) throw new RuleLanguageError('too deeply nested', tok.line);
      this.s.expectPunct('(');
      this.s.skipNewlines = true;
      const condition = parseExpression(this.s, CONDITION_OPTIONS);
      this.s.expectPunct(')');
      this.s.skipNewlines = false;
      let body;
      // Allow the body on the next line, as an editor would.
      while (this.s.peek().type === 'nl') this.s.next();
      if (this.s.isPunct('{')) {
        this.s.next();
        body = this.statements(depth + 1, true);
        this.s.expectPunct('}');
      } else {
        body = [this.statement(depth + 1)];
      }
      return { type: 'if', condition, body, line: tok.line };
    }

    if (tok.value === 'log') {
      this.s.expectPunct('(');
      this.s.skipNewlines = true;
      const arg = this.s.next();
      if (arg.type !== 'str' && arg.type !== 'tpl') throw new RuleLanguageError('log() takes one text value', arg.line);
      this.s.expectPunct(')');
      this.s.skipNewlines = false;
      return { type: 'log', parts: arg.type === 'str' ? [{ text: arg.value }] : arg.parts, line: tok.line };
    }

    if (tok.value === 'actions') {
      this.s.expectPunct('.');
      const name = this.s.next();
      if (name.type !== 'ident' || !Object.prototype.hasOwnProperty.call(ACTIONS, name.value)) {
        throw new RuleLanguageError('unsupported action', name.line);
      }
      this.s.expectPunct('(');
      this.s.skipNewlines = true;
      const args = [];
      for (;;) {
        args.push(this.literal(name.value, args.length));
        if (this.s.isPunct(',')) {
          this.s.next();
          continue;
        }
        break;
      }
      this.s.expectPunct(')');
      this.s.skipNewlines = false;
      if (args.length !== ACTIONS[name.value]) throw new RuleLanguageError('wrong number of arguments', name.line);
      return { type: 'action', name: name.value, args, line: tok.line };
    }

    throw new RuleLanguageError('unsupported statement', tok.line);
  }

  /** Action arguments are literals; only the value of set() may be a number, boolean or null. */
  literal(action, index) {
    const tok = this.s.next();
    if (tok.type === 'str') return tok.value;
    const valueSlot = action === 'set' && index === 1;
    if (valueSlot && tok.type === 'num') return tok.value;
    if (valueSlot && tok.type === 'punct' && tok.value === '-') {
      const num = this.s.next();
      if (num.type === 'num') return -num.value;
    }
    if (valueSlot && tok.type === 'ident' && ['true', 'false', 'null'].includes(tok.value)) {
      return tok.value === 'null' ? null : tok.value === 'true';
    }
    throw new RuleLanguageError('unsupported argument', tok.line);
  }
}

function parseScript(source) {
  return new ScriptParser(source).program();
}

/** Run a parsed script against the record; `api` provides log(), tag(), notify() and set(). */
function runScript(program, record, api) {
  const env = { record };
  const run = (statements) => {
    for (const st of statements) {
      if (st.type === 'if') {
        if (evaluate(st.condition, env)) run(st.body);
      } else if (st.type === 'log') {
        api.log(st.parts.map((p) => ('field' in p ? String(readField(record, p.field)) : p.text)).join(''));
      } else if (st.type === 'action') {
        api[st.name](...st.args);
      }
    }
  };
  run(program);
}

module.exports = { parseScript, runScript };
