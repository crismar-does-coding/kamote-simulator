// Leaderboard for KamoteSimulator (same Upstash Redis as /api/stats).
// POST /api/board {id, road, pts, km, tix, name?}  -> saves a finished Kamote Mode run, returns {ok, wk, all} ranks (1-based)
// POST /api/board {id, name, ev:"name"}            -> sets the player's driver name
// POST /api/board {id, ev:"ride"}                  -> starts a ride, returns {t}: a one-time ticket the score must carry
//   A score is accepted only with a valid ticket from the same player, and only if its distance fits the real
//   time since the ride started (at most 180 km/h on average), so a made-up request can't claim a long drive.
// GET  /api/board?road=edsa|_&p=wk|all&id=...       -> {top:[{n,s,me}], me:{r,s}|null, week}
// Weekly boards reset every Monday, Manila time. Road "_" is all roads combined.

const crypto = require('crypto');
const URL_ = process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL;
const TOKEN = process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN;
const BAD = /(p+u+t+a+n*g*|g+a+g+[o0]|t+a+n+g+[i1]+n+a|b[o0]b[o0]|u+l+[o0]+l|k+u+p+a+l|p+a+k+y+u|f+u+c+k|s+h+i+t|b+i+t+c+h|n+i+g+g|k+a+n+t+[o0]+t|j+a+k+[o0]+l|t+i+t+e|p+u+k+e|b+u+r+a+t|a+s+s+h+[o0]+l+e|d+i+c+k|c+u+n+t|p+[o0]+r+n)/i;

async function redis(cmds) {
  const r = await fetch(URL_ + '/pipeline', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + TOKEN, 'Content-Type': 'application/json' },
    body: JSON.stringify(cmds),
  });
  if (!r.ok) throw new Error('redis ' + r.status);
  return (await r.json()).map((x) => x.result);
}
async function readBody(req) {
  if (req.body && typeof req.body === 'object') return req.body;
  if (typeof req.body === 'string') { try { return JSON.parse(req.body); } catch { return {}; } }
  let raw = '';
  for await (const c of req) { raw += c; if (raw.length > 2000) break; }
  try { return JSON.parse(raw); } catch { return {}; }
}
// Monday of the current week in Manila (UTC+8), e.g. "2026-12-07"
function week() {
  const d = new Date(Date.now() + 8 * 3600e3);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return d.toISOString().slice(0, 10);
}
const okId = (id) => typeof id === 'string' && /^[a-z0-9]{8,32}$/.test(id);
const okRoad = (r) => typeof r === 'string' && /^[a-z0-9_]{1,24}$/.test(r);
const cleanName = (n) => {
  if (typeof n !== 'string') return null;
  n = n.replace(/\s+/g, ' ').trim();
  if (!/^[A-Za-z0-9_. ]{3,16}$/.test(n) || BAD.test(n.replace(/[\s._]/g, ''))) return null;
  return n;
};
const key = (p, road, wk) => (p === 'wk' ? `ks:lb:wk:${wk}:${road}` : `ks:lb:all:${road}`);

module.exports = async (req, res) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
  if (req.method === 'OPTIONS') return res.status(204).end();
  if (!URL_ || !TOKEN) return res.status(503).json({ error: 'leaderboard not set up' });
  try {
    const wk = week();
    if (req.method === 'POST') {
      const b = await readBody(req);
      if (!okId(b.id)) return res.status(400).json({ error: 'bad id' });
      res.setHeader('Cache-Control', 'no-store');
      if (b.ev === 'name') {
        const n = cleanName(b.name);
        if (!n) return res.status(400).json({ error: 'name not allowed' });
        await redis([['HSET', 'ks:names', b.id, n]]);
        return res.status(200).json({ ok: true, name: n });
      }
      if (b.ev === 'ride') {
        const [ok] = await redis([['SET', `ks:rlr:${b.id}`, '1', 'NX', 'EX', '3']]);
        if (!ok) return res.status(429).json({ error: 'too fast' });
        const t = crypto.randomBytes(12).toString('hex');
        await redis([['SET', `ks:ride:${t}`, JSON.stringify({ id: b.id, ts: Date.now() }), 'EX', String(6 * 3600)]]);
        return res.status(200).json({ ok: true, t });
      }
      const pts = Math.floor(+b.pts), km = +b.km, tix = Math.floor(+b.tix) || 0;
      if (!okRoad(b.road) || b.road === '_' || !(pts >= 0 && pts <= 300000) || !(km >= 0.2 && km <= 300) || pts > 2000 * km + 1500) {
        return res.status(400).json({ error: 'bad score' });
      }
      if (typeof b.t !== 'string' || !/^[a-f0-9]{24}$/.test(b.t)) return res.status(400).json({ error: 'no ride ticket' });
      const [rideRaw] = await redis([['GETDEL', `ks:ride:${b.t}`]]);
      let ride = null;
      try { ride = JSON.parse(rideRaw); } catch {}
      if (!ride || ride.id !== b.id) return res.status(400).json({ error: 'bad ride ticket' });
      const secs = (Date.now() - ride.ts) / 1000;
      if (km > secs * 0.05 + 0.3) return res.status(400).json({ error: 'bad score' });
      const [fresh] = await redis([['SET', `ks:rl:${b.id}`, '1', 'NX', 'EX', '15']]);
      if (!fresh) return res.status(429).json({ error: 'too fast' });
      const kw = key('wk', b.road, wk), kwa = key('wk', '_', wk), ka = key('all', b.road), kaa = key('all', '_');
      const cmds = [
        ['ZADD', kw, 'GT', String(pts), b.id], ['ZADD', kwa, 'GT', String(pts), b.id],
        ['ZADD', ka, 'GT', String(pts), b.id], ['ZADD', kaa, 'GT', String(pts), b.id],
        ['EXPIRE', kw, String(40 * 86400)], ['EXPIRE', kwa, String(40 * 86400)],
        ['ZREVRANK', kw, b.id], ['ZREVRANK', ka, b.id],
      ];
      const n = cleanName(b.name);
      if (n) cmds.push(['HSETNX', 'ks:names', b.id, n]);
      const r = await redis(cmds);
      return res.status(200).json({ ok: true, wk: r[6] == null ? null : r[6] + 1, all: r[7] == null ? null : r[7] + 1, week: wk });
    }
    if (req.method !== 'GET') return res.status(405).json({ error: 'method not allowed' });
    const q = req.query || Object.fromEntries(new URL(req.url, 'http://x').searchParams);
    const road = okRoad(q.road) ? q.road : '_', p = q.p === 'all' ? 'all' : 'wk', id = okId(q.id) ? q.id : null;
    const k = key(p, road, wk);
    const cmds = [['ZREVRANGE', k, '0', '19', 'WITHSCORES']];
    if (id) cmds.push(['ZREVRANK', k, id], ['ZSCORE', k, id]);
    const r = await redis(cmds);
    const flat = r[0] || [], ids = [], scores = [];
    for (let i = 0; i < flat.length; i += 2) { ids.push(flat[i]); scores.push(+flat[i + 1]); }
    const names = ids.length ? (await redis([['HMGET', 'ks:names', ...ids]]))[0] : [];
    const top = ids.map((x, i) => ({ n: names[i] || 'Kamote-' + x.slice(-4), s: scores[i], me: x === id }));
    res.setHeader('Cache-Control', id ? 'no-store' : 'public, s-maxage=15, stale-while-revalidate=60');
    return res.status(200).json({ top, me: id && r[1] != null ? { r: r[1] + 1, s: +r[2] } : null, week: wk });
  } catch (e) {
    return res.status(502).json({ error: 'leaderboard unavailable' });
  }
};
