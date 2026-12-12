// Player counter for KamoteSimulator.
// Storage: Upstash Redis (add it in Vercel → Storage → Upstash for Redis, connected to this project).
// GET  /api/stats            -> { players, plays, online, school, grad, exam, pass }
// POST /api/stats {id, ev}   -> records an event (writes only), returns {ok:true}
//   ev: "start" (a drive began), "ping" (still driving), "school" (opened Driving School), "grad" (finished all missions),
//       "exam" (finished a mock LTO exam), "pass" (passed a mock LTO exam)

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
    if (req.method === 'POST') {
      // Writes only: 1 command per ping, 3 per new drive. Counts are read by the cached GET.
      const { id, ev, n } = await readBody(req);
      if (typeof id !== 'string' || !/^[a-z0-9]{8,32}$/.test(id) || !['start', 'ping', 'school', 'grad', 'exam', 'pass', 'lesson'].includes(ev) || (ev === 'lesson' && !(Number.isInteger(n) && n >= 1 && n <= 30))) {
        return res.status(400).json({ error: 'bad request' });
      }
      const cmds = [];
      if (ev === 'start') cmds.push(['PFADD', 'ks:players', id], ['INCR', 'ks:plays']);
      if (ev === 'school') cmds.push(['PFADD', 'ks:school', id]);
      if (ev === 'grad') cmds.push(['PFADD', 'ks:grad', id]);
      // Driving School funnel: how many players have passed lesson n
      if (ev === 'lesson') cmds.push(['PFADD', 'ks:lesson:' + n, id]);
      if (ev === 'exam') cmds.push(['PFADD', 'ks:exam', id]);
      if (ev === 'pass') cmds.push(['PFADD', 'ks:exam', id], ['PFADD', 'ks:pass', id]);
      if (ev === 'start' || ev === 'ping') cmds.push(['ZADD', 'ks:online', String(now), id]);
      await redis(cmds);
      res.setHeader('Cache-Control', 'no-store');
      return res.status(200).json({ ok: true });
    }
    if (req.method !== 'GET') return res.status(405).json({ error: 'method not allowed' });
    // GET /api/stats?funnel=1 -> players who passed each lesson (1..18)
    if (req.query && req.query.funnel) {
      const r = await redis(Array.from({ length: 18 }, (_, i) => ['PFCOUNT', 'ks:lesson:' + (i + 1)]));
      res.setHeader('Cache-Control', 'public, s-maxage=30');
      return res.status(200).json({ funnel: r.map(Number) });
    }
    // Cached at Vercel's CDN for 10 s, so this runs at most a few times a minute no matter how many players.
    const [, players, plays, online, school, grad, exam, pass] = await redis([
      ['ZREMRANGEBYSCORE', 'ks:online', '0', String(now - ONLINE_MS)],
      ['PFCOUNT', 'ks:players'],
      ['GET', 'ks:plays'],
      ['ZCARD', 'ks:online'],
      ['PFCOUNT', 'ks:school'],
      ['PFCOUNT', 'ks:grad'],
      ['PFCOUNT', 'ks:exam'],
      ['PFCOUNT', 'ks:pass'],
    ]);
    res.setHeader('Cache-Control', 'public, s-maxage=10, stale-while-revalidate=30');
    return res.status(200).json({ players: +players || 0, plays: +plays || 0, online: +online || 0, school: +school || 0, grad: +grad || 0, exam: +exam || 0, pass: +pass || 0 });
  } catch (e) {
    return res.status(502).json({ error: 'counter unavailable' });
  }
};
