# MalcomTrans team journal

Kept by the manager. Newest first. Each entry: date · team(s) · task · result · open items.

## 2026-12-09 · manager · Penalizaciones invoiced apart (committed and pushed, user OK)
- User choices: separate invoice; price per penalización on the client (locations.penalty_eur, set in Billing ›
  Penalizaciones, Ferimet S.L. = 138.72); count read from notes ("4 penalizaciones", several add up, word alone = 1),
  correctable (orders.bill_penalties; empty = notes again). orders.penalty_invoice_id links the invoice; cancel frees them.
- billing.penalty_groups / save_penalties / create_penalty_invoice (+ /api/billing-penalty, /api/invoice-penalties),
  manual=True (no indexación); PDF line "Penalización N × price · route", quantity N. Trip invoice and Analytics untouched.
- billing.js tab "⚖ Penalizaciones" with price field, count fields, invoice modal. test_billing_guards +1; 109 OK.
  Live copy: 16157/16158 Ferimet, 10 × 138.72 = 1,387.20 + IVA 10 % (client's type) = 1,525.92; test PDF sent.

## 2026-12-09 · manager · Order notes in Billing under the route — committed and pushed (user OK)
- billing._lines: line.notes = billing._office_notes(orders.notes): typed notes only (drops "Witruck ruta …" import notes and
  "Next load after …"); merged OC joins its routes' notes. Not in the printed lines, so never on the PDF.
- billing.js: 📝 note under the route (.bill-notes). Live copy: only 16151 "Hay que cobrarla con extra". 108 tests OK.

## 2026-12-09 · manager · Manual invoice without a route (client only) — committed and pushed (user OK)
- create_manual_invoice: loading / unloading optional; a line without route needs the concept (material field). PDF line
  title = "Transporte A → B", or the concept when there is no route. Client NIF/address come from the client card as before.
- billing.js labels "Loading (optional)", "Concept / material (needed without a route)". test_billing_guards updated; 108 OK.
- Live copy: Ferimet S.L. (id 74, the only Ferimet with NIF) V-626 test PDF sent to the user.

## 2026-12-07 · manager · Analytics counts trips on their loading day, like the invoices — committed and pushed (user OK)
- analytics.js loadingDay (confirmed first Loading done_at, else pickup_at) replaces deliveryDay in filter, grouping, sort;
  filters "Loading from / through". Cause: 8 trips loaded 23–30 Nov, unloaded 1–2 Dec (12,530.11 €) showed in December.
- Live copy: Nov 282 invoiced trips, 152,053.08 € (= all invoices with trips), Dec 0. 108 tests OK.

## 2026-12-07 · manager · All of Analytics = invoiced trips only — committed and pushed (user OK)
- analytics.js analyticsOrders = analyticsMatching (filters) ∩ invoice_id: cards, tractor table (only tractors with invoiced
  trips; Completed column and Status filter removed), history. Notice: "N delivered trips … not invoiced yet".
- Live copy Nov: 274 invoiced trips, 20 tractors, 139,522.97 €, 10 not invoiced. 108 tests OK.

## 2026-12-07 · manager · Analytics money only from issued invoices — committed and pushed (user OK)
- billing.invoiced_amounts: each invoiced trip = invoice base (no IVA, indexación + edits included) shared over its trips
  by their own prices; dispatcher state orders get billed_eur. analytics.js invoicedAmount: cards, tractor table and
  history €/km use only that; "N trips not invoiced yet". Manual invoices (no trips) not counted.
- Live copy: 42 invoices with trips, shares = base on each; Nov 284 trips, 139,522.97 € invoiced, 10 not yet. 108 tests OK.

## 2026-12-07 · manager · Manual invoice in Billing — committed and pushed (user OK)
- billing._issue: shared tail of create_invoice (checks, dates, IVA, number, totals, insert, client memory); create_invoice
  behaviour unchanged. billing.create_manual_invoice + /api/invoice-manual: client, issuer, typed lines (day, loading /
  unloading place, tractor, trailer, OC, refs, material, € per trip or € per tonne with weight). No order created or
  linked (user choice: "Doar factura"); no indexación, client's remembered indexación kept. Cancel works as usual.
- billing.js "＋ Manual invoice" button by the tabs, form with lines (+ Add line copies day/tractor/trailer/basis), totals.
- test_billing_guards +1; 107 tests OK. Checked on a live copy (V-618-2026, Jasaro, 1,520 € base).

## 2026-12-04 · manager · Edit data on trips under way / delivered + tariff clients in Billing (committed and pushed, user OK)
- orders.edit_order_data + /api/order-data: client, price (basis, rate, agreed total), references, notes of an In transit /
  Completed order not on an invoice; stops, times, vehicles, confirmations untouched. Chosen client without a price: its
  newest active tariff of the route (route_matches) is linked and gives the price when > 0.
- order-detail.js "Edit data" button + form (← Back to the card); billing.js client select also lists clients with tariffs.
- Cause found: WT-17335 (OC 15928) had no client_id; Jasaro tariff 1183 is at 0 €/t. Checked on a live copy: Jasaro block,
  450 € ready. test_planning_guards +1; 106 tests OK.

## 2026-12-03 · manager · Drivers pay: filters, route tariff price, Excel per autónomo firm — committed and pushed (user OK)
- pay.js filters: driver search, firm (drivers.carrier), pay type; card shows the firm. Row of Excel buttons per firm
  with trips in the month, MalcomTrans and Cozba excluded.
- pay._parts: an order with no price at all (no rate, price_eur, bill_amount) takes the newest active tariff of its route
  (client, loading, unloading); marked from_tariff. Order prices always win.
- pay.export_xlsx + GET /api/pay.xlsx?month&carrier: Spanish sheet per firm (open groups + closed records), totals
  (−%, −fixed trailer, −workshop, Total a facturar), registrations without nicknames. xlsx.write_workbook (stdlib).
- tests/test_pay_export.py (2); 105 tests OK. Checked on a live copy (GROUPTRANS Nov 14,250.92 €).
- Open (user): carrier spellings "Lusax" vs "LUSAX STAR, S.L" give two Excel files; SDP vs FSDP still to check.

## 2026-12-03 · manager · OC search (planning, analytics) + move a trip to another client block — committed and pushed (user OK)
- OC = orders.load_order, else the order number (same as billing.load_order_of). planner.js "Find an OC…": matches with
  loading day; click → that day, trip selected (or the card if not on the timeline). analytics.js "OC / order no." filter
  (all dates and statuses while typed); history shows OC under WT numbers. search-select.js: [data-tap-choose] tap on iPad.
- billing.move_client + /api/billing-move-client: ✎ row "Client · invoice block" changes orders.client_id of the line's
  orders (Completed, not invoiced only), with a confirm. Use case: two Tega clients (Activos Industriales / Gestió Ambiental).
- Checked on a live copy (OC 15750 → 16 Nov; WT-17375 moved to Tega Gestió). test_billing_guards +1; 103 tests OK.

## 2026-12-03 · manager · Back to the card from WhatsApp / DeCA — committed and pushed (user OK)
- forms.js modalBack(orderId): adds "← Back to the card" (order-detail action) on #wa-form / #deca-form when opened from
  the order card (events.js open-whatsapp / open-deca check the button is inside #modal). Planner side panel unchanged.
  Checked on a live copy (16107: card → WhatsApp → back → DeCA → back); 102 tests OK.

## 2026-12-03 · manager · iPad: tap on a search-list option chooses it — committed and pushed (user OK)
- search-select.js: touchend on an option (finger moved ≤ 10 px) chooses it and cancels the click, so the iOS keyboard
  closing no longer moves the form under the tap. Same for the plate suggestions. Mouse unchanged. Checked with
  simulated touch on a copy (tap chooses, scroll does not, mouse click works); 102 tests OK.

## 2026-12-03 · manager · Workshop jobs (service account) + charge to autónomos in Pay — committed and pushed (user OK)
- workshop.py: tables workshop_mechanics, workshop_jobs; settings key workshop_rate. The service account writes jobs
  (day, tractor/trailer, mechanic, hours in quarter hours, work), never sees who pays or amounts, cannot change a job
  once the office confirmed it. Office: To confirm (our cost / charge an autónomo: hours × rate snapshotted, pay month),
  All jobs (hours per mechanic), Mechanics & rate. Only autónomos can be charged; closed pay months refuse charges.
- pay.py: confirmed charges of the month taken off the driver's pay ("workshop −X"); close_month stores them in the
  record (pay_settlements.workshop JSON + workshop_total) and locks the jobs; cancel frees them. A month with only
  workshop charges (no trips) shows the charge without the fixed amount and cannot be closed.
- Checked on a live copy with both accounts (live update, badge, Pay totals, lock). tests/test_workshop.py (4); 102 tests OK.
- User sets the rate (35 €/h) and mechanics (Nucu, Iuri, Manuel) himself in Workshop › Mechanics & rate.

## 2026-12-03 · manager · Carriers tab — committed and pushed (user OK)
- New carriers table (name = drivers.carrier text, kind, legal_name, nif, email, phone, contact, address, iban, notes);
  carriers.py save/delete, /api/carriers, /api/carrier-delete, state.carriers. Drivers/orders/billing/DeCA/pay untouched.
- static/js/carriers.js: cards per carrier with active drivers + tractors + company data, search, inactive ones folded.
- Company data of 9 carriers read from Witruck (read only); Cozba not in Witruck. tests/test_carriers.py (2). 98 tests OK.

## 2026-12-03 · manager · Upcoming planning removed; parked trailers take-on + filters — committed and pushed (user OK)
- Upcoming tab and page code removed (nav, view, events); shared helpers kept in upcoming.js (weekStart, dispatch clock,
  waitingTrailers, finalTrailerId). Backend /api/upcoming + upcoming.py left in place (unused by UI, tests kept).
- Live parked trailers are all relays (Tractor change in the same order). Order form: picking such a trailer fills loading,
  client, final unloading and offers "Take it on" (/api/assign-tractor on the original trip); saving a new order asks first.
- Parked trailers tab: Assign/Change tractor button (same API, data-back closes the modal); filters day parked (30 days)
  and parked by (driver who left it). Checked on a fresh live copy; 96 tests OK.

## 2026-12-03 · manager · Tariffs: Duplicate button — committed and pushed (user OK)
- tariffs.js row button "Duplicate"; events.js duplicate-tariff opens the form as a new tariff with every field copied
  (price date = today). Same route/stops/basis while active is refused by save_tariff. Checked on a copy.

## 2026-12-03 · manager · Refresh keeps the page and Billing filters — committed and pushed (user OK)
- core.js savePage/restorePage (sessionStorage mtPage: view, billingTab, billingMonth, billingQuery); events.js restores
  before the first load and loads billing data when the restored page is Billing. New tab starts clean. Checked on a copy.

## 2026-12-02 · manager · Small UI asks — committed and pushed (user OK)
- WhatsApp driver message drops the automatic "Next load after <number>" note; new next-load orders no longer get it.
- Clients: Key clients block is a <details>, folded by default (state kept across redraws).
- Tariffs: client filter is a typeable search (searchSelectField, hidden #tariff-client) instead of a dropdown.

## 2026-12-02 · manager · Live updates between computers — committed and pushed (user OK)
- server.py: CHANGES counter bumped after every POST (not /login, /api/preview, /api/clock, oauth); GET /api/changes
  {n, boot}. events.js liveUpdate(): every 5 s asks /api/changes, on change reloads /api/state (ETag) and re-renders,
  skipped while a modal is open / typing / dragging; map, analytics, billing, settings, datacheck only update counters.
  Checked with two tabs on a copy. Single Render instance assumed (counter is in memory).
- Past-day new order: could not reproduce (plan-slot and New order both use the selected day) — asked the user where.

## 2026-12-02 · manager (tarife area) · Tariffs with stops between loading and unloading — committed and pushed (user OK)
- tariffs.via (JSON [{kind Loading|Unloading, location_id}], '' = plain route); save_tariff validates it, duplicate check
  includes it; tariffs.route_matches: a tariff with stops fits only orders with exactly those loadings/unloadings in order
  (swaps / tractor changes ignored); plain tariffs unchanged. clientlinks prefers the plain tariff for client requests.
- UI: tariff form "+ Extra loading/unloading", list shows "via …", client routes show and fill the extra stops,
  order form matches tariffs by its extra stops. tests/test_tariff_via.py (3). 96 tests OK; checked in browser on a copy.

## 2026-12-02 · Etapa 2 PAUSED (user) — in `git stash` "Etapa 2 in progress"
- date-baza done (DeCA cargador, subcontractor as effective carrier with NIF warning, frozen DeCA snapshot, plain plates,
  no weight edits on invoiced orders; tests/test_deca_guards.py). planificare unfinished (stopped at usage limit; its
  orders.py was broken mid-work: undefined attach_trailer in set_stop_status). Resume: stash pop, then finish planificare.

## 2026-12-02 · facturare + planificare + calitate · Etapa 1 (money) fixes — committed and pushed (user OK)
- facturare: price ≤ 0 never a price (line_amount, save_line, create_invoice, order_amount, JS orderAmount/applyTariff/today);
  create_invoice only Completed orders; half-up cent rounding (billing.py + billing.js preview). tests/test_billing_guards.py.
- planificare: orders.refuse_if_invoiced on edit/undo/confirm/move/stretch/eta/park/assign_tractor/relay pickup;
  orders.cancel_order: only Planned; confirmed time not moved into the future; UI hides cancel/undo/drag. tests/test_planning_guards.py.
- manager: sub-cent manual total (0.004) now counts as missing price.
- calitate: 93 tests OK; API end-to-end on a snapshot copy all pass; UI views load.
- Open: DeCA prepare and driver link can still change stop weight/material on invoiced orders (no money effect: billing uses
  bill_weight_kg); order form still stores rate 0 (billing treats it as missing).

## 2026-12-02 · all teams · Team created, first full audit
- Teams: facturare, tarife, planificare, date-baza, calitate, auditor-date (`.claude/agents/`).
- Audit (read-only, snapshot 10:10) done by 5 teams; no file changed. Top open items:
  - P1 money: invoiced orders can be undone/edited/cancelled/moved (no invoice_id check outside billing.py);
    rate 0 / amount 0 invoiced as priced; create_invoice accepts non-Completed orders; In-transit orders can be cancelled
    (trip lost from billing and pay); 54 app orders Completed without bill_weight_kg (stop weight 24 t not used).
  - P1 legal: cancel deletes invoices and reuses numbers out of date order (rectificativa / VeriFactu) — ask accountant.
  - P2: DeCA from driver page uses loading place as cargador (driverlinks.py:71; order 304/16033 wrong);
    DeCA shows MalcomTrans as effective carrier for subcontractors; DeCA not frozen; plates carry nicknames.
  - P2 planning: confirm past a Tractor change with no tractor (16037 live); undo paths lose trailers (6 lost trailers live);
    edit wipes assign_tractor pickup; Python tractor_segments lacks the JS leftBy rule.
  - P3 data: duplicate place 1197 vs 164 (CELSA) → 126 orders without tariff link; 7–9 duplicate place pairs; NIF clash 1203/1204;
    duplicate tariffs 1156/1166; rounding half-cent; driver links not revocable.
  - Question for user: WT-17368/69 billed at 54 €/t on V-583 (bill_rate typed) vs order/tariff 45.

## 2026-12-09 · WhatsApp to driver: no full-route link, client named (committed and pushed, user OK)
- static/js/whatsapp.js: removed the "Traseu complet" Google Maps route link (and the unused mapsRouteUrl); each stop keeps its own 📍 location link.
- Added "🏢 Client: *name*" under the truck line, in all 4 languages (ro/es/ru/uk). Only when the order has a client.
- The driver page (/s/<token>) still has its own route button; not touched.
- Checked on a DB copy (16167 → Fergex S.A.); 109 tests OK.

## 2026-12-10 · Excel Maestro online at /maestro/ 
- User chose: put the Excel Maestro (Trabajadores, Flota, Amazon, Autónomos; separate Turso DB) inside this app on the same
  Render instance, same logins, usable on the phone.
- maestro.py: /maestro/api/pipeline forwards the page's SQL pipeline to the Maestro Turso DB (MAESTRO_TURSO_URL / _TOKEN env);
  only execute/close, max 1000 statements, 3 MB; token never sent to the browser; config.js gives user + CSRF token.
- server.py: /maestro/* routes (signed-in dispatchers only; service/workshop account 403; own CSP for Google Fonts + cdnjs
  SheetJS); pipeline is in READ_ONLY_POSTS so Maestro saves do not bump CHANGES.
- static/index.html + service.js: "Excel Maestro" link in the sidebar (hidden for the workshop account).
- static/sw.js: cross-origin GETs left to the browser (the SW's connect-src 'self' would block the Maestro font/xlsx).
- static/maestro/: copy of OneDrive MalcomTrans/app (original) via scripts/sync_maestro.py; config.js never copied.
- tests/test_maestro.py (3 tests); full suite 112 OK. tests/test_analytics.js already failed before this change (not touched).
- To go live: Render env MAESTRO_TURSO_URL + MAESTRO_TURSO_TOKEN; colleagues without a dispatch account need APP_USERS entries.

## 2026-12-11 · Autónomo invoices (gastos) (committed and pushed, user OK)
- User: invoice autónomos "like clients" — answered: only a gastos invoice MalcomTrans → autónomo (taller, multas, AdBlue, peajes…), typed lines; Driver pay stays as is (workshop jobs taken off there are not put on this invoice).
- billing.create_carrier_invoice + /api/invoice-carrier: carrier (Carriers table: legal name, NIF, address required), issuer (default MalcomTrans, its series), lines = date, concept, optional tractor / reference, units × price. Printed basis "expense": PDF quantity = units.
- _issue(carrier=…): client_id NULL, invoices.carrier_id (new column), client_data = the carrier's company data; the client's remembered IVA/IBAN untouched.
- IVA for autónomos: CARRIER_VAT_TYPES = 21 %, 10 %, 0 % (multas, peajes, suplidos), no printed mention. IRPF default 0, editable.
- Billing: "＋ Autónomo invoice" next to Manual invoice; Done list marks these with an "Autónomo" badge. Cancel works as for any invoice.
- Test test_autonomo_gastos_invoice_goes_to_the_carrier; 113 tests OK. Checked on a live copy: V-628-2026 to Benito Abad Becerra Medina, 200 × 0,90 AdBlue + 150 Taller = 399,30 €.

## 2026-12-11 · Autónomo Excel shows the weight (committed and pushed, user OK)
- pay.export_xlsx: new column "Peso kg" after Km = the trip's billing weight (orders.bill_weight_kg), the one typed in Billing › Pending or in Driver pay; the amount already used it. Empty when no weight. Closed months show the weight saved with the record.
- Test test_excel_shows_the_weight_typed_in_the_app; 114 tests OK. Checked on a live copy: every firm's export has the column (e.g. Cozba WT-17134 25 260 kg).

## 2026-12-14 · Full audit + live fix 1812MKN
- 5 team audits (planificare, facturare, date-baza, tarife, auditor-date), read-only. Plan in .claude/plan-audit-2026-12-14.md with the user's decisions (shuttles = warning only; invoice numbering stays: cancelled number is reused; November backlog and In-transit trips untouched; duplicates/LUSAX left as is).
- Live data fix with user's facts: truck 1812MKN current trailer = R9025BDR (unparked; it leaves from MalcomTrans Base for 16283), E0309F parked at MalcomTrans (Base) from 14 Dec 12:00 (hour assumed). Backup of the replica taken before.

## 2026-12-14 · Phase 1 money fixes (committed and pushed, user OK)
- facturare team: OC with several routes priced from the route that carries the price, Billing edits saved there; Pay counts one OC amount split over its routes by km; closed pay month locks the trip's money (orders.refuse_if_pay_closed); closed-month lines keep weight; autónomo local fixed amount only in a month where a trip starts; "sin penalización"/word without number = 0 (office types the count); invoice links only trips without an invoice (_link_orders); unique Closed pay per driver+month (index only if no duplicates); gastos invoices always issued by MalcomTrans.
- Manager reverted the team's "order total wins over the rate" (line_amount): Witruck orders carry both, the weight typed in Billing must keep moving the amount. Test replaced.
- tarife team: tariffs.matching_tariff (exact stops first, several bases → none, by pickup day), used by edit_order_data and Pay's fallback (order's own tariff_id first); basis warning on save; order form keeps an inactive tariff on edit; client requests auto-apply only one clear tariff.
- Live-copy impact (open Pay, no month closed yet): Nov −14.2k €, Dec −12.2k € — multi-route OCs were paid per route (e.g. OC 15865 WT-17268+WT-17269 counted 2115.60 + 2064 for one 2115.60 invoice). Fixed amount: Medan Dec 0, Stanisław Dec 0 (only spill-over lines).
- 125 tests OK; Billing/Pay/autónomo form checked in the browser on a live copy.

## 2026-12-14 · Phase 2 planning fixes (committed and pushed, user OK)
- planificare team: confirming never parks a trailer still on another open trip; a back-dated confirmation (tractor has later confirmed stops) leaves trailers as they are, with a warning; refused at save/move/ETA/stretch: same tractor + different trailer, same driver on two tractors, same trailer on two tractors (starting trailer busy until its swap, trailer waiting at a confirmed tractor change busy until picked up); shuttles (same tractor + same trailer) warning only; ⚠ on Daily planning cards (state.overlaps); done_at > now+15 min refused; undo of stop 1 / of the stop after a tractor change restores trailers (order_stops.undo_state); full Edit keeps tractor-change pickup/tractor/driver; Tractors page parks the old trailer at the last known place, parking a trailer takes it off its tractor, driver change warns on overlaps; order form proposes the trailer/driver at the pickup time; "X2 was on 2000AAA" message.
- Manager: ⚠ only when at least one of the two trips is still open (113 → 8 on the live copy).
- Live copy: 0 open orders would be refused on their next save. 136 tests OK; checked in the browser on a live copy (⚠ cards, future confirmation refused, order form proposal).

## 2026-12-14 · Phase 3 DeCA and driver links (committed and pushed, user OK)
- date-baza team: DeCA skips Tractor change (real unloading keeps its kg) and prints every tractor/driver; driver-page DeCA cargador = deca_shipper or client or loading; driver-page DNI saved only when none (page says the office has another one); new driver on an order (Tractors driver change, order edit) → driver_token reset, relay token kept only for the same driver; driver page forms carry a stop key (location-kind), a stop changed by the office is refused with "open the link again" in RO/ES/RU/UK (forms without a key from old pages still work).
- 141 tests OK; driver page of 16283 checked on a live copy (normal confirm step; a changed stop shows the ES message).

## 2026-12-14 · Phase 4 master data (committed and pushed, user OK)
- date-baza team: new duplicate places (company+city normalized, or same NIF) and drivers (same DNI) refused; existing duplicates still save. Archive refused for tractors/trailers on relay/swap stops of open orders. A place on an open stop or active tariff can't become another place (other town/country or a different company name); spelling/address fixes allowed with a warning. Lat/lon kept on a map-less save when the address is unchanged. Deactivating a driver/tractor/trailer with open orders refused. Order edit/Edit data carry a version (hash of order + stops); a stale form gets 409 "changed meanwhile by someone else — reload it". Master forms: no version (tractors change constantly via planning).
- Live copy: re-saving all 1222 places and 28 drivers gives no duplicate refusals; 968 places protected by tariffs. 148 tests OK; checked in the browser on a live copy (stale Edit data refused, duplicate place refused, coordinates kept).

## 2026-12-14 · Phase 5 robustness (committed and pushed, user OK)
- calitate team: write_receipts no longer wiped by another copy's save (only receipts older than a day are deleted) → no false "not saved" and no duplicate on re-save; a sent-but-unconfirmed save says "may have been saved, refresh first". Turso lock waits max 60 s then fails with a message; /healthz answers 503 when no sync for 180 s or the DB doesn't answer (no sync inside healthz; libsql has no network timeout). Login: no global lockout; 8 wrong per address, 20 per real user name (not applied where that name already signed in). Office PC backup loop records settings.last_backup_at; /api/state safety_warnings + yellow notice when no backup or uncopied photos for 3 days. Invoice numbering untouched (user: deleted number is reused).
- 154 tests OK; live copy: healthz 200, backup time recorded, no warning.

## 2026-12-14 · Drivers linked to Carriers by id (committed and pushed, user OK)
- facturare team: drivers.carrier_id (startup backfill by normalized name, unique match only, text never rewritten by the backfill); pay, per-firm Excel, workshop charges use the linked carrier first; billing issuer compares with carrier_key; driver form picks the firm from Carriers ("Own company" = MalcomTrans, unmatched old text kept as "⚠ Not in Carriers"); Data to complete lists drivers whose firm is not in Carriers; duplicate carrier names refused; renaming a carrier updates its drivers' text.
- Live copy: 12 drivers linked (LUSAX STAR S.L → LUSAX STAR, S.L was the one typo); Mihail (Geanina Bianca Barbos) and Stanisław (STAN) have no Carriers row; open pay per firm Oct–Dec unchanged; 48 invoices unchanged. 158 tests OK; driver form re-save checked in the browser for MalcomTrans, LUSAX and unlinked drivers.

## 2026-12-14 · Autónomo local pay: 8% per trip, indexación + penalties (committed and pushed, user OK)
- User: 8% off each trip, base = invoiced price (without indexación), indexación and penalties also go to the autónomo minus 8%, trailer 1,000 € still deducted automatically before the total. Example: Downloads/viajes_NAZARII.pdf.
- facturare team: pay.py per-row net; indexación rows per client invoice (driver's indexed trips, invoice month), penalty rows per trip month from penalty invoices, pending penalties as a note; carried to the next open month if the invoice month was already closed; close_month records extras (pay_settlements.extras), cancelling frees them; old closed records untouched; company drivers / autónomo internacional unchanged. New Excel layout (OC, fecha, tractora, remolque, origen, destino, material, tn, €/t, €/t −8%, total, total −8%, IVA, cliente, nota). pay.js shows the same.
- Live copy Nov: Serhii 6,856.63 → 9,705.76 (+552 indexación, +2,297 penalties), other locals similar; Dec only rounding. 164 tests OK.

## 2026-12-14 · Client filter on Done invoices (committed and pushed, user OK)
- Manager: Billing > Done · invoices has a Client select (count + total of the chosen client). Checked in the browser on a live copy.
- Manager: the client filter is now a text box (typed, accent/case-insensitive), user asked. Committed and pushed.

## 2026-12-14 · "dataCheckCount is not defined" on start/refresh (committed and pushed, user OK)
- Manager: the page loads ~30 scripts at once; ThreadingHTTPServer backlog 5 refused some on Windows, so a script (today.js) was missing. Server.request_queue_size = 128; sw.js retries a failed GET once. Burst test 30 scripts x2 x10: 0 failures.

## 2026-12-14 · Trailer on Driver pay trips (committed and pushed, user OK)
- Manager: Driver pay screen shows tractor + trailer per trip; Excel of company drivers / autónomo internacional gets a Remolque column (local autónomos already had it). Test test_trailer_shown_for_every_pay_type; checked on a live copy.

## 2026-12-15 · Observations on the trip card, also after the invoice (committed and pushed, user OK)
- Manager: new orders.observations / _at / _by (internal, separate from dispatch notes so nothing reaches the DeCA, WhatsApp or penalizaciones); box on the order card for every status, POST /api/order-observations, stale card → 409, not printed. Invoice, pay and order version untouched. 166 tests OK; saved on invoiced 16084 in a live copy.

## 2026-12-15 · Billing > To collect (committed and pushed, user OK)
- Manager: new tab with the money to collect per invoice: Pending → Expired (red) by itself after the payment date, Charged by hand, any status can be changed. Payment date = agreed later (invoices.collect_due) > printed due_date > 30 days after the invoice date (marked as estimated). New columns pay_status, collect_due, charged_on, pay_by: the invoice and its PDF never change. Invoices still to collect are always listed (beyond the last 500). 167 tests OK; live copy: 48 invoices, 184,868.80 €.

## 2026-12-15 · Facturas rectificativas (committed and pushed, user OK)
- Manager: Billing > Done > "± Rectify": a rectificativa por diferencias (− or +) of a chosen invoice, series R + issuer's (RV-1-2026), reason and original number/date printed, same client/IVA/IRPF as the original, which never changes. Stored as invoices rows with rectifies_id, rectify_reason and a negative seq (the V numbering is untouched). Minus cannot exceed what is left; an invoice with rectificativas is deleted only after them. Counts in To collect (minus gets the original's payment date) and in Analytics (base of the trips). Driver pay does not change. 168 tests OK; form, lists and PDF checked on a live copy.

## 2026-12-15 · Billing > Payments: To collect + To pay (gastos) (committed and pushed, user OK)
- Manager: the To collect tab became Payments, with the sub-tabs To collect and To pay and the balance on top. To pay (expenses.py, static/js/expenses.js, tables expenses + expense_files): invoices received, typed by hand with PDF / photo (max 3 MB, 5 files, drop / choose / paste), supplier remembered (category, IVA %, days to pay), category, optional tractor, Pending → Expired by date, Paid with its day, duplicate warning (supplier + number). Files stay online; sync_photos.py also copies them to OneDrive "Facturi de plata/<month>". Not linked to Driver pay or Analytics. AI reading and email import left for later (user chose typed data).
- 171 tests OK; add, files, duplicate, paid and remembered supplier checked in the browser on a live copy.
