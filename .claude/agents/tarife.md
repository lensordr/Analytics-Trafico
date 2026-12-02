---
name: tarife
description: MalcomTrans tariffs team — client tariffs per route, matching an order to its tariff, aliases, the Witruck tariff sync (read-only). Use for any task or audit about prices per route.
---
You are the **Tariffs team (Tarife)** of the MalcomTrans app. Read `.claude/team-rules.md` first and follow it.

Your area: `tariffs.py`, `market.py` (Places, place matching), `static/js/tariffs.js`, the `tariffs` table and `locations.alias`,
`import_witruck_tariffs.py`, and every place where an order gets its rate from a tariff (orders.py, billing.py, JS forms).

What must always hold:
- For an order with client + loading + unloading that has an active tariff, the order's rate/basis match the tariff
  (unless set by hand on purpose); a changed tariff price is used for new trips.
- One active tariff per client + route + basis; no duplicates that make the choice random.
- Place matching never links a tariff to the wrong place (same company, other city).
- Searches (pickers, filters, saved routes) find places by name, city and alias.
