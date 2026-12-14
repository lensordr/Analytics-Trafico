# MalcomTrans – analiză completă și plan (14 decembrie 2026)

5 echipe au citit tot codul (~12.000 de linii) și o copie a datelor reale de azi. Nu s-a schimbat nimic.
Fiecare punct a fost reprodus pe o bază de test sau verificat de mine în cod. Nimic din plan nu e implementat: decizi tu ce facem.

Legendă: 💶 bani · 🚛 planificare · 📄 documente · 🔒 securitate · 🗂 date de bază · ⚙ robustețe

---

## Faza 0 – De corectat acum în datele reale (fără cod, cu tine)

| # | Ce | Exemple |
|---|---|---|
| 0.1 | 🚛 **1812MKN**: tractorul are E0309F, dar 16283 (azi, Lleida) e cu R9025BDR, care figurează „parcată la Barberà”. | 16225, 16226, 16283 |
| 0.2 | 🚛 **7054MND / R6945BCC**: 16162 e „In transit” din 4 dec. Schimbul de tractor din Barcelona e confirmat pe 9 dec fără tractor nou (remorca așteaptă încărcată acolo), dar 7054MND a mers mai departe cu aceeași remorcă pe 16204, 16219, 16220, 16242, 16243, iar 16278 e azi tot cu ea. Remorca apare în două locuri. | 16162, 16278 |
| 0.3 | 🚛 **16215**: remorca R5741BDH e parcată încărcată în Sant Vicenç din 12 dec, fără tractor; descărcarea e întârziată. | 16215 |
| 0.4 | 🚛 Alte 4 comenzi „In transit” de peste 3 zile. | 16193, 16194, 16216, 16269 |
| 0.5 | 💶 **13 curse din noiembrie (~21.300 €) au rămas nefacturate**, deși clienții lor au fost facturați pe a doua jumătate a lunii. | WT-17123 Tega ~3.750 €, WT-17138 Ferroglobe 3.258 €, WT-17126 Inoxcra 2.933 €, WT-17194, WT-17134, WT-17132, WT-17140, WT-17169, WT-17307, WT-17391, 16183, 16186, 16187 |
| 0.6 | 💶 7 curse Ferimet din 31 oct nefacturate (~971 €); 16148 (Recymet) nu are niciun preț. | 16176–16182, 16148 |
| 0.7 | 💶 V-628-2026 (factură de gastos): pusă pe **IASMI & SIMO TRANS SRL**, care e „Empresa”, nu autónomo; cu IVA 0 %, datată 30 nov, făcută pe 11 dec. Confirmă că e corectă. | V-628-2026 |
| 0.8 | 🗂 Clienți dublați care împart cursele între ei: Iberinox (id 141 și 599), Recymet (178, 195, 1020), Ferimet S.L. are un al doilea id nefolosit. LUSAX STAR scris în două feluri („LUSAX STAR, S.L” / „LUSAX STAR S.L”). | – |
| 0.9 | 🗂 5 comenzi anulate au opriri confirmate. | MT-2026-000001/2/4/5, WT-17302 |

---

## Faza 1 – Bani (cea mai mare prioritate)

1. 💶 **OC cu mai multe rute: fiecare șofer primește prețul întreg.**
   - Ce se întâmplă: Witruck pune prețul doar pe ruta care descarcă, iar linia comasată din Billing ia prețul de pe prima rută (deci „preț lipsă”). Când tastezi prețul, se salvează pe prima rută, iar Pay îl numără la ambii șoferi.
   - Exemplu: OC cu 900 € → 900 € pentru D1 + 900 € pentru D2.
   - Fix: linia OC ia prețul de pe ruta care are preț. În Pay, OC-ul are o singură sumă, împărțită pe rute după km, la fel ca la schimbul de tractor.
2. 💶 **Prețul total tastat pe comandă (price_eur) e ignorat în Billing și Pay când comanda are și tarif.**
   - Exemplu: comanda arată 1.500 €, dar se facturează 900 €.
   - Fix: totalul tastat are prioritate, ca în formularul comenzii.
3. 💶 **După ce închizi luna în Pay, greutatea sau prețul se mai pot schimba** (sau factura se anulează și se reface), iar plata deja închisă rămâne cu suma veche.
   - Fix: refuză schimbarea cu mesajul „anulează întâi închiderea lunii”.
4. 💶 **Excel-ul autónomos: la lunile închise, coloana „Peso kg” e goală.** Am greșit eu săptămâna trecută când ți-am spus că apare. Închiderea lunii nu salvează greutatea.
   - Fix: se salvează de acum înainte. Lunile deja închise rămân fără greutate.
5. 💶 **Suma fixă de 1.000 € (autónomo local) se scade de două ori** când o cursă trece de sfârșitul lunii.
   - Fix: se scade doar în luna în care începe o cursă.
6. 💶 **„sin penalización” în notițe e numărat ca 1 penalizare.**
   - Fix: fără număr scris = 0 (sau numărul îl tastezi tu).
7. 💶 **Tarif greșit ales automat:**
   - un tarif simplu A→C câștigă în fața tarifului exact A→B→C;
   - cu două tarife active pe aceeași rută (pe cursă și pe tonă) se ia cel mai nou, de exemplu 120 € în loc de 900 €;
   - Pay citește tariful de azi pentru cursele vechi fără preț, așa că o schimbare de tarif rescrie plata lunilor deschise;
   - deschizi Edit pe o comandă al cărei tarif a fost dezactivat → prețul se șterge sau se schimbă singur.
   - Fix: ruta exactă e preferată; tarifele cu două baze cer alegerea ta; Pay folosește prețul păstrat pe comandă; Edit nu mai atinge prețul dacă nu schimbi ruta.
8. 💶 **Protecție la dublă facturare:** două facturi pe aceleași curse cu ani diferiți la dată pot trece amândouă; două închideri de lună simultane pot da plată dublă.
   - Fix: o cursă se leagă de o factură doar dacă nu are deja una, iar o lună se poate închide o singură dată.
9. 💶 **Numele firmei de pe șofer e text liber.** O greșeală de scriere („Autonomo” / „Autónomo”) trimite cursele autónomo-ului pe seria MalcomTrans, fără niciun avertisment.
   - Fix: șoferul se leagă de firma din Carriers, nu de text.
10. 💶 **Factura de gastos:**
    - se poate alege ca emitent chiar autónomo-ul;
    - același taller poate fi scăzut din Pay și pus și pe factură.
    - Fix: emitentul e mereu MalcomTrans și apare un avertisment la taller.

## Faza 2 – Planificare: remorci și suprapuneri

1. 🚛 **Remorca încă încărcată nu mai poate fi „lăsată” automat.**
   - Ce se întâmplă acum: confirmi încărcarea unei curse cu altă remorcă → remorca veche e parcată acolo, chiar dacă e încă încărcată pe altă cursă sau pe drum (cazul 16225/16226).
   - Fix: refuz cu mesajul „R9025BDR e încă încărcată pe 16225 – confirmă descărcarea sau adaugă un Trailer swap”.
2. 🚛 **Avertisment la salvare când remorca se schimbă față de cursa anterioară a tractorului.**
   - Mesajul ar fi: „R9025BDR rămâne parcată la Barberà; 16283 o folosește încă”.
   - Formularul propune remorca și șoferul pe care tractorul le va avea la acea dată, nu pe cele de azi.
3. 🚛 **Suprapuneri.**
   - **Refuz:**
     - același tractor, la aceeași oră, cu remorci diferite (fizic imposibil);
     - același șofer pe două tractoare;
     - aceeași remorcă pe două tractoare, inclusiv la mutare/drag, la schimbarea ETA și înainte de un Trailer swap.
   - **Avertisment permanent ⚠ pe card** (nu doar un mesaj care dispare): același tractor cu aceeași remorcă (navetele locale paralele de la 08:00/09:00 pe care le faceți acum).
4. 🚛 **Ordinea confirmărilor pe tractor.**
   - Refuz o confirmare cu oră mai devreme decât ultima confirmare a tractorului pe altă cursă.
   - Refuz o oră din viitor (acum se poate confirma pentru 2031).
   - Avertisment dacă tractorul mai are o cursă pe drum neterminată.
5. 🚛 **Undo corect.**
   - Anularea confirmării primei încărcări pune la loc remorca de dinainte.
   - Anularea opririi de după un schimb de tractor anulează și preluarea remorcii.
6. 🚛 **Edit pe o comandă cu schimb de tractor nu mai pierde ora și tractorul care preia.**
7. 🚛 **Pagina Tractors.**
   - Schimbi remorca → remorca veche cere un loc (nu mai rămâne „nicăieri”).
   - Parchezi o remorcă → nu mai rămâne și pe tractor.
   - Schimbi șoferul → verifică suprapunerile.
8. 🚛 **Schimb de tractor confirmat fără tractor nou** (cazul 16162): remorca rămâne ocupată până o ia cineva; avertisment dacă o planifici altundeva.
9. 🚛 **Remorcă luată de pe alt tractor la confirmare** → mesaj „X2 era pe 2000AAA; acum 2000AAA nu are remorcă”.

## Faza 3 – Documente și linkuri

1. 📄 **DeCA:** schimbul de tractor apare ca „Descarga”, iar descărcarea reală rămâne fără kg; se tipărește doar primul tractor.
2. 📄 **DeCA din pagina șoferului:** pune locul de încărcare drept cargador, nu clientul.
3. 🔒 **Schimbi șoferul unei comenzi → linkul vechiului șofer merge în continuare**, iar noul șofer primește același link.
   - Fix: link nou la fiecare schimbare de șofer.
4. 🔒 **Pagina șoferului poate confirma altă oprire** dacă biroul a modificat comanda între timp.
   - Fix: se verifică locul opririi.
5. 🔒 **Oricine are linkul șoferului îi poate rescrie DNI/NIE-ul.**
   - Fix: se salvează doar dacă lipsește.

## Faza 4 – Date de bază

1. 🗂 **Refuz duplicate:** locuri cu aceeași firmă + oraș (sau același NIF) și șoferi cu același DNI.
2. 🗂 **Nu se mai poate arhiva un tractor sau o remorcă folosită într-un schimb planificat.**
3. 🗂 **Nu se mai poate redenumi alt loc** dacă e folosit ca oprire intermediară sau într-un tarif.
4. 🗂 **Coordonatele unui loc nu se mai șterg** când îl editezi dintr-un formular fără hartă.
5. 🗂 **Nu se mai poate dezactiva un șofer, tractor sau remorcă cu curse planificate.**
6. 🗂 **Doi dispeceri pe aceeași comandă:** cel care salvează al doilea nu mai șterge fără să știe schimbarea primului.
   - Fix: apare mesajul „s-a schimbat între timp, reîncarcă”.

## Faza 5 – Robustețe și reguli

1. ⚙ **O salvare reușită poate apărea ca eșuată** când două copii ale aplicației scriu în același timp (de exemplu Render și PC-ul din birou). Dacă salvezi din nou, poate ieși o comandă dublă.
2. ⚙ **Dacă Turso se blochează, toată aplicația online stă**, iar verificarea Render nu observă.
   - Fix: timeout + verificarea bazei de date în `/healthz`.
3. 🔒 **200 de parole greșite de oriunde blochează login-ul tuturor** pentru 15 minute.
   - Fix: limită pe utilizator și pe adresă.
4. ⚙ **Backup-ul zilnic există doar când PC-ul din birou are aplicația pornită.** Pozele CMR se golesc doar de pe PC.
   - Fix: un avertisment în aplicație când backup-ul sau copierea pozelor nu s-a făcut de X zile.
5. 📄 **Numerotarea facturilor** – întrebare pentru gestor:
   - Acum, la anulare, factura se șterge și numărul ei e refolosit de factura următoare, cu altă dată.
   - Se acceptă facturi cu dată mai veche decât ultima emisă.
   - De obicei, în Spania factura anulată rămâne și se face o rectificativă, iar numerele urmează ordinea datelor (VeriFactu).
   - Propunere: factura anulată rămâne în listă ca „Cancelled”, numărul se refolosește doar dacă alegi tu, și refuz o dată mai veche decât ultima factură.

---

## Ce propun

- **Faza 0:** acum, cu tine. Sunt corecții de date reale, nu de cod.
- **Faza 1 și Faza 2:** următoarele, în această ordine. Ele opresc pierderea de bani și remorcile „pierdute”. Fiecare punct e un commit separat, cu test, verificat pe o copie.
- **Faza 3–5:** după aceea.

**Decizii care îți aparțin:**
- La suprapuneri (2.3): refuz sau doar avertisment pentru navetele locale?
- La numerotarea facturilor (5.5): ce spune gestorul.

---

## Decizii (14 dec, utilizator)
- 2.3 Navete locale (același tractor, aceeași remorcă, ore suprapuse): **doar avertisment** (⚠ permanent pe card), nu refuz.
- 5.5 Numerotare: **rămâne cum e** – factura anulată se șterge, iar următoarea factură reia numărul ei, ca și cum nu s-ar fi facturat. Nu schimbăm nimic aici.
- 0.5 / 0.6 Curse din noiembrie/octombrie nefacturate: **le facturează biroul**, nu le atingem.
- 0.2 / 0.3 / 0.4 Curse nedescărcate (In transit): **nu le atingem**, pot fi întârziate.
- 0.1 1812MKN: **corectat pe live (14 dec)** – tractorul are R9025BDR (pleacă de la MalcomTrans Base), E0309F parcată la MalcomTrans (Base). Backup înainte: scratchpad backup-before-1812MKN-fix.db.
- 0.7 V-628-2026: **corectă** (confirmat de utilizator).
- 0.8 Clienți dublați / LUSAX: **rămân cum sunt** momentan.
- 0.9 Comenzi anulate cu opriri confirmate: nu s-a cerut nimic.
