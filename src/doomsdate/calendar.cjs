'use strict';
// Interpret a small grammar with the actual runtime's Date semantics. Source
// text is data: never load the user's modules or evaluate expressions here.
const fs = require('node:fs');
const {sources, lo, hi} = JSON.parse(fs.readFileSync(0, 'utf8'));
const hints = new Map();
const priority = {comparison: 0, timestamp: 1, day: 2, adjacent: 3};

function add(ms, kind, file, text, index) {
  if (!Number.isSafeInteger(ms) || ms <= lo || ms >= hi) return;
  const previous = hints.get(ms);
  if (previous && priority[previous.kind] <= priority[kind]) return;
  if (!previous && hints.size >= 4096) return;
  hints.set(ms, {ms, kind, file, line: text.slice(0, index).split('\n').length});
}

const iso = /\b(\d{4})-(\d{2})-(\d{2})(?:T\d\d:\d\d(?::\d\d(?:\.\d{1,3})?)?(?:Z|[+-]\d\d:\d\d)?)?\b/g;
const constructors = /\b(Date\.UTC|new\s+Date)\s*\(\s*(\d{4}(?:\s*,\s*\d{1,4}){1,6})\s*\)/g;
const comparisons = /\bDate\.now\(\)\s*([+-]\s*\d+(?:\s*\*\s*\d+){0,5})?\s*(<=|>=|<|>|===|!==)\s*(\d{13}\b|Date\.parse\(\s*['"][^'"]{10,35}['"]\s*\)|Date\.UTC\(\s*\d{4}(?:\s*,\s*\d{1,4}){1,6}\s*\))/g;
const numbers = s => s.slice(s.indexOf('(') + 1, -1).split(',').map(Number);

for (const [file, text] of sources) {
  for (const m of text.matchAll(comparisons)) {
    const [, delta, op, rhs] = m;
    const target = rhs.startsWith('Date.UTC') ? Date.UTC(...numbers(rhs)) :
      rhs.startsWith('Date.parse') ? Date.parse(rhs.split(/['"]/)[1]) : Number(rhs);
    const shift = delta ? delta.slice(1).split('*').map(Number).reduce((a,b) => a*b, delta[0] === '-' ? -1 : 1) : 0;
    // Millisecond boundary at which the comparison changes truth value.
    const flip = target - shift + (op === '<=' || op === '>' ? 1 : 0);
    add(flip, 'comparison', file, text, m.index);
    add(flip - 2000, 'adjacent', file, text, m.index);
  }
  for (const m of text.matchAll(constructors)) {
    const args = numbers(m[0]);
    const ms = m[1] === 'Date.UTC' ? Date.UTC(...args) : new Date(...args).getTime();
    add(ms, 'timestamp', file, text, m.index);
  }
  for (const m of text.matchAll(iso)) {
    const [, y, month, day] = m.map(Number);
    const d = new Date(y, month - 1, day, 12);
    if (d.getFullYear() !== y || d.getMonth() !== month - 1 || d.getDate() !== day) continue;
    if (m[0].length === 10) {
      add(d.getTime(), 'day', file, text, m.index);
      add(Date.UTC(y, month - 1, day, 12), 'adjacent', file, text, m.index);
    } else {
      add(Date.parse(m[0]), 'timestamp', file, text, m.index);
    }
  }
}
process.stdout.write(JSON.stringify([...hints.values()].sort((a,b) => priority[a.kind] - priority[b.kind] || a.ms-b.ms)));
