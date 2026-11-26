// Runs apps_script.gs in Node with in-memory mocks of SpreadsheetApp, CacheService,
// LockService, PropertiesService and ContentService. Used by tests/test_apps_script.py.
//
//   echo '{"properties":{"SECRET":"s"},"calls":[{"fn":"doPost","body":{...}}]}' | node tools/gas_harness.js apps_script.gs
//
// Output: {"results": [...], "sheets": {"Events": [[...], ...], "Summary": [...]}}
'use strict';
const fs = require('fs');
const vm = require('vm');

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const code = fs.readFileSync(process.argv[2], 'utf8');

function makeSheet(name) {
  const rows = [];
  const sheet = {
    name, rows,
    getLastRow: () => rows.length,
    setFrozenRows: () => sheet,
    clearContents: () => { rows.length = 0; return sheet; },
    getRange(row, col, numRows = 1, numCols = 1) {
      const range = {
        setValues(values) {
          if (values.length !== numRows || values.some((r) => r.length !== numCols)) {
            throw new Error(`setValues size mismatch on ${name}: ${values.length}x${values[0].length} vs ${numRows}x${numCols}`);
          }
          values.forEach((r, i) => {
            const target = row - 1 + i;
            while (rows.length <= target) rows.push([]);
            r.forEach((v, j) => { rows[target][col - 1 + j] = v; });
          });
          return range;
        },
        setValue(v) { return range.setValues([[v]]); },
        getValues() {
          const out = [];
          for (let i = 0; i < numRows; i++) {
            const src = rows[row - 1 + i] || [];
            out.push(Array.from({ length: numCols }, (_, j) => (src[col - 1 + j] === undefined ? '' : src[col - 1 + j])));
          }
          return out;
        },
        setFontWeight: () => range,
        setNumberFormat: () => range,
      };
      return range;
    },
  };
  return sheet;
}

const sheets = {};
let cache = {};
const ctx = {
  console,
  JSON, Date, Math, Number, String, Array, Object, isNaN, isFinite,
  SpreadsheetApp: {
    getActiveSpreadsheet: () => ({
      getSheetByName: (n) => sheets[n] || null,
      insertSheet: (n) => (sheets[n] = makeSheet(n)),
    }),
  },
  CacheService: {
    getScriptCache: () => ({
      getAll: (keys) => Object.fromEntries(keys.filter((k) => k in cache).map((k) => [k, cache[k]])),
      putAll: (map) => {
        if (Object.keys(map).length > 100) throw new Error('putAll: more than 100 keys');  // real limit
        Object.assign(cache, map);
      },
    }),
  },
  LockService: { getScriptLock: () => ({ tryLock: () => true, releaseLock: () => {} }) },
  PropertiesService: {
    getScriptProperties: () => ({ getProperty: (k) => (input.properties || {})[k] || null }),
  },
  ContentService: {
    MimeType: { JSON: 'application/json' },
    createTextOutput: (s) => ({ content: s, setMimeType() { return this; } }),
  },
  ScriptApp: { getProjectTriggers: () => [], deleteTrigger() {}, newTrigger: () => ({ timeBased: () => ({ everyMinutes: () => ({ create() {} }) }) }) },
};
vm.createContext(ctx);
vm.runInContext(code, ctx, { filename: 'apps_script.gs' });

const results = input.calls.map((c) => {
  if (c.fn === '__evictCache') { cache = {}; return null; }
  let out;
  if (c.fn === 'doPost') {
    const contents = c.raw !== undefined ? c.raw : JSON.stringify(c.body);
    out = ctx.doPost({ postData: { contents, type: 'application/json' } });
  } else {
    out = ctx[c.fn]();
  }
  return out && out.content !== undefined ? JSON.parse(out.content) : out === undefined ? null : out;
});

process.stdout.write(JSON.stringify({
  results,
  sheets: Object.fromEntries(Object.entries(sheets).map(([k, s]) => [k, s.rows])),
}));
