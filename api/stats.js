// Player counter for KamoteSimulator.
// Storage: Upstash Redis (add it in Vercel → Storage → Upstash for Redis, connected to this project).
// GET  /api/stats            -> { players, plays, online, school }
// POST /api/stats {id, ev}   -> records an event, returns the same counts
//   ev: "start" (a drive began), "ping" (still driving), "school" (opened Driving School)

const URL_ = process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL;
const TOKEN = process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN;
const ONLINE_MS = 75 * 1000;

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
  for await (const c of req) { raw += c; if (raw.length > 1000) break; }
  try { return JSON.parse(raw); } catch { return {}; }
}

module.exports = async (req, res) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
  if (req.method === 'OPTIONS') return res.status(204).end();
  if (!URL_ || !TOKEN) return res.status(503).json({ error: 'counter not set up' });

  try {
    const now = Date.now();
    const cmds = [];
    if (req.method === 'POST') {
      const { id, ev } = await readBody(req);
      if (typeof id !== 'string' || !/^[a-z0-9]{8,32}$/.test(id) || !['start', 'ping', 'school'].includes(ev)) {
        return res.status(400).json({ error: 'bad request' });
      }
      if (ev === 'start') cmds.push(['PFADD', 'ks:players', id], ['INCR', 'ks:plays']);
      if (ev === 'school') cmds.push(['PFADD', 'ks:school', id]);
      if (ev !== 'school') cmds.push(['ZADD', 'ks:online', String(now), id]);
    } else if (req.method !== 'GET') {
      return res.status(405).json({ error: 'method not allowed' });
    }
    cmds.push(
      ['ZREMRANGEBYSCORE', 'ks:online', '0', String(now - ONLINE_MS)],
      ['PFCOUNT', 'ks:players'],
      ['GET', 'ks:plays'],
      ['ZCARD', 'ks:online'],
      ['PFCOUNT', 'ks:school'],
    );
    const out = await redis(cmds);
    const [players, plays, online, school] = out.slice(-4);
    if (req.method === 'GET') res.setHeader('Cache-Control', 'public, s-maxage=10, stale-while-revalidate=30');
    else res.setHeader('Cache-Control', 'no-store');
    return res.status(200).json({ players: +players || 0, plays: +plays || 0, online: +online || 0, school: +school || 0 });
  } catch (e) {
    return res.status(502).json({ error: 'counter unavailable' });
  }
};
