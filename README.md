# KamoteSimulator — static site for kamotesimulator.com

Three files, no build step:

- `index.html` — the whole game
- `edsa-osm.json` — the EDSA map (OpenStreetMap data, ODbL)
- `og.png` — the preview image shown when the link is shared

## Deploy on Vercel

1. Put these files in a new GitHub repo (for example `kamotesimulator`) and push.
2. In Vercel, choose Add New → Project, import the repo, and keep the defaults (Framework: Other, no build command).
3. In the project, open Settings → Domains and add `kamotesimulator.com` and `www.kamotesimulator.com`.
4. At your domain registrar, add the DNS records that Vercel shows on that page. Vercel turns on HTTPS by itself once DNS has propagated.

Or, from this folder: `npx vercel --prod`, then add the domain as in step 3.
