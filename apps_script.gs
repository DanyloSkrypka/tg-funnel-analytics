/**
 * Google Sheets receiver for tg-funnel-analytics.
 *
 * Setup (5 min):
 *  1. Open your Google Sheet -> Extensions -> Apps Script -> paste this file -> Save.
 *  2. Project Settings -> Script properties -> add SECRET = <long random string>
 *     (the same value goes to SHEETS_SECRET in the bot's .env).
 *  3. Run `setup` once (creates the "Events" and "Summary" tabs, asks for permissions).
 *  4. Run `installTrigger` once (rebuilds "Summary" every 15 minutes).
 *  5. Deploy -> New deployment -> Web app. Execute as: Me. Who has access: Anyone.
 *     Copy the URL ending in /exec into SHEETS_WEBHOOK_URL.
 *
 * Why the secret is in the JSON body: Apps Script's doPost(e) does not expose request
 * headers, so an Authorization header can't be checked.
 *
 * Request:  POST {"secret": "...", "events": [{event_id, ts, user, event, source,
 *                 touch_source, platform, value, lang, meta}, ...]}
 * Response: {"ok": true, "added": 3, "duplicates": 0}
 */

var EVENTS_SHEET = 'Events';
var SUMMARY_SHEET = 'Summary';
var HEADERS = ['event_id', 'ts', 'user', 'event', 'source', 'touch_source', 'platform',
               'value', 'lang', 'meta', 'received_at'];
var STEPS = ['start', 'language', 'free_open', 'file_download', 'checkout', 'purchase'];
var PRE_STEPS = ['ig_dm_sent'];   // logged by ManyChat before the user reaches Telegram
var MAX_EVENTS = 500;          // per request; the bot sends batches of 100
var DEDUPE_LOOKBACK = 5000;    // rows checked for an already stored event_id
var CACHE_SECONDS = 21600;     // 6 h, the CacheService maximum

function doPost(e) {
  var body;
  try {
    body = JSON.parse(e && e.postData ? e.postData.contents : '');
  } catch (err) {
    return json_({ ok: false, error: 'invalid JSON' });
  }
  var secret = PropertiesService.getScriptProperties().getProperty('SECRET');
  if (!secret || body.secret !== secret) {
    return json_({ ok: false, error: 'unauthorized' });
  }
  var events = body.events;
  if (!Array.isArray(events) || events.length === 0 || events.length > MAX_EVENTS) {
    return json_({ ok: false, error: 'events must be an array of 1..' + MAX_EVENTS });
  }

  var rows = [];
  var errors = [];
  events.forEach(function (ev, i) {
    var err = validate_(ev);
    if (err) { errors.push(i + ': ' + err); return; }
    rows.push(ev);
  });
  if (errors.length) {
    // Reject the whole batch: the bot keeps it in SQLite and logs the reason.
    return json_({ ok: false, error: 'invalid events', details: errors.slice(0, 10) });
  }

  var lock = LockService.getScriptLock();
  if (!lock.tryLock(20000)) return json_({ ok: false, error: 'busy, retry' });
  try {
    var sheet = eventsSheet_();
    var seen = seenIds_(sheet, rows.map(function (r) { return r.event_id; }));
    var now = new Date().toISOString();
    var fresh = [];
    var batchIds = {};
    rows.forEach(function (ev) {
      if (seen[ev.event_id] || batchIds[ev.event_id]) return;
      batchIds[ev.event_id] = true;
      fresh.push([ev.event_id, ev.ts || now, String(ev.user), ev.event, ev.source,
                  ev.touch_source || ev.source, ev.platform || '', Number(ev.value) || 0,
                  ev.lang || '', typeof ev.meta === 'string' ? ev.meta : JSON.stringify(ev.meta || {}),
                  now]);
    });
    if (fresh.length) {
      var start = sheet.getLastRow() + 1;
      // Text format for id/user/source columns, so "000123" or "12e45" never become numbers.
      sheet.getRange(start, 1, fresh.length, 7).setNumberFormat('@');
      sheet.getRange(start, 1, fresh.length, HEADERS.length).setValues(fresh);
      var cache = CacheService.getScriptCache();
      for (var i = 0; i < fresh.length; i += 100) {      // putAll takes at most 100 keys
        var cacheMap = {};
        fresh.slice(i, i + 100).forEach(function (r) { cacheMap[r[0]] = '1'; });
        cache.putAll(cacheMap, CACHE_SECONDS);
      }
    }
    return json_({ ok: true, added: fresh.length, duplicates: rows.length - fresh.length });
  } finally {
    lock.releaseLock();
  }
}

/** Health check: open the /exec URL in a browser. */
function doGet() {
  var sheet = eventsSheet_();
  return json_({ ok: true, events: Math.max(sheet.getLastRow() - 1, 0) });
}

function validate_(ev) {
  if (!ev || typeof ev !== 'object') return 'not an object';
  if (!/^[A-Za-z0-9_-]{8,64}$/.test(String(ev.event_id || ''))) return 'bad event_id';
  if (!/^[a-z_]{2,32}$/.test(String(ev.event || ''))) return 'bad event name';
  if (!/^[a-z0-9_-]{1,64}$/.test(String(ev.source || ''))) return 'bad source';
  if (ev.touch_source && !/^[a-z0-9_-]{1,64}$/.test(String(ev.touch_source))) return 'bad touch_source';
  if (ev.ts !== undefined && ev.ts !== '' && isNaN(Date.parse(ev.ts))) return 'bad ts';  // empty = server time
  if (ev.user === undefined || ev.user === null || String(ev.user).length > 64) return 'bad user';
  if (ev.value !== undefined && !isFinite(Number(ev.value))) return 'bad value';
  return null;
}

/** IDs already stored: first the cache (fast), then the last DEDUPE_LOOKBACK rows. */
function seenIds_(sheet, ids) {
  var seen = {};
  var cached = CacheService.getScriptCache().getAll(ids) || {};
  var missing = ids.filter(function (id) {
    if (cached[id]) { seen[id] = true; return false; }
    return true;
  });
  var last = sheet.getLastRow();
  if (!missing.length || last < 2) return seen;
  var from = Math.max(2, last - DEDUPE_LOOKBACK + 1);
  var stored = sheet.getRange(from, 1, last - from + 1, 1).getValues();
  var want = {};
  missing.forEach(function (id) { want[id] = true; });
  stored.forEach(function (r) { if (want[r[0]]) seen[r[0]] = true; });
  return seen;
}

/** Recompute the "Summary" tab: source -> unique users per step -> purchases -> revenue. */
function rebuildSummary() {
  var sheet = eventsSheet_();
  var last = sheet.getLastRow();
  var data = last > 1 ? sheet.getRange(2, 1, last - 1, HEADERS.length).getValues() : [];
  var steps = PRE_STEPS.concat(STEPS);
  var header = ['source', 'platform'].concat(steps, ['purchases', 'refunds', 'conversion', 'revenue_stars']);
  var col = function (name) { return header.indexOf(name); };
  var by = {};
  data.forEach(function (r) {
    var src = r[4], ev = r[3], user = String(r[2]), value = Number(r[7]) || 0;
    var s = by[src] || (by[src] = { users: {}, purchases: 0, refunds: 0, revenue: 0, platform: '' });
    if (!s.platform && r[6]) s.platform = r[6];
    if (steps.indexOf(ev) >= 0) (s.users[ev] || (s.users[ev] = {}))[user] = true;
    if (ev === 'purchase') { s.purchases++; s.revenue += value; }
    if (ev === 'refund') { s.refunds++; s.revenue += value; }
  });
  var out = Object.keys(by).map(function (src) {
    var s = by[src];
    var counts = steps.map(function (st) { return Object.keys(s.users[st] || {}).length; });
    var starts = s.users.start ? Object.keys(s.users.start).length : 0;
    var buyers = s.users.purchase ? Object.keys(s.users.purchase).length : 0;
    return [src, s.platform].concat(counts, [s.purchases, s.refunds, starts ? buyers / starts : 0, s.revenue]);
  });
  var REV = col('revenue_stars'), STARTS = col('start');
  out.sort(function (a, b) { return b[REV] - a[REV] || b[STARTS] - a[STARTS]; });
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sum = ss.getSheetByName(SUMMARY_SHEET) || ss.insertSheet(SUMMARY_SHEET);
  sum.clearContents();
  sum.getRange(1, 1, 1, header.length).setValues([header]).setFontWeight('bold');
  if (out.length) {
    sum.getRange(2, 1, out.length, header.length).setValues(out);
    sum.getRange(2, col('conversion') + 1, out.length, 1).setNumberFormat('0.0%');
  }
  sum.getRange(out.length + 3, 1).setValue('Updated ' + new Date().toISOString());
  return out.length;
}

function setup() {
  eventsSheet_();
  rebuildSummary();
}

function installTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'rebuildSummary') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('rebuildSummary').timeBased().everyMinutes(15).create();
}

function eventsSheet_() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = ss.getSheetByName(EVENTS_SHEET);
  if (!sheet) {
    sheet = ss.insertSheet(EVENTS_SHEET);
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  return sheet;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
