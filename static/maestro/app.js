/* MalcomTrans — gestión de trabajadores, flota y datos de empresa sobre Turso (libSQL). */
(() => {
'use strict';
const CFG = window.MT_CONFIG || {};
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = v => v == null ? '' : String(v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const norm = s => String(s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
const store = {
  get(k, d) { try { const v = localStorage.getItem('mt_' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('mt_' + k, JSON.stringify(v)); } catch { } }
};

/* ---------- i18n (interfaz ES / RO; los nombres de campo quedan como en el Excel) ---------- */
const I18N = {
  es: {
    panel: 'Panel', trabajadores: 'Trabajadores', flota: 'Flota', empresa: 'Empresa', listas: 'Listas', historial: 'Historial',
    search: 'Buscar…', new: 'Nuevo', save: 'Guardar', cancel: 'Cancelar', delete: 'Eliminar', duplicate: 'Duplicar', export: 'Exportar Excel',
    refresh: 'Actualizar', synced: 'Sincronizado', syncing: 'Sincronizando…', syncErr: 'Sin conexión', all: 'Todos', onlyAlerts: 'Solo con avisos',
    records: 'registros', of: 'de', confirmDelete: '¿Eliminar este registro?', confirmDeleteTxt: 'Se eliminará para todos los usuarios. Podrás restaurarlo desde el Historial.',
    saved: 'Guardado', deleted: 'Eliminado', restored: 'Restaurado', required: 'Campo obligatorio', noResults: 'No hay resultados',
    conflictT: 'Otro usuario ha modificado este registro', conflictTxt: 'Mientras editabas, alguien guardó cambios en este registro. ¿Qué quieres hacer?',
    overwrite: 'Sobrescribir con lo mío', reload: 'Ver la versión actual',
    hello: 'Hola', upcoming: 'Próximos vencimientos', upcomingSub: 'Vencidos y próximos 60 días (solo activos)', summary: 'Resumen',
    byPuesto: 'Trabajadores activos por puesto', byTipo: 'Flota activa por tipo', today: 'hoy', inDays: 'en {n} días', agoDays: 'hace {n} días',
    wActive: 'Trabajadores activos', wExpired: 'Con documentos caducados', wSoon: 'Caducan en 1 mes', wVS: 'Falta consentimiento VS',
    fTract: 'Tractoras activas', fSemi: 'Semirremolques activos', fInsExp: 'Seguros vencidos', fInsSoon: 'Seguros en 1 mes', fItvExp: 'ITV caducadas', fItvSoon: 'ITV en 1 mes', fPrem: 'Primas anuales',
    whoAreYou: '¿Quién eres?', whoTxt: 'Tu nombre aparecerá en el historial de cambios, para que todos sepan quién modificó cada dato.', yourName: 'Tu nombre', start: 'Empezar',
    changeUser: 'Cambiar usuario', loading: 'Cargando datos…', lastMod: 'Modificado {t} por {u}', newRec: 'Nuevo registro', addValue: 'Añadir valor…', add: 'Añadir',
    addDato: 'Añadir dato', completed: '{a} de {b} completados', pending: 'Pendiente', when: 'Fecha', who: 'Usuario', table: 'Tabla', action: 'Acción', change: 'Cambio',
    restore: 'Restaurar', a_insert: 'Alta', a_update: 'Modificación', a_delete: 'Eliminación', a_import: 'Importación', a_restore: 'Restauración', a_baja: 'Baja', a_reactivacion: 'Reactivación',
    darBaja: 'Dar de baja', reactivar: 'Reactivar', bajaT: '¿Dar de baja a {n}?', bajaTxt: 'El trabajador NO se borra: queda en la lista como «Baja», con todos sus datos e historial, y se puede reactivar en cualquier momento.',
    fechaBaja: 'Fecha de baja', reactT: '¿Reactivar a {n}?', reactTxt: 'Vuelve a estar Activo. La baja anterior queda registrada en el Historial.', fechaAlta: 'Nueva fecha de alta',
    bajaOk: 'Trabajador dado de baja', reactOk: 'Trabajador reactivado',
    amazon: 'Amazon', amazon_viajes: 'Amazon', ajustes: 'Ajustes', t_pend: 'Datos Amazon', t_hist: 'Historial', t_com: 'Resumen Comisiones', t_col: 'Colaboradores',
    importAmz: 'Facturas Amazon', trips: 'viajes', selected: 'seleccionados', assign: 'Asignar factura…', bulkT: 'Asignar a {n} viajes',
    bulkTxt: 'Deja en blanco lo que no quieras cambiar. Con Estado = OK y todo completo, los viajes pasan a Historial.', noChange: '(sin cambio)',
    reabrir: 'Reabrir', a_reabrir: 'Reapertura', reopened: 'Viaje reabierto: vuelve a Datos Amazon', movedHist: 'Completo y OK → movido a Historial',
    okIncomplete: 'Estado OK, pero falta colaborador / factura / fecha fra: sigue en Datos Amazon', protectedTxt: 'Historial protegido. Para corregir algo pulsa «Reabrir»: el viaje vuelve a Datos Amazon.',
    dupT: 'Este VRID ya existe', dupTxt: 'Ya hay {n} viaje(s) con el VRID {v}. ¿Guardar igualmente?', saveAnyway: 'Guardar igualmente',
    impNoCols: 'No se han encontrado las columnas Load ID / Start Date / Gross Pay Amt (Excl. Tax). Revisa que sea el informe original de Amazon Relay.',
    impT: 'Factura Amazon: {f}', impTxt: '{n} viajes nuevos ({s}). {d} ya existían (en Datos Amazon o Historial) y se omiten.', impBtn: 'Importar', impDone: '{n} viajes importados',
    impNone: 'No hay viajes nuevos: los {d} del informe ya existían.', commPct: 'Comisión %', invoices: 'Facturas', commission: 'Comisión', billed: 'Facturado',
    commMonth: 'Comisión este mes', commYear: 'Comisión {y}', byColab: 'Comisión por colaborador', noColab: 'Sin colaborador', month: 'Mes', year: 'Año',
    amzPend: 'Viajes pendientes', amzPendEur: 'Importe pendiente', amzNoColab: 'Sin colaborador asignado', dupV: 'VRID duplicado', oddDate: 'Fecha sospechosa',
    lastInv: 'Última factura', delSelT: '¿Eliminar {n} viajes?', delSelTxt: 'Se pueden restaurar uno a uno desde el Historial de cambios.', missing: 'Falta',
    total: 'Total', tripsHist: 'Viajes en historial', inPend: 'En Datos Amazon', clearSel: 'Quitar selección', imported: 'Importados',
    logout: 'Cerrar sesión', logoutQ: '¿Cerrar la sesión en este dispositivo?',
    connErr: 'No se pudo conectar con la base de datos', theme: 'Tema claro / oscuro', lang: 'Limba: Română', shortcuts: 'Atajos: / buscar · N nuevo · Ctrl+S guardar · Esc cerrar',
    unsaved: 'Hay cambios sin guardar. ¿Cerrar igualmente?', close: 'Cerrar', discard: 'Descartar cambios', exporting: 'Generando Excel…', ok: 'OK', alerts: 'Avisos',
    listsTxt: 'Opciones de los desplegables. Eliminar una opción no cambia los registros que ya la usan.',
    autonomos: 'Autónomos', autonomo_tarjetas: 'Tarjeta combustible', autonomo_cargos: 'Cargo autónomo', autBack: 'Todos los autónomos', newAut: 'Nuevo autónomo',
    newCargo: 'Nuevo cargo', newCard: 'Añadir tarjeta', editData: 'Editar datos', cards: 'Tarjetas de combustible', noCards: 'Sin tarjetas registradas',
    toCollect: 'Pendiente de cobro', collected: 'Cobrado', chargesMonth: 'Cargos este mes', autPendCnt: 'Cargos pendientes', autActive: 'Autónomos activos',
    autDebtors: 'Autónomos con deuda', byType: 'Pendiente por tipo', onlyDebt: 'Solo con pendiente', charges: 'cargos', markPaid: 'Marcar cobrado', markPend: 'Marcar pendiente',
    paidT: 'Marcar {n} cargos como cobrados', paidTxt: 'Total {s}. Dejan de sumar en «Pendiente de cobro».', fechaCobro: 'Fecha de cobro', paidOk: '{n} cargos cobrados',
    pendOk: '{n} cargos vuelven a pendiente', delCargosT: '¿Eliminar {n} cargos?', bajaTxtA: 'El autónomo NO se borra: queda como «Baja» con sus tarjetas y cargos, y se puede reactivar en cualquier momento.',
    bajaOkA: 'Autónomo dado de baja', reactOkA: 'Autónomo reactivado', notes: 'Notas'
  },
  ro: {
    panel: 'Panou', trabajadores: 'Angajați', flota: 'Flotă', empresa: 'Firmă', listas: 'Liste', historial: 'Istoric',
    search: 'Caută…', new: 'Nou', save: 'Salvează', cancel: 'Anulează', delete: 'Șterge', duplicate: 'Duplică', export: 'Export Excel',
    refresh: 'Actualizează', synced: 'Sincronizat', syncing: 'Se sincronizează…', syncErr: 'Fără conexiune', all: 'Toate', onlyAlerts: 'Doar cu alerte',
    records: 'înregistrări', of: 'din', confirmDelete: 'Ștergi această înregistrare?', confirmDeleteTxt: 'Va fi ștearsă pentru toți utilizatorii. O poți restaura din Istoric.',
    saved: 'Salvat', deleted: 'Șters', restored: 'Restaurat', required: 'Câmp obligatoriu', noResults: 'Niciun rezultat',
    conflictT: 'Alt utilizator a modificat această înregistrare', conflictTxt: 'În timp ce editai, cineva a salvat modificări. Ce vrei să faci?',
    overwrite: 'Suprascrie cu ale mele', reload: 'Vezi versiunea actuală',
    hello: 'Salut', upcoming: 'Expirări apropiate', upcomingSub: 'Expirate și următoarele 60 de zile (doar activi)', summary: 'Rezumat',
    byPuesto: 'Angajați activi pe post', byTipo: 'Flotă activă pe tip', today: 'azi', inDays: 'în {n} zile', agoDays: 'acum {n} zile',
    wActive: 'Angajați activi', wExpired: 'Cu documente expirate', wSoon: 'Expiră în 1 lună', wVS: 'Lipsă consimțământ VS',
    fTract: 'Capete tractor active', fSemi: 'Semiremorci active', fInsExp: 'Asigurări expirate', fInsSoon: 'Asigurări în 1 lună', fItvExp: 'ITV expirate', fItvSoon: 'ITV în 1 lună', fPrem: 'Prime anuale',
    whoAreYou: 'Cine ești?', whoTxt: 'Numele tău va apărea în istoricul modificărilor, ca toată lumea să știe cine a modificat fiecare dată.', yourName: 'Numele tău', start: 'Începe',
    changeUser: 'Schimbă utilizatorul', loading: 'Se încarcă datele…', lastMod: 'Modificat {t} de {u}', newRec: 'Înregistrare nouă', addValue: 'Adaugă valoare…', add: 'Adaugă',
    addDato: 'Adaugă dată', completed: '{a} din {b} completate', pending: 'De completat', when: 'Data', who: 'Utilizator', table: 'Tabel', action: 'Acțiune', change: 'Modificare',
    restore: 'Restaurează', a_insert: 'Adăugare', a_update: 'Modificare', a_delete: 'Ștergere', a_import: 'Import', a_restore: 'Restaurare', a_baja: 'Baja (plecare)', a_reactivacion: 'Reactivare',
    darBaja: 'Dă de baja', reactivar: 'Reactivează', bajaT: 'Dai de baja pe {n}?', bajaTxt: 'Angajatul NU se șterge: rămâne în listă ca «Baja», cu toate datele și istoricul, și poate fi reactivat oricând.',
    fechaBaja: 'Data plecării (baja)', reactT: 'Reactivezi pe {n}?', reactTxt: 'Redevine Activ. Baja anterioară rămâne înregistrată în Istoric.', fechaAlta: 'Noua dată de angajare (alta)',
    bajaOk: 'Angajat dat de baja', reactOk: 'Angajat reactivat',
    amazon: 'Amazon', amazon_viajes: 'Amazon', ajustes: 'Setări', t_pend: 'Datos Amazon', t_hist: 'Historial', t_com: 'Resumen Comisiones', t_col: 'Colaboradores',
    importAmz: 'Facturas Amazon', trips: 'curse', selected: 'selectate', assign: 'Atribuie factura…', bulkT: 'Atribuie la {n} curse',
    bulkTxt: 'Lasă gol ce nu vrei să schimbi. Cu Estado = OK și totul completat, cursele trec în Istoric.', noChange: '(fără schimbare)',
    reabrir: 'Redeschide', a_reabrir: 'Redeschidere', reopened: 'Cursă redeschisă: revine în Datos Amazon', movedHist: 'Completă și OK → mutată în Historial',
    okIncomplete: 'Estado OK, dar lipsește colaboratorul / factura / data facturii: rămâne în Datos Amazon', protectedTxt: 'Historial protejat. Pentru corecturi apasă «Redeschide»: cursa revine în Datos Amazon.',
    dupT: 'VRID-ul există deja', dupTxt: 'Există deja {n} cursă/curse cu VRID-ul {v}. Salvezi oricum?', saveAnyway: 'Salvează oricum',
    impNoCols: 'Nu am găsit coloanele Load ID / Start Date / Gross Pay Amt (Excl. Tax). Verifică să fie raportul original din Amazon Relay.',
    impT: 'Factura Amazon: {f}', impTxt: '{n} curse noi ({s}). {d} existau deja (în Datos Amazon sau în Historial) și se sar.', impBtn: 'Importă', impDone: '{n} curse importate',
    impNone: 'Nicio cursă nouă: toate cele {d} din raport existau deja.', commPct: 'Comision %', invoices: 'Facturi', commission: 'Comision', billed: 'Facturat',
    commMonth: 'Comision luna aceasta', commYear: 'Comision {y}', byColab: 'Comision pe colaborator', noColab: 'Fără colaborator', month: 'Luna', year: 'Anul',
    amzPend: 'Curse în așteptare', amzPendEur: 'Sumă în așteptare', amzNoColab: 'Fără colaborator atribuit', dupV: 'VRID duplicat', oddDate: 'Dată suspectă',
    lastInv: 'Ultima factură', delSelT: 'Ștergi {n} curse?', delSelTxt: 'Se pot restaura una câte una din Istoric.', missing: 'Lipsește',
    total: 'Total', tripsHist: 'Curse în istoric', inPend: 'În Datos Amazon', clearSel: 'Deselectează', imported: 'Importate',
    logout: 'Ieșire din cont', logoutQ: 'Ieși din cont pe acest dispozitiv?',
    connErr: 'Nu s-a putut conecta la baza de date', theme: 'Temă luminoasă / întunecată', lang: 'Idioma: Español', shortcuts: 'Scurtături: / caută · N nou · Ctrl+S salvează · Esc închide',
    unsaved: 'Ai modificări nesalvate. Închizi oricum?', close: 'Închide', discard: 'Renunță la modificări', exporting: 'Se generează Excel…', ok: 'OK', alerts: 'Alerte',
    listsTxt: 'Opțiunile din listele derulante. Ștergerea unei opțiuni nu modifică înregistrările care o folosesc deja.',
    autonomos: 'Autónomos', autonomo_tarjetas: 'Card combustibil', autonomo_cargos: 'Cheltuială autonom', autBack: 'Toți autonomii', newAut: 'Autonom nou',
    newCargo: 'Cheltuială nouă', newCard: 'Adaugă card', editData: 'Editează datele', cards: 'Carduri de combustibil', noCards: 'Niciun card înregistrat',
    toCollect: 'De încasat', collected: 'Încasat', chargesMonth: 'Cheltuieli luna aceasta', autPendCnt: 'Cheltuieli neîncasate', autActive: 'Autonomi activi',
    autDebtors: 'Autonomi cu datorii', byType: 'De încasat pe tip', onlyDebt: 'Doar cu datorii', charges: 'cheltuieli', markPaid: 'Marchează încasat', markPend: 'Marchează neîncasat',
    paidT: 'Marchezi {n} cheltuieli ca încasate', paidTxt: 'Total {s}. Nu mai intră în «De încasat».', fechaCobro: 'Data încasării', paidOk: '{n} cheltuieli încasate',
    pendOk: '{n} cheltuieli redevin neîncasate', delCargosT: 'Ștergi {n} cheltuieli?', bajaTxtA: 'Autonomul NU se șterge: rămâne ca «Baja» cu cardurile și cheltuielile lui, și poate fi reactivat oricând.',
    bajaOkA: 'Autonom dat de baja', reactOkA: 'Autonom reactivat', notes: 'Note'
  }
};
const t = (k, p = {}) => (I18N[S.lang][k] ?? I18N.es[k] ?? k).replace(/\{(\w+)\}/g, (_, x) => p[x] ?? '');

/* ---------- Iconos ---------- */
const P = {
  panel: '<rect x="3" y="3" width="7" height="9" rx="2"/><rect x="14" y="3" width="7" height="5" rx="2"/><rect x="14" y="12" width="7" height="9" rx="2"/><rect x="3" y="16" width="7" height="5" rx="2"/>',
  trabajadores: '<circle cx="9" cy="8" r="4"/><path d="M2 21v-1a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v1"/><path d="M16 4a4 4 0 0 1 0 8M22 21v-1a6 6 0 0 0-4-5.6"/>',
  flota: '<path d="M1 6h13v10H1zM14 10h4l4 4v2h-8z"/><circle cx="5.5" cy="18" r="2"/><circle cx="17.5" cy="18" r="2"/>',
  empresa: '<path d="M3 21h18M5 21V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v16M15 9h2a2 2 0 0 1 2 2v10M9 7h2M9 11h2M9 15h2"/>',
  listas: '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3.5" cy="6" r="1"/><circle cx="3.5" cy="12" r="1"/><circle cx="3.5" cy="18" r="1"/>',
  historial: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  download: '<path d="M12 3v12m0 0 5-5m-5 5-5-5M4 21h16"/>', refresh: '<path d="M21 12a9 9 0 1 1-2.6-6.4L21 8"/><path d="M21 3v5h-5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>', trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/>', copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  moon: '<path d="M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z"/>', globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  alert: '<path d="M12 3 2 21h20L12 3z"/><path d="M12 10v4M12 17.5v.5"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  shield: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/>', check: '<path d="m5 12 5 5 9-10"/>', euro: '<path d="M18 7a7 7 0 1 0 0 10M4 10h10M4 14h10"/>',
  file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>', truck: '<path d="M1 6h13v10H1zM14 10h4l4 4v2h-8z"/><circle cx="5.5" cy="18" r="2"/><circle cx="17.5" cy="18" r="2"/>',
  amazon: '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="m3 8 9 5 9-5M12 13v8"/>',
  autonomos: '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="8" cy="11" r="2.5"/><path d="M4.5 16.5a4 4 0 0 1 7 0M14 10h5M14 14h3"/>',
  card: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20M6 15h4"/>', fuel: '<path d="M4 21V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v16M3 21h12M4 10h10M14 8l3 0 3 3v7a1.5 1.5 0 0 1-3 0v-3h-3"/>', upload: '<path d="M12 21V9m0 0 5 5m-5-5-5 5M4 3h16"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a7 7 0 0 1 16 0v1"/>', edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>', restore: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>'
};
const ic = (n, s = 18) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${P[n] || ''}</svg>`;

/* ---------- Fechas ---------- */
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseD = s => { if (!s) return null; const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; };
const addMonths = (d, n) => { const r = new Date(d.getFullYear(), d.getMonth() + n, 1); const last = new Date(r.getFullYear(), r.getMonth() + 1, 0).getDate(); r.setDate(Math.min(d.getDate(), last)); return r; };
const today = () => { const d = new Date(); d.setHours(0, 0, 0, 0); return d; };
const daysUntil = s => { const d = parseD(s); return d ? Math.round((d - today()) / 864e5) : null; };
const fmtD = s => { const d = parseD(s); return d ? `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()}` : ''; };
const dStatus = s => { const d = parseD(s); if (!d) return null; const t0 = today(); return d < t0 ? 'exp' : d <= addMonths(t0, 1) ? 'soon' : 'ok'; };
const relDays = n => n == null ? '' : n === 0 ? t('today') : n > 0 ? t('inDays', { n }) : t('agoDays', { n: -n });
const utc = s => s ? new Date(s.replace(' ', 'T') + 'Z') : null;
const fmtTs = s => { const d = utc(s); return d ? d.toLocaleString(S.lang === 'ro' ? 'ro-RO' : 'es-ES', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''; };
const money = v => v == null || v === '' ? '' : Number(v).toLocaleString('es-ES', { style: 'currency', currency: 'EUR' });

/* ---------- Turso (HTTP pipeline API) ---------- */
const toArg = v => v === null || v === undefined || v === '' ? { type: 'null' }
  : typeof v === 'number' ? (Number.isInteger(v) ? { type: 'integer', value: String(v) } : { type: 'float', value: v })
  : { type: 'text', value: String(v) };
const fromVal = v => !v || v.type === 'null' ? null : v.type === 'integer' ? Number(v.value) : v.value;
const db = {
  async pipeline(stmts) {
    const body = { requests: [...stmts.map(([sql, args = []]) => ({ type: 'execute', stmt: { sql, args: args.map(toArg) } })), { type: 'close' }] };
    // Online (/maestro/ en el servidor): el servidor reenvía a Turso y el token nunca llega al navegador.
    const r = CFG.proxy
      ? await fetch(CFG.proxy, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': CFG.csrf || '', 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      : await fetch(String(CFG.url).replace(/^libsql:/, 'https:') + '/v2/pipeline', {
        method: 'POST', headers: { Authorization: 'Bearer ' + CFG.token, 'Content-Type': 'application/json' }, body: JSON.stringify(body)
      });
    if (CFG.proxy && r.status === 401) { location.href = '/login'; throw new Error('Sesión caducada'); }
    if (CFG.proxy && r.status === 403) { location.reload(); throw new Error('Recarga la página'); }
    if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + (await r.text()).slice(0, 200));
    const j = await r.json();
    return j.results.slice(0, -1).map(res => {
      if (res.type === 'error') throw new Error(res.error.message);
      const x = res.response.result;
      return { rows: x.rows.map(row => Object.fromEntries(x.cols.map((c, i) => [c.name, fromVal(row[i])]))), affected: x.affected_row_count, lastId: x.last_insert_rowid == null ? null : Number(x.last_insert_rowid) };
    });
  }
};
const NOW_SQL = "strftime('%Y-%m-%d %H:%M:%f','now')";

/* ---------- Definición de tablas ---------- */
const F = (k, label, type = 'text', o = {}) => ({ k, label, type, ...o });
const DEF = {
  trabajadores: {
    key: 'nombre', defaults: { empresa: 'Malcom Trans', estado: 'Activo' },
    groups: [
      ['Datos personales', [F('nombre', 'Nombre y apellidos', 'text', { req: 1, wide: 1 }), F('dni', 'DNI / NIE'), F('fecha_nacimiento', 'Fecha nacimiento', 'date'), F('nacionalidad', 'Nacionalidad'), F('telefono', 'Teléfono')]],
      ['Contrato', [F('empresa', 'Empresa', 'select', { list: 'empresa' }), F('puesto', 'Puesto', 'select', { list: 'puesto' }), F('tipo_contrato', 'Tipo contrato', 'select', { list: 'tipo_contrato' }), F('fecha_alta', 'Fecha alta', 'date'), F('fecha_baja', 'Fecha baja', 'date'), F('estado', 'Estado', 'select', { list: 'estado_trabajador' })]],
      ['Conductor', [F('carnet_tipo', 'Carnet (tipo)', 'select', { list: 'carnet_tipo' }), F('cad_carnet', 'Caducidad carnet', 'date', { exp: 1 }), F('cad_cap', 'Caducidad CAP', 'date', { exp: 1 }), F('num_tacografo', 'Nº tarjeta tacógrafo'), F('cad_tacografo', 'Caducidad tacógrafo', 'date', { exp: 1 })]],
      ['PRL', [F('prl_formacion', 'Formación PRL (fecha)', 'date'), F('epis_entrega', 'Entrega EPIs (fecha)', 'date'), F('talla_ropa', 'Talla ropa'), F('talla_calzado', 'Talla calzado')]],
      ['Vigilancia de la salud', [F('vs_consent_entregado', 'Consentimiento entregado (fecha)', 'date'), F('vs_consent_firmado', 'Consentimiento firmado', 'select', { list: 'sino' }), F('vs_respuesta', 'Respuesta VS', 'select', { list: 'respuesta_vs' }), F('vs_fecha_reconocimiento', 'Fecha reconocimiento', 'date'), F('vs_resultado', 'Resultado', 'select', { list: 'resultado' }), F('prox_revision', 'Próxima revisión', 'calc', { exp: 1 })]],
      ['Observaciones', [F('observaciones', 'Observaciones', 'textarea', { full: 1 })]]
    ],
    cols: [['nombre', 'Nombre', 'strong'], ['dni', 'DNI / NIE'], ['empresa', 'Empresa'], ['puesto', 'Puesto'], ['estado', 'Estado', 'badge'], ['carnet_tipo', 'Carnet'],
      ['cad_carnet', 'Carnet', 'date'], ['cad_cap', 'CAP', 'date'], ['cad_tacografo', 'Tacógrafo', 'date'], ['prox_revision', 'Rev. médica', 'date'], ['issues', 'Avisos', 'issues']],
    filters: [['estado', 'Estado'], ['empresa', 'Empresa'], ['puesto', 'Puesto']]
  },
  flota: {
    key: 'matricula', defaults: { estado: 'Activo' },
    groups: [
      ['Vehículo', [F('matricula', 'Matrícula', 'text', { req: 1 }), F('tipo', 'Tipo', 'select', { list: 'tipo_vehiculo' }), F('estado', 'Estado', 'select', { list: 'estado_vehiculo' }), F('marca', 'Marca'), F('modelo', 'Modelo'), F('anio_matric', 'Año matric.')]],
      ['Uso', [F('tipo_mercancia', 'Tipo mercancía', 'text', { wide: 1 }), F('uso', 'Uso / ámbito', 'select', { list: 'uso' })]],
      ['Inspecciones', [F('prox_itv', 'Próxima ITV', 'date', { exp: 1 }), F('calibracion_taco', 'Calibración tacógrafo', 'date', { exp: 1 })]],
      ['Seguro', [F('aseguradora', 'Aseguradora', 'select', { list: 'aseguradora' }), F('num_poliza', 'Nº póliza'), F('coberturas', 'Coberturas'), F('venc_seguro', 'Venc. seguro', 'date', { exp: 1 }), F('prima_anual', 'Prima anual (€)', 'number')]],
      ['Licencia', [F('licencia', 'Licencia', 'text', { wide: 1 }), F('venc_licencia', 'Vencimiento licencia', 'date', { exp: 1 })]],
      ['Notas', [F('notas', 'Notas', 'textarea', { full: 1 })]]
    ],
    cols: [['matricula', 'Matrícula', 'strong'], ['tipo', 'Tipo'], ['marca', 'Marca'], ['modelo', 'Modelo'], ['estado', 'Estado', 'badge'], ['prox_itv', 'Próx. ITV', 'date'],
      ['aseguradora', 'Aseguradora'], ['venc_seguro', 'Venc. seguro', 'date'], ['dias_seguro', 'Días seguro', 'days'], ['prima_anual', 'Prima', 'money'], ['venc_licencia', 'Licencia', 'date'], ['issues', 'Avisos', 'issues']],
    filters: [['tipo', 'Tipo'], ['estado', 'Estado'], ['aseguradora', 'Aseguradora']]
  },
  empresa: {
    key: 'dato', defaults: {},
    groups: [['Dato', [F('seccion', 'Sección', 'select', { list: '_secciones' }), F('dato', 'Dato', 'text', { req: 1, wide: 1 }), F('valor', 'Valor', 'textarea', { full: 1 }), F('notas', 'Dónde está el documento / notas', 'textarea', { full: 1 }), F('orden', 'Orden', 'number')]]]
  }
};
DEF.amazon_viajes = {
  key: 'vrid', defaults: { estado: 'Pendiente' },
  groups: [
    ['Viaje', [F('vrid', 'VRID', 'text', { req: 1 }), F('fecha', 'FECHA', 'date'), F('importe', 'IMPORTE (sin IVA)', 'number')]],
    ['Facturación', [F('colaborador', 'COLABORADOR', 'select', { list: 'colaborador_amazon', wide: 1 }), F('num_factura', 'Nº Factura'), F('fecha_factura', 'Fecha fra', 'date'), F('estado', 'ESTADO', 'select', { list: 'estado_amazon' })]]
  ]
};
DEF.autonomos = {
  key: 'nombre', defaults: { estado: 'Activo' },
  groups: [
    ['Datos', [F('nombre', 'Nombre / razón social', 'text', { req: 1, wide: 1 }), F('nif', 'NIF / CIF'), F('telefono', 'Teléfono'), F('email', 'Email'), F('matricula', 'Matrícula(s)')]],
    ['Colaboración', [F('fecha_alta', 'Fecha alta', 'date'), F('fecha_baja', 'Fecha baja', 'date'), F('estado', 'Estado', 'select', { list: 'estado_trabajador' })]],
    ['Notas', [F('notas', 'Notas', 'textarea', { full: 1 })]]
  ]
};
DEF.autonomo_tarjetas = {
  key: 'numero', defaults: { estado: 'Activa' },
  groups: [['Tarjeta', [F('autonomo_id', 'Autónomo', 'fk'), F('numero', 'Nº tarjeta', 'text', { req: 1, wide: 1 }), F('proveedor', 'Proveedor', 'select', { list: 'proveedor_tarjeta' }),
    F('matricula', 'Matrícula'), F('caducidad', 'Caducidad', 'date', { exp: 1 }), F('estado', 'Estado', 'select', { list: 'estado_tarjeta' }), F('notas', 'Notas', 'textarea', { full: 1 })]]]
};
DEF.autonomo_cargos = {
  key: 'concepto', defaults: { estado: 'Pendiente' }, dupKeep: 1,
  groups: [
    ['Cargo', [F('autonomo_id', 'Autónomo', 'fk'), F('fecha', 'Fecha', 'date', { req: 1 }), F('tipo', 'Tipo', 'select', { list: 'tipo_cargo', req: 1 }), F('importe', 'Importe (€)', 'number', { req: 1 }),
      F('concepto', 'Concepto / qué se ha cambiado', 'text', { full: 1 }), F('tarjeta', 'Tarjeta combustible', 'select', { list: '_tarjetas' }), F('matricula', 'Matrícula')]],
    ['Cobro', [F('estado', 'Estado', 'select', { list: 'estado_cargo' }), F('fecha_cobro', 'Fecha cobro', 'date'), F('notas', 'Notas', 'textarea', { full: 1 })]]
  ]
};
const LIST_LABELS = { tipo_cargo: 'Tipo cargo (autónomos)', proveedor_tarjeta: 'Proveedor tarjeta', estado_tarjeta: 'Estado tarjeta', estado_cargo: 'Estado cargo', colaborador_amazon: 'Colaboradores Amazon', estado_amazon: 'Estado Amazon', empresa: 'Empresa', puesto: 'Puesto', tipo_contrato: 'Tipo contrato', estado_trabajador: 'Estado trabajador', sino: 'Sí / No', respuesta_vs: 'Respuesta VS', resultado: 'Resultado reconocimiento', carnet_tipo: 'Carnet (tipo)', tipo_vehiculo: 'Tipo vehículo', estado_vehiculo: 'Estado vehículo', aseguradora: 'Aseguradora', uso: 'Uso / ámbito' };
const allFields = tbl => DEF[tbl].groups.flatMap(g => g[1]);
const fieldLabel = (tbl, k) => (DEF[tbl] && allFields(tbl).find(f => f.k === k)?.label) || k;
const dbFields = tbl => allFields(tbl).filter(f => f.type !== 'calc').map(f => f.k);

/* ---------- Cálculos (equivalentes a las fórmulas del Excel) ---------- */
function calcT(r) {
  const rev = r.vs_fecha_reconocimiento ? iso(addMonths(parseD(r.vs_fecha_reconocimiento), 12)) : null;
  const x = { ...r, prox_revision: rev, active: r.estado === 'Activo' };
  const dates = [['Carnet', r.cad_carnet], ['CAP', r.cad_cap], ['Tacógrafo', r.cad_tacografo], ['Rev. médica', rev]].filter(d => d[1]);
  x.prox_caducidad = dates.map(d => d[1]).sort()[0] || null;
  x.issues = [];
  if (x.active) {
    for (const [l, d] of dates) { const s = dStatus(d); if (s !== 'ok') x.issues.push({ l, d, s }); }
    if (!r.vs_respuesta) x.issues.push({ l: 'Falta consentimiento VS', s: 'vs' });
  }
  x.level = x.issues.some(i => i.s === 'exp') ? 'exp' : x.issues.some(i => i.s === 'soon') ? 'soon' : '';
  return x;
}
function calcF(r) {
  const x = { ...r, active: r.estado === 'Activo', dias_seguro: daysUntil(r.venc_seguro) };
  x.issues = [];
  if (x.active) for (const [l, d] of [['ITV', r.prox_itv], ['Tacógrafo', r.calibracion_taco], ['Seguro', r.venc_seguro], ['Licencia', r.venc_licencia]]) {
    const s = dStatus(d); if (s && s !== 'ok') x.issues.push({ l, d, s });
  }
  x.level = x.issues.some(i => i.s === 'exp') ? 'exp' : x.issues.some(i => i.s === 'soon') ? 'soon' : '';
  return x;
}
/* Amazon: un viaje está "en Historial" cuando Estado = OK y tiene colaborador, nº factura y fecha fra
   (igual que la macro MoverAHistorial). Comisión = SUMIFS por colaborador + nº factura × %. */
function calcA(r) {
  const x = { ...r, importe: r.importe == null ? null : Number(r.importe) };
  const miss = [['colaborador', 'Colaborador'], ['num_factura', 'Nº Factura'], ['fecha_factura', 'Fecha fra']].filter(([k]) => !r[k]).map(m => m[1]);
  x.closed = r.estado === 'OK' && !miss.length;
  x.dup = (S.amzDups.get(r.vrid) || 0) > 1;
  const isOdd = s => { const d = parseD(s); return !!d && (d.getFullYear() < 2020 || d > addMonths(today(), 2)); };
  x.odd = isOdd(r.fecha); x.oddFra = isOdd(r.fecha_factura);
  x.issues = [];
  if (r.estado === 'OK' && miss.length) x.issues.push({ l: `${t('missing')}: ${miss.join(', ')}`, s: 'soon' });
  if (x.dup) x.issues.push({ l: t('dupV'), s: 'vs' });
  if (x.odd) x.issues.push({ l: t('oddDate'), d: r.fecha, s: 'exp' });
  if (x.oddFra) x.issues.push({ l: 'Fecha fra: ' + t('oddDate').toLowerCase(), d: r.fecha_factura, s: 'exp' });
  return x;
}
const rows = tbl => tbl === 'trabajadores' ? S.data.trabajadores.map(calcT) : tbl === 'flota' ? S.data.flota.map(calcF) : tbl === 'amazon_viajes' ? S.data.amazon_viajes.map(calcA) : S.data[tbl];
const pct = () => Number(String(S.data.ajustes.find(a => a.clave === 'amazon_comision_pct')?.valor ?? '4').replace(',', '.')) || 0;
function listValues(cat) {
  if (cat === '_secciones') return [...new Set(S.data.empresa.map(e => e.seccion).filter(Boolean))];
  if (cat === '_tarjetas') { const aid = S.drawer?.orig?.autonomo_id; return S.data.autonomo_tarjetas.filter(x => x.autonomo_id === aid).map(x => x.numero); }
  return S.data.listas.filter(l => l.categoria === cat).sort((a, b) => (a.orden ?? 0) - (b.orden ?? 0)).map(l => l.valor);
}

/* ---------- Estado ---------- */
const hashUser = decodeURIComponent((location.hash.match(/u=([^&]+)/) || [])[1] || '');
const S = {
  user: CFG.user || store.get('user', ''), lang: store.get('lang', 'es'), theme: store.get('theme', 'light'),
  view: store.get('view', 'panel'), data: { trabajadores: [], flota: [], empresa: [], listas: [], historial: [], amazon_viajes: [], ajustes: [], autonomos: [], autonomo_tarjetas: [], autonomo_cargos: [] },
  amzTab: store.get('amzTab', 'pend'), amzSel: new Set(), amzDups: new Map(), autId: null, autSel: new Set(),
  f: store.get('filters', {}), sort: store.get('sort', {}), q: {}, lastSync: null, syncState: 'busy', drawer: null
};
document.documentElement.dataset.theme = S.theme;

async function loadAll(quiet) {
  setSync('busy');
  try {
    const [tr, fl, em, li, hi, am, aj, au, at, ac] = await db.pipeline([
      ['SELECT * FROM trabajadores ORDER BY nombre COLLATE NOCASE'],
      ['SELECT * FROM flota ORDER BY tipo, matricula'],
      ['SELECT * FROM empresa ORDER BY orden, id'],
      ['SELECT * FROM listas ORDER BY categoria, orden, id'],
      ['SELECT * FROM historial ORDER BY id DESC LIMIT 400'],
      ['SELECT * FROM amazon_viajes ORDER BY fecha DESC, id DESC'],
      ['SELECT * FROM ajustes'],
      ['SELECT * FROM autonomos ORDER BY nombre COLLATE NOCASE'],
      ['SELECT * FROM autonomo_tarjetas ORDER BY id'],
      ['SELECT * FROM autonomo_cargos ORDER BY fecha DESC, id DESC']
    ]);
    Object.assign(S.data, { trabajadores: tr.rows, flota: fl.rows, empresa: em.rows, listas: li.rows, historial: hi.rows, amazon_viajes: am.rows, ajustes: aj.rows,
      autonomos: au.rows, autonomo_tarjetas: at.rows, autonomo_cargos: ac.rows });
    const cids = new Set(ac.rows.map(r => r.id)); S.autSel.forEach(id => { if (!cids.has(id)) S.autSel.delete(id); });
    S.amzDups = am.rows.reduce((m, r) => m.set(r.vrid, (m.get(r.vrid) || 0) + 1), new Map());
    const ids = new Set(am.rows.map(r => r.id)); S.amzSel.forEach(id => { if (!ids.has(id)) S.amzSel.delete(id); });
    S.lastSync = new Date(); setSync('ok');
    return true;
  } catch (e) {
    setSync('err'); if (!quiet) toast(t('connErr') + ': ' + e.message, 'err'); console.error(e); return false;
  }
}
function setSync(s) { S.syncState = s; paintSync(); }
function paintSync() {
  const el = $('#sync'); if (!el) return;
  const txt = S.syncState === 'busy' ? t('syncing') : S.syncState === 'err' ? t('syncErr') : `${t('synced')} ${S.lastSync ? S.lastSync.toLocaleTimeString(S.lang === 'ro' ? 'ro-RO' : 'es-ES', { hour: '2-digit', minute: '2-digit' }) : ''}`;
  el.innerHTML = `<span class="dot ${S.syncState === 'busy' ? 'busy' : S.syncState === 'err' ? 'err' : ''}"></span>${esc(txt)}`;
}

/* ---------- UI base ---------- */
function toast(msg, kind = '') {
  const box = $('#toasts'); const el = document.createElement('div');
  el.className = 'toast ' + kind; el.textContent = msg; box.appendChild(el);
  setTimeout(() => el.remove(), kind === 'err' ? 6000 : 2600);
}
function modal({ title, text = '', html = '', buttons, wide = false }) {
  return new Promise(res => {
    const m = document.createElement('div'); m.className = 'modal';
    m.innerHTML = `<div class="box ${wide ? 'wide' : ''}"><h3>${esc(title)}</h3>${text ? `<p>${esc(text)}</p>` : ''}${html}<div class="acts">${buttons.map((b, i) => `<button class="btn ${b.cls || ''}" data-i="${i}">${esc(b.label)}</button>`).join('')}</div></div>`;
    const done = v => { modal.inputs = Object.fromEntries($$('input,select', m).map(i => [i.id, i.value])); m.remove(); document.removeEventListener('keydown', key, true); res(v); };
    const key = e => { if (e.key === 'Escape') { e.stopPropagation(); done(null); } if (e.key === 'Enter' && m.querySelector('input')) { e.preventDefault(); done(buttons[buttons.length - 1].value); } };
    m.addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b) done(buttons[+b.dataset.i].value); else if (e.target === m) done(null); });
    document.addEventListener('keydown', key, true);
    document.body.appendChild(m); (m.querySelector('input') || m.querySelector('.btn:last-child')).focus();
  });
}
async function askUser(force) {
  if (CFG.user) { // online: el usuario es el de la cuenta con la que se ha entrado
    if (!force) return;
    const r = await modal({ title: CFG.user, text: t('logoutQ'), buttons: [{ label: t('cancel'), value: null }, { label: t('logout'), cls: 'danger', value: 'y' }] });
    if (r === 'y') location.href = '/logout';
    return;
  }
  if (S.user && !force) return;
  const html = `<div class="f" style="margin-bottom:18px"><label>${t('yourName')}</label><input class="f-in" id="uname" value="${esc(S.user || hashUser)}" autocomplete="name"></div>`;
  while (true) {
    const p = modal({ title: t('whoAreYou'), text: t('whoTxt'), html, buttons: [{ label: t('start'), cls: 'primary', value: 'ok' }] });
    const inp = $('#uname'); setTimeout(() => inp && inp.select(), 30);
    let val = ''; inp.addEventListener('input', () => val = inp.value); val = inp.value;
    const r = await p;
    if (r === null && S.user) return;
    if (val.trim()) { S.user = val.trim(); store.set('user', S.user); renderShell(); return; }
  }
}

function renderShell() {
  const nav = ['panel', 'trabajadores', 'flota', 'amazon', 'autonomos', 'empresa', 'listas', 'historial'];
  const pendA = rows('amazon_viajes').filter(r => !r.closed).length, pendC = S.data.autonomo_cargos.filter(isPend).length;
  const alertsT = rows('trabajadores').filter(r => r.level).length, alertsF = rows('flota').filter(r => r.level).length;
  $('#app').innerHTML = `
  <aside class="side">
    <div class="brand"><div class="logo">${ic('truck', 20)}</div><div><b>Malcom Trans</b><small>Excel Maestro · Turso</small></div></div>
    <nav class="nav">${nav.map((v, i) => `${i === 5 ? '<div class="sep"></div>' : ''}<button data-nav="${v}" class="${S.view === v ? 'on' : ''}">${ic(v)}<span>${t(v)}</span>${v === 'trabajadores' ? `<span class="cnt ${alertsT ? '' : 'zero'}">${alertsT}</span>` : v === 'flota' ? `<span class="cnt ${alertsF ? '' : 'zero'}">${alertsF}</span>` : v === 'amazon' ? `<span class="cnt info ${pendA ? '' : 'zero'}">${pendA}</span>` : v === 'autonomos' ? `<span class="cnt info ${pendC ? '' : 'zero'}" title="${t('autPendCnt')}">${pendC}</span>` : ''}</button>`).join('')}</nav>
    <div class="side-foot"><div id="sync" class="sync"></div><div>${t('shortcuts')}</div></div>
  </aside>
  <main class="main">
    <header class="top">
      <div><h1 id="title"></h1><div class="sub" id="subtitle"></div></div><div class="grow"></div>
      ${CFG.home ? `<a class="icon-btn" href="${esc(CFG.home)}" title="Daily Traking">${ic('truck')}</a>` : ''}
      <button class="icon-btn" data-act="refresh" title="${t('refresh')}">${ic('refresh')}</button>
      <button class="icon-btn" data-act="lang" title="${t('lang')}">${ic('globe')}</button>
      <button class="icon-btn" data-act="theme" title="${t('theme')}">${ic('moon')}</button>
      <button class="chip" data-act="user" title="${t('changeUser')}"><span class="avatar">${esc((S.user || '?').slice(0, 1).toUpperCase())}</span>${esc(S.user || '—')}</button>
    </header>
    <section class="content" id="content"></section>
  </main>`;
  paintSync(); renderView();
}

function renderView() {
  const c = $('#content'); if (!c) return;
  const sub = { panel: new Date().toLocaleDateString(S.lang === 'ro' ? 'ro-RO' : 'es-ES', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) };
  $('#title').textContent = t(S.view);
  $('#subtitle').textContent = sub[S.view] || '';
  const top = c.scrollTop;
  ({ panel: viewPanel, trabajadores: viewTable, flota: viewTable, amazon: viewAmazon, autonomos: viewAutonomos, empresa: viewEmpresa, listas: viewListas, historial: viewHistorial })[S.view](c);
  c.scrollTop = top;
}
function go(view, opts = {}) {
  S.view = view; store.set('view', view);
  if (opts.alerts != null) { S.f[view] = { ...(S.f[view] || {}), alerts: opts.alerts }; store.set('filters', S.f); }
  $$('.nav button').forEach(b => b.classList.toggle('on', b.dataset.nav === view));
  $('#content').scrollTop = 0; renderView();
}

/* ---------- Panel ---------- */
function viewPanel(c) {
  const T = rows('trabajadores').filter(r => r.active), FL = rows('flota').filter(r => r.active);
  const cnt = (arr, field, s) => arr.filter(r => dStatus(r[field]) === s).length;
  const kp = (label, val, icon, cls, nav, alerts) => `<div class="card kpi ${cls} ${val ? '' : 'zero'}" data-go="${nav}" ${alerts ? 'data-alerts="1"' : ''}><div class="lbl"><span class="ic">${ic(icon, 16)}</span>${esc(label)}</div><div class="val ${String(val).length > 10 ? 'sm' : ''}">${esc(val)}</div></div>`;
  const prem = FL.reduce((a, r) => a + (Number(r.prima_anual) || 0), 0);
  const upc = [];
  const lim = 60;
  for (const r of T) for (const [l, d] of [['Carnet', r.cad_carnet], ['CAP', r.cad_cap], ['Tacógrafo', r.cad_tacografo], ['Revisión médica', r.prox_revision]]) { const n = daysUntil(d); if (n != null && n <= lim) upc.push({ tbl: 'trabajadores', id: r.id, who: r.nombre, what: l, d, n }); }
  for (const r of FL) for (const [l, d] of [['ITV', r.prox_itv], ['Calibración tacógrafo', r.calibracion_taco], ['Seguro' + (r.aseguradora ? ' · ' + r.aseguradora : ''), r.venc_seguro], ['Licencia', r.venc_licencia]]) { const n = daysUntil(d); if (n != null && n <= lim) upc.push({ tbl: 'flota', id: r.id, who: r.matricula + (r.tipo ? ' · ' + r.tipo : ''), what: l, d, n }); }
  upc.sort((a, b) => a.n - b.n);
  const by = (arr, k) => Object.entries(arr.reduce((m, r) => (m[r[k] || '—'] = (m[r[k] || '—'] || 0) + 1, m), {})).sort((a, b) => b[1] - a[1]);
  const bars = list => { const mx = Math.max(1, ...list.map(x => x[1])); return `<div class="bars">${list.map(([k, v]) => `<div class="bar"><span>${esc(k)}</span><div class="tr"><div class="fill" style="width:${v / mx * 100}%"></div></div><b>${v}</b></div>`).join('')}</div>`; };
  c.innerHTML = `
  <div class="hello"><div><h2>${t('hello')}, ${esc((S.user || '').split(' ')[0])} 👋</h2><p>${T.length} ${t('trabajadores').toLowerCase()} · ${FL.length} ${t('flota').toLowerCase()} · ${upc.filter(u => u.n < 0).length} ${S.lang === 'ro' ? 'documente expirate' : 'documentos vencidos'}</p></div>
    <button class="btn" data-act="export">${ic('download', 16)}${t('export')}</button></div>
  <div class="kgroup">${t('trabajadores')}</div>
  <div class="kpis">
    ${kp(t('wActive'), T.length, 'trabajadores', 'green', 'trabajadores')}
    ${kp(t('wExpired'), T.filter(r => r.issues.some(i => i.s === 'exp')).length, 'alert', 'red', 'trabajadores', 1)}
    ${kp(t('wSoon'), T.filter(r => r.issues.some(i => i.s === 'soon')).length, 'clock', 'amber', 'trabajadores', 1)}
    ${kp(t('wVS'), T.filter(r => !r.vs_respuesta).length, 'shield', 'violet', 'trabajadores', 1)}
  </div>
  <div class="kgroup">${t('flota')}</div>
  <div class="kpis">
    ${kp(t('fTract'), FL.filter(r => r.tipo === 'Cabeza tractora').length, 'truck', 'green', 'flota')}
    ${kp(t('fSemi'), FL.filter(r => r.tipo === 'Semirremolque').length, 'truck', 'green', 'flota')}
    ${kp(t('fItvExp'), cnt(FL, 'prox_itv', 'exp'), 'alert', 'red', 'flota', 1)}
    ${kp(t('fItvSoon'), cnt(FL, 'prox_itv', 'soon'), 'clock', 'amber', 'flota', 1)}
    ${kp(t('fInsExp'), cnt(FL, 'venc_seguro', 'exp'), 'alert', 'red', 'flota', 1)}
    ${kp(t('fInsSoon'), cnt(FL, 'venc_seguro', 'soon'), 'clock', 'amber', 'flota', 1)}
    ${kp(t('fPrem'), money(prem).replace(/,\d\d/, ''), 'euro', '', 'flota')}
  </div>
  ${(() => {
    const A = rows('amazon_viajes'), P = A.filter(r => !r.closed), ym = iso(new Date()).slice(0, 7), y = ym.slice(0, 4);
    const comm = pre => A.filter(r => r.closed && (r.fecha_factura || '').startsWith(pre)).reduce((s, r) => s + (r.importe || 0), 0) * pct() / 100;
    const k = (label, val, icon, cls, tab) => `<div class="card kpi ${cls}" data-go="amazon" data-tab="${tab}"><div class="lbl"><span class="ic">${ic(icon, 16)}</span>${esc(label)}</div><div class="val ${String(val).length > 10 ? 'sm' : ''}">${esc(val)}</div></div>`;
    return `<div class="kgroup">Amazon</div><div class="kpis">
      ${k(t('amzPend'), P.length, 'amazon', P.length ? 'amber' : 'zero', 'pend')}
      ${k(t('amzPendEur'), money(P.reduce((s, r) => s + (r.importe || 0), 0)), 'euro', '', 'pend')}
      ${k(t('amzNoColab'), P.filter(r => !r.colaborador).length, 'alert', P.some(r => !r.colaborador) ? 'red' : 'zero', 'pend')}
      ${k(t('commMonth'), money(comm(ym)), 'euro', 'green', 'com')}
      ${k(t('commYear', { y }), money(comm(y)), 'euro', 'green', 'com')}
    </div>`;
  })()}
  ${(() => {
    const AU = autRows(), ym = iso(new Date()).slice(0, 7), deb = AU.filter(a => a.pendiente > 0), tot = r2(AU.reduce((s, a) => s + a.pendiente, 0));
    const k = (label, val, icon, cls) => `<div class="card kpi ${cls}" data-go="autonomos"><div class="lbl"><span class="ic">${ic(icon, 16)}</span>${esc(label)}</div><div class="val ${String(val).length > 10 ? 'sm' : ''}">${esc(val)}</div></div>`;
    return `<div class="kgroup">${t('autonomos')}</div><div class="kpis">
      ${k(t('autActive'), AU.filter(a => a.active).length, 'autonomos', 'green')}
      ${k(t('toCollect'), money(tot), 'euro', tot > 0 ? 'red' : 'zero')}
      ${k(t('autDebtors'), deb.length, 'alert', deb.length ? 'amber' : 'zero')}
      ${k(t('chargesMonth'), money(sumImp(S.data.autonomo_cargos.filter(x => (x.fecha || '').startsWith(ym)))), 'fuel', '')}
    </div>`;
  })()}
  <div class="grid2">
    <div class="card"><div class="card-h"><h3>${t('upcoming')}</h3><span class="b">${upc.length}</span></div>
      <div class="card-b"><div class="sub" style="color:var(--muted);font-size:12.5px;margin-bottom:6px">${t('upcomingSub')}</div>
      ${upc.length ? `<ul class="upc">${upc.map(u => { const s = u.n < 0 ? 'red' : u.n <= 31 ? 'amber' : 'blue'; return `<li data-open="${u.tbl}:${u.id}"><span class="ent">${ic(u.tbl === 'flota' ? 'truck' : 'user', 17)}</span><div><div class="who">${esc(u.who)}</div><div class="what">${esc(u.what)} · ${fmtD(u.d)}</div></div><span class="when"><span class="b ${s}">${esc(relDays(u.n))}</span></span></li>`; }).join('')}</ul>` : `<div class="empty">${ic('check', 28)}<br>${t('noResults')}</div>`}
      </div></div>
    <div style="display:flex;flex-direction:column;gap:16px">
      <div class="card"><div class="card-h"><h3>${t('byPuesto')}</h3></div><div class="card-b">${bars(by(T, 'puesto'))}</div></div>
      <div class="card"><div class="card-h"><h3>${t('byTipo')}</h3></div><div class="card-b">${bars(by(FL, 'tipo'))}</div></div>
    </div>
  </div>`;
}

/* ---------- Tablas (Trabajadores / Flota) ---------- */
const BADGE = { Activo: 'green', Baja: 'red', Vendido: 'red', Taller: 'amber', Parado: 'amber', Pendiente: 'amber', Cobrado: 'green', Activa: 'green', Bloqueada: 'red', Devuelta: '' };
function cell(r, [k, , type]) {
  const v = r[k];
  if (type === 'date') { const s = r.active ? dStatus(v) : null; return `<td><span class="d ${s && s !== 'ok' ? s : ''}" title="${esc(relDays(daysUntil(v)))}">${fmtD(v)}</span></td>`; }
  if (type === 'badge') return `<td>${v ? `<span class="b ${BADGE[v] || ''}">${esc(v)}</span>` : ''}</td>`;
  if (type === 'money') return `<td class="num">${money(v)}</td>`;
  if (type === 'days') { const s = !r.active || v == null ? '' : v < 0 ? 'exp' : v <= 31 ? 'soon' : ''; return `<td class="num"><span class="d ${s}">${v ?? ''}</span></td>`; }
  if (type === 'issues') return `<td><div class="issues">${r.issues.map(i => `<span class="b ${i.s === 'exp' ? 'red' : i.s === 'soon' ? 'amber' : 'violet'}" title="${esc(i.d ? fmtD(i.d) + ' · ' + relDays(daysUntil(i.d)) : '')}">${esc(i.l)}</span>`).join('') || (r.active ? '<span class="b green">OK</span>' : '')}</div></td>`;
  return `<td class="${type === 'strong' ? 'strong' : ''}" title="${esc(v)}">${esc(v)}</td>`;
}
function filtered(tbl) {
  const def = DEF[tbl], f = S.f[tbl] || {}, q = norm(S.q[tbl] || ''), sort = S.sort[tbl] || { k: def.key, dir: 1 };
  let list = rows(tbl).filter(r => def.filters.every(([k]) => !f[k] || (r[k] || '') === f[k]) && (!f.alerts || r.level || r.issues.length));
  if (q) list = list.filter(r => q.split(/\s+/).every(w => dbFields(tbl).some(k => norm(r[k]).includes(w))));
  const val = r => sort.k === 'issues' ? (r.level === 'exp' ? 0 : r.level === 'soon' ? 1 : r.issues.length ? 2 : 3) : r[sort.k];
  list.sort((a, b) => { const x = val(a), y = val(b); if (x == null || x === '') return 1; if (y == null || y === '') return -1; return (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'es', { numeric: true })) * sort.dir; });
  return list;
}
function viewTable(c) {
  const tbl = S.view, def = DEF[tbl], f = S.f[tbl] || {}, all = rows(tbl), sort = S.sort[tbl] || { k: def.key, dir: 1 };
  const opts = k => [...new Set([...all.map(r => r[k]).filter(Boolean)])].sort((a, b) => a.localeCompare(b, 'es'));
  c.innerHTML = `
  <div class="toolbar">
    <div class="search">${ic('search', 16)}<input id="q" placeholder="${t('search')}" value="${esc(S.q[tbl] || '')}"></div>
    ${def.filters.map(([k, l]) => `<select class="sel" data-filter="${k}"><option value="">${esc(l)}: ${t('all')}</option>${opts(k).map(o => `<option ${f[k] === o ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`).join('')}
    <label class="toggle"><input type="checkbox" data-filter="alerts" ${f.alerts ? 'checked' : ''}>${t('onlyAlerts')}</label>
    <span class="count" id="count"></span>
    <button class="btn" data-act="export">${ic('download', 16)}${t('export')}</button>
    <button class="btn primary" data-act="new">${ic('plus', 16)}${t('new')}</button>
  </div>
  <div class="card table-wrap"><table class="grid"><thead><tr>${def.cols.map(col => `<th data-sort="${col[0]}" class="${['money', 'days'].includes(col[2]) ? 'num' : ''}">${esc(col[1])}<span class="arr">${sort.k === col[0] ? (sort.dir > 0 ? '▲' : '▼') : ''}</span></th>`).join('')}</tr></thead><tbody id="tbody"></tbody></table></div>`;
  renderRows();
}
function renderRows() {
  const tbl = S.view, def = DEF[tbl], list = filtered(tbl), body = $('#tbody'); if (!body) return;
  body.innerHTML = list.length ? list.map(r => `<tr data-id="${r.id}" class="${r.level ? 'lv-' + r.level : ''} ${r.active ? '' : 'inactive'}">${def.cols.map(col => cell(r, col)).join('')}</tr>`).join('')
    : `<tr><td colspan="${def.cols.length}" class="empty">${t('noResults')}</td></tr>`;
  $('#count').textContent = `${list.length} ${t('of')} ${S.data[tbl].length} ${t('records')}`;
}

/* ---------- Amazon ---------- */
const AMZ_TABS = ['pend', 'hist', 'com', 'col'];
const fkey = () => S.view === 'amazon' ? 'amazon_' + S.amzTab : S.view === 'autonomos' ? (S.autId ? 'aut_cargos' : 'autonomos') : S.view;
const reRows = () => S.view === 'amazon' ? renderAmzRows() : S.view === 'autonomos' ? renderAutRows() : renderRows();
const sumImp = l => l.reduce((s, r) => s + (r.importe || 0), 0);
function amzRows(tab) {
  const k = 'amazon_' + tab, f = S.f[k] || {}, q = norm(S.q[k] || ''), sort = S.sort[k] || { k: 'fecha', dir: -1 };
  let l = rows('amazon_viajes').filter(r => tab === 'pend' ? !r.closed : r.closed);
  if (f.colaborador) l = l.filter(r => f.colaborador === '__none' ? !r.colaborador : r.colaborador === f.colaborador);
  if (f.mes) l = l.filter(r => (r.fecha || '').startsWith(f.mes));
  if (f.alerts) l = l.filter(r => r.issues.length);
  if (q) l = l.filter(r => q.split(/\s+/).every(w => ['vrid', 'colaborador', 'num_factura', 'estado'].some(c => norm(r[c]).includes(w)) || fmtD(r.fecha).includes(w) || String(r.importe ?? '').includes(w)));
  return sortBy(l, sort);
}
function sortBy(l, sort) {
  return l.sort((a, b) => { const x = a[sort.k], y = b[sort.k]; if (x == null || x === '') return 1; if (y == null || y === '') return -1; return (typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'es', { numeric: true })) * sort.dir; });
}
function amzInvoices() {
  const m = new Map();
  for (const r of rows('amazon_viajes').filter(r => r.closed)) {
    const key = r.colaborador + '||' + r.num_factura;
    const g = m.get(key) || { colaborador: r.colaborador, num_factura: r.num_factura, fecha_factura: r.fecha_factura, viajes: 0, importe: 0 };
    g.viajes++; g.importe += r.importe || 0; if ((r.fecha_factura || '') > (g.fecha_factura || '')) g.fecha_factura = r.fecha_factura;
    m.set(key, g);
  }
  const p = pct();
  return [...m.values()].map(g => ({ ...g, importe: Math.round(g.importe * 100) / 100, comision: Math.round(g.importe * p) / 100 }));
}
const AMZ_COLS = {
  pend: [['vrid', 'VRID'], ['fecha', 'FECHA', 'date'], ['importe', 'IMPORTE (sin IVA)', 'money'], ['colaborador', 'COLABORADOR'], ['num_factura', 'Nº Factura'], ['fecha_factura', 'Fecha fra', 'date'], ['estado', 'ESTADO', 'badge'], ['issues', 'Avisos', 'issues']],
  hist: [['vrid', 'VRID'], ['fecha', 'FECHA', 'date'], ['importe', 'IMPORTE (sin IVA)', 'money'], ['colaborador', 'COLABORADOR'], ['num_factura', 'Nº Factura'], ['fecha_factura', 'Fecha fra', 'date'], ['estado', 'ESTADO', 'badge'], ['issues', 'Avisos', 'issues']],
  com: [['colaborador', 'COLABORADOR'], ['num_factura', 'Nº Factura'], ['fecha_factura', 'Fecha fra', 'date'], ['importe', 'IMPORTE TOTAL', 'money'], ['comision', 'COMISIÓN (%)', 'money'], ['viajes', 'Viajes', 'int']],
  col: [['nombre', 'COLABORADOR'], ['viajes', 'Viajes en historial', 'int'], ['importe', 'Importe total', 'money'], ['comision', 'Comisión', 'money'], ['pend', 'En Datos Amazon', 'int'], ['ultima', 'Última factura', 'date']]
};
function amzCell(r, [k, , type]) {
  const v = r[k];
  if (k === 'vrid') return `<td class="strong">${esc(v)}${r.dup ? ` <span class="b violet" title="${t('dupV')}">×${S.amzDups.get(v)}</span>` : ''}</td>`;
  if (type === 'date') { const odd = (k === 'fecha' && r.odd) || (k === 'fecha_factura' && (r.oddFra || (r.comision != null && parseD(v) > addMonths(today(), 2)))); return `<td><span class="d ${odd ? 'exp' : ''}" ${odd ? `title="${t('oddDate')}"` : ''}>${fmtD(v)}</span></td>`; }
  if (type === 'money') return `<td class="num">${money(v)}</td>`;
  if (type === 'int') return `<td class="num">${v ?? ''}</td>`;
  if (type === 'badge') return `<td>${v ? `<span class="b ${v === 'OK' ? 'green' : 'amber'}">${esc(v)}</span>` : ''}</td>`;
  if (type === 'issues') return `<td><div class="issues">${(r.issues || []).map(i => `<span class="b ${i.s === 'exp' ? 'red' : i.s === 'soon' ? 'amber' : 'violet'}">${esc(i.l)}</span>`).join('')}</div></td>`;
  return `<td title="${esc(v)}">${esc(v)}</td>`;
}
const thHTML = (cols, sort) => cols.map(c => `<th data-sort="${c[0]}" class="${['money', 'int'].includes(c[2]) ? 'num' : ''}">${esc(c[1].replace('(%)', `(${pct()}%)`))}<span class="arr">${sort.k === c[0] ? (sort.dir > 0 ? '▲' : '▼') : ''}</span></th>`).join('');

function viewAmazon(c) {
  const tab = S.amzTab, k = 'amazon_' + tab, f = S.f[k] || {}, all = rows('amazon_viajes');
  const nPend = all.filter(r => !r.closed).length, nHist = all.length - nPend;
  const seg = `<div class="seg">${AMZ_TABS.map(x => `<button data-amztab="${x}" class="${x === tab ? 'on' : ''}">${t('t_' + x)}${x === 'pend' ? ` <span class="pill">${nPend}</span>` : x === 'hist' ? ` <span class="pill">${nHist}</span>` : ''}</button>`).join('')}</div>`;
  const colabs = [...new Set([...listValues('colaborador_amazon'), ...all.map(r => r.colaborador).filter(Boolean)])].sort((a, b) => a.localeCompare(b, 'es'));
  const colabSel = (none) => `<select class="sel" data-filter="colaborador"><option value="">Colaborador: ${t('all')}</option>${none ? `<option value="__none" ${f.colaborador === '__none' ? 'selected' : ''}>— ${t('noColab')}</option>` : ''}${colabs.map(o => `<option ${f.colaborador === o ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  const search = `<div class="search">${ic('search', 16)}<input id="q" placeholder="${t('search')}" value="${esc(S.q[k] || '')}"></div>`;
  let body = '';
  if (tab === 'pend' || tab === 'hist') {
    const months = [...new Set(all.filter(r => tab === 'pend' ? !r.closed : r.closed).map(r => (r.fecha || '').slice(0, 7)).filter(Boolean))].sort().reverse();
    const sort = S.sort[k] || { k: 'fecha', dir: -1 };
    body = `<div class="toolbar">${search}${colabSel(tab === 'pend')}
      <select class="sel" data-filter="mes"><option value="">${t('month')}: ${t('all')}</option>${months.map(m => `<option value="${m}" ${f.mes === m ? 'selected' : ''}>${m.slice(5)}/${m.slice(0, 4)}</option>`).join('')}</select>
      <label class="toggle"><input type="checkbox" data-filter="alerts" ${f.alerts ? 'checked' : ''}>${t('onlyAlerts')}</label>
      <span class="count" id="count"></span>
      ${tab === 'pend' ? `<button class="btn" data-act="importAmz">${ic('upload', 16)}${t('importAmz')}</button><button class="btn primary" data-act="new">${ic('plus', 16)}${t('new')}</button>` : `<button class="btn" data-act="export">${ic('download', 16)}${t('export')}</button>`}</div>
      ${tab === 'pend' ? `<div class="bulk" id="bulk"></div>` : `<p class="note">${ic('shield', 14)} ${t('protectedTxt')}</p>`}
      <div class="card table-wrap"><table class="grid amz"><thead><tr>${tab === 'pend' ? `<th class="ck" data-selall><input type="checkbox" tabindex="-1"></th>` : ''}${thHTML(AMZ_COLS[tab], sort)}</tr></thead><tbody id="tbody"></tbody><tfoot id="tfoot"></tfoot></table></div>`;
  } else if (tab === 'com') {
    const inv = amzInvoices(), years = [...new Set(inv.map(g => (g.fecha_factura || '').slice(0, 4)).filter(Boolean))].sort().reverse();
    const sort = S.sort[k] || { k: 'fecha_factura', dir: -1 };
    body = `<div class="toolbar">${search}${colabSel(false)}
      <select class="sel" data-filter="year"><option value="">${t('year')}: ${t('all')}</option>${years.map(y => `<option ${f.year === y ? 'selected' : ''}>${y}</option>`).join('')}</select>
      <label class="toggle">${t('commPct')} <input class="f-in pct" id="compct" type="number" step="0.1" min="0" value="${pct()}"></label>
      <span class="count" id="count"></span><button class="btn" data-act="export">${ic('download', 16)}${t('export')}</button></div>
      <div class="kpis" id="comkpis"></div>
      <div class="grid2 com"><div class="card table-wrap" style="max-height:calc(100vh - 330px)"><table class="grid"><thead><tr>${thHTML(AMZ_COLS.com, sort)}</tr></thead><tbody id="tbody"></tbody><tfoot id="tfoot"></tfoot></table></div>
      <div class="card"><div class="card-h"><h3>${t('byColab')}</h3></div><div class="card-b" id="combars"></div></div></div>`;
  } else {
    body = `<div class="toolbar"><form class="addrow" data-addlist="colaborador_amazon" style="max-width:460px;flex:1"><input class="f-in" placeholder="${t('addValue')}" required><button class="btn primary">${ic('plus', 14)}${t('add')}</button></form></div>
      <div class="card table-wrap"><table class="grid"><thead><tr>${thHTML(AMZ_COLS.col, S.sort[k] || { k: 'nombre', dir: 1 })}<th></th></tr></thead><tbody id="tbody"></tbody></table></div>`;
  }
  c.innerHTML = seg + body;
  renderAmzRows();
}
function renderAmzRows() {
  const tab = S.amzTab, k = 'amazon_' + tab, body = $('#tbody'); if (!body) return;
  const foot = $('#tfoot');
  if (tab === 'pend' || tab === 'hist') {
    const l = amzRows(tab), cols = AMZ_COLS[tab], pend = tab === 'pend';
    body.innerHTML = l.length ? l.map(r => `<tr data-id="${r.id}" class="${r.issues.some(i => i.s === 'exp') ? 'lv-exp' : r.issues.some(i => i.s === 'soon') ? 'lv-soon' : ''} ${S.amzSel.has(r.id) ? 'sel' : ''}">${pend ? `<td class="ck" data-sel="${r.id}"><input type="checkbox" tabindex="-1" ${S.amzSel.has(r.id) ? 'checked' : ''}></td>` : ''}${cols.map(c => amzCell(r, c)).join('')}</tr>`).join('')
      : `<tr><td colspan="${cols.length + 1}" class="empty">${t('noResults')}</td></tr>`;
    foot.innerHTML = `<tr>${pend ? '<td></td>' : ''}<td>${t('total')}</td><td></td><td class="num">${money(sumImp(l))}</td><td colspan="${cols.length - 3}"></td></tr>`;
    $('#count').textContent = `${l.length} ${t('trips')}`;
    if (pend) {
      const sel = l.filter(r => S.amzSel.has(r.id)), allSel = l.length && sel.length === l.length;
      const ck = $('[data-selall] input'); if (ck) { ck.checked = allSel; ck.indeterminate = sel.length > 0 && !allSel; }
      const n = S.amzSel.size, selRows = rows('amazon_viajes').filter(r => S.amzSel.has(r.id));
      $('#bulk').innerHTML = n ? `<b>${n} ${t('selected')}</b> · ${money(sumImp(selRows))}
        <button class="btn primary" data-act="bulkAssign">${ic('edit', 15)}${t('assign')}</button>
        <button class="btn danger" data-act="bulkDelete">${ic('trash', 15)}${t('delete')}</button>
        <button class="btn ghost" data-act="clearSel">${t('clearSel')}</button>` : '';
      $('#bulk').classList.toggle('on', n > 0);
    }
  } else if (tab === 'com') {
    const f = S.f[k] || {}, q = norm(S.q[k] || '');
    let l = amzInvoices();
    if (f.colaborador) l = l.filter(g => g.colaborador === f.colaborador);
    if (f.year) l = l.filter(g => (g.fecha_factura || '').startsWith(f.year));
    if (q) l = l.filter(g => q.split(/\s+/).every(w => norm(g.colaborador).includes(w) || norm(g.num_factura).includes(w)));
    sortBy(l, S.sort[k] || { k: 'fecha_factura', dir: -1 });
    body.innerHTML = l.map(g => `<tr data-inv="${esc(g.colaborador)}||${esc(g.num_factura)}" title="${t('t_hist')}">${AMZ_COLS.com.map(c => amzCell(g, c)).join('')}</tr>`).join('') || `<tr><td colspan="6" class="empty">${t('noResults')}</td></tr>`;
    const tot = l.reduce((s, g) => s + g.importe, 0), com = l.reduce((s, g) => s + g.comision, 0);
    foot.innerHTML = `<tr><td>${t('total')}</td><td></td><td></td><td class="num">${money(tot)}</td><td class="num">${money(com)}</td><td class="num">${l.reduce((s, g) => s + g.viajes, 0)}</td></tr>`;
    $('#count').textContent = `${l.length} ${t('invoices').toLowerCase()}`;
    const ym = iso(new Date()).slice(0, 7);
    const kc = (label, val, cls, icon) => `<div class="card kpi ${cls}" style="cursor:default"><div class="lbl"><span class="ic">${ic(icon, 16)}</span>${esc(label)}</div><div class="val ${String(val).length > 10 ? 'sm' : ''}">${esc(val)}</div></div>`;
    $('#comkpis').innerHTML = kc(t('billed'), money(tot), '', 'euro') + kc(t('commission'), money(com), 'green', 'euro') + kc(t('invoices'), l.length, '', 'file')
      + kc(t('commMonth'), money(amzInvoices().filter(g => (g.fecha_factura || '').startsWith(ym)).reduce((s, g) => s + g.comision, 0)), 'green', 'clock');
    const by = Object.entries(l.reduce((m, g) => (m[g.colaborador] = (m[g.colaborador] || 0) + g.comision, m), {})).sort((a, b) => b[1] - a[1]);
    const mx = Math.max(1, ...by.map(x => x[1]));
    $('#combars').innerHTML = `<div class="bars">${by.map(([n, v]) => `<div class="bar wide"><span title="${esc(n)}">${esc(n)}</span><div class="tr"><div class="fill" style="width:${v / mx * 100}%"></div></div><b>${money(v).replace(/,\d\d/, '')}</b></div>`).join('')}</div>`;
  } else {
    const all = rows('amazon_viajes'), inv = amzInvoices();
    const names = [...new Set([...listValues('colaborador_amazon'), ...all.map(r => r.colaborador).filter(Boolean)])];
    const listed = new Map(S.data.listas.filter(l => l.categoria === 'colaborador_amazon').map(l => [l.valor, l.id]));
    let l = names.map(n => { const h = all.filter(r => r.closed && r.colaborador === n), iv = inv.filter(g => g.colaborador === n);
      return { nombre: n, viajes: h.length, importe: Math.round(sumImp(h) * 100) / 100, comision: iv.reduce((s, g) => s + g.comision, 0), pend: all.filter(r => !r.closed && r.colaborador === n).length, ultima: iv.map(g => g.fecha_factura).sort().pop() || null }; });
    sortBy(l, S.sort[k] || { k: 'nombre', dir: 1 });
    body.innerHTML = l.map(r => `<tr data-colab="${esc(r.nombre)}">${AMZ_COLS.col.map(c => amzCell(r, c)).join('')}<td style="text-align:right">${listed.has(r.nombre) ? `<button class="icon-btn" data-dellist="${listed.get(r.nombre)}" title="${t('delete')}">${ic('trash', 15)}</button>` : ''}</td></tr>`).join('');
  }
}

/* Importar informe de Amazon Relay (equivalente a la macro ImportarAmazon) */
async function importAmazon(file) {
  try {
    await loadScript('https://cdnjs.cloudflare.com/ajax/libs/xlsx/0.18.5/xlsx.full.min.js');
    const wb = XLSX.read(await file.arrayBuffer(), { type: 'array' });
    const data = XLSX.utils.sheet_to_json(wb.Sheets[wb.SheetNames[0]], { header: 1, raw: true, defval: null });
    // cabecera: primera fila que contenga "Load ID" (por si la factura trae filas de título encima)
    const hn = h => String(h ?? '').trim().toLowerCase().replace(/\s+/g, ' ');
    const hi = Math.max(0, data.findIndex(r => (r || []).some(h => hn(h) === 'load id')));
    const head = (data[hi] || []).map(hn);
    const cV = head.indexOf('load id'), cF = head.indexOf('start date'), cI = head.indexOf('gross pay amt (excl. tax)');
    data.splice(0, hi);
    if (cV < 0 || cF < 0 || cI < 0) { await modal({ title: t('impT', { f: file.name }), text: t('impNoCols'), buttons: [{ label: t('ok'), cls: 'primary', value: 1 }] }); return; }
    const toDate = v => {
      if (v == null || v === '') return null;
      if (typeof v === 'number') { const d = XLSX.SSF.parse_date_code(v); return `${d.y}-${pad(d.m)}-${pad(d.d)}`; }
      const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(String(v).trim()); // MM/DD/YYYY HH:MM:SS UTC
      if (m) return `${m[3]}-${pad(m[1])}-${pad(m[2])}`;
      const m2 = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v)); return m2 ? m2[0] : null;
    };
    const toNum = v => typeof v === 'number' ? v : (v == null || isNaN(parseFloat(String(v).replace(/[^\d.,-]/g, '').replace(',', '.'))) ? 0 : parseFloat(String(v).replace(/[^\d.,-]/g, '').replace(',', '.')));
    const key = (v, f, i) => `${v}|${f}|${Number(i || 0).toFixed(2)}`;
    const seen = new Set(S.data.amazon_viajes.map(r => key(r.vrid, r.fecha, r.importe)));
    const nuevos = []; let dup = 0;
    for (const row of data.slice(1)) {
      const vrid = String(row[cV] ?? '').trim(); if (!vrid) continue;
      const fecha = toDate(row[cF]), importe = Math.round(toNum(row[cI]) * 100) / 100, kk = key(vrid, fecha, importe);
      if (seen.has(kk)) { dup++; continue; }
      seen.add(kk); nuevos.push([vrid, fecha, importe]);
    }
    if (!nuevos.length) { toast(t('impNone', { d: dup })); return; }
    const prev = `<div class="card table-wrap" style="max-height:300px;margin-bottom:16px;box-shadow:none"><table class="grid"><thead><tr><th>VRID</th><th>FECHA</th><th class="num">IMPORTE (sin IVA)</th></tr></thead><tbody>${nuevos.map(([v, f, im]) => `<tr><td class="strong">${esc(v)}</td><td>${fmtD(f)}</td><td class="num">${money(im)}</td></tr>`).join('')}</tbody></table></div>`;
    const r = await modal({ wide: true, title: t('impT', { f: file.name }), text: t('impTxt', { n: nuevos.length, s: money(nuevos.reduce((s, x) => s + x[2], 0)), d: dup }), html: prev,
      buttons: [{ label: t('cancel'), value: null }, { label: `${t('impBtn')} ${nuevos.length}`, cls: 'primary', value: 'y' }] });
    if (r !== 'y') return;
    setSync('busy');
    for (let i = 0; i < nuevos.length; i += 200) {
      await db.pipeline(nuevos.slice(i, i + 200).map(([v, f, im]) => [`INSERT INTO amazon_viajes (vrid,fecha,importe,estado,updated_at,updated_by) VALUES (?,?,?,'Pendiente',${NOW_SQL},?)`, [v, f, im, S.user]]));
    }
    await db.pipeline([hist('amazon_viajes', null, 'import', `${file.name}: ${t('impDone', { n: nuevos.length })} · ${dup} duplicados omitidos`, null)]);
    toast(t('impDone', { n: nuevos.length }), 'ok');
    await loadAll(); renderShell();
  } catch (e) { toast(e.message, 'err'); setSync('err'); }
}
async function bulkAssign() {
  const ids = [...S.amzSel]; if (!ids.length) return;
  const opts = (vals, extra = '') => `<option value="">${t('noChange')}</option>${extra}${vals.map(v => `<option>${esc(v)}</option>`).join('')}`;
  const html = `<div class="fgrid" style="grid-template-columns:1fr 1fr;margin-bottom:18px">
    <div class="f full"><label>Colaborador</label><select class="f-in" id="b_colaborador">${opts(listValues('colaborador_amazon'))}</select></div>
    <div class="f"><label>Nº Factura</label><input class="f-in" id="b_num_factura"></div>
    <div class="f"><label>Fecha fra</label><input class="f-in" type="date" id="b_fecha_factura"></div>
    <div class="f full"><label>Estado</label><select class="f-in" id="b_estado">${opts(listValues('estado_amazon'))}</select></div></div>`;
  const r = await modal({ title: t('bulkT', { n: ids.length }), text: t('bulkTxt'), html, buttons: [{ label: t('cancel'), value: null }, { label: t('save'), cls: 'primary', value: 'y' }] });
  if (r !== 'y') return;
  const set = {}; for (const c of ['colaborador', 'num_factura', 'fecha_factura', 'estado']) { const v = (modal.inputs['b_' + c] || '').trim(); if (v) set[c] = v; }
  if (!Object.keys(set).length) return;
  const cols = Object.keys(set);
  try {
    const vr = S.data.amazon_viajes.filter(x => S.amzSel.has(x.id)).map(x => x.vrid);
    await db.pipeline([[`UPDATE amazon_viajes SET ${cols.map(c => c + '=?').join(',')}, updated_at=${NOW_SQL}, updated_by=? WHERE id IN (${ids.map(() => '?').join(',')})`, [...cols.map(c => set[c]), S.user, ...ids]],
      hist('amazon_viajes', null, 'update', `${ids.length} ${t('trips')}: ${vr.slice(0, 8).join(', ')}${vr.length > 8 ? '…' : ''}`, Object.fromEntries(cols.map(c => [c, ['…', set[c]]])))]);
    S.amzSel.clear(); await loadAll();
    const moved = rows('amazon_viajes').filter(x => ids.includes(x.id) && x.closed).length;
    toast(moved ? `${t('saved')} · ${moved} → ${t('t_hist')}` : t('saved'), 'ok'); renderShell();
  } catch (e) { toast(e.message, 'err'); }
}
async function bulkDelete() {
  const sel = S.data.amazon_viajes.filter(x => S.amzSel.has(x.id)); if (!sel.length) return;
  const r = await modal({ title: t('delSelT', { n: sel.length }), text: t('delSelTxt'), buttons: [{ label: t('cancel'), value: null }, { label: t('delete'), cls: 'danger', value: 'y' }] });
  if (r !== 'y') return;
  try {
    for (let i = 0; i < sel.length; i += 100) {
      const ch = sel.slice(i, i + 100);
      await db.pipeline([[`DELETE FROM amazon_viajes WHERE id IN (${ch.map(() => '?').join(',')})`, ch.map(x => x.id)], ...ch.map(x => hist('amazon_viajes', x.id, 'delete', x.vrid, x))]);
    }
    S.amzSel.clear(); toast(t('deleted'), 'ok'); await loadAll(); renderShell();
  } catch (e) { toast(e.message, 'err'); }
}

/* ---------- Autónomos: ficha, tarjetas de combustible y cargos (lo que nos deben) ---------- */
const r2 = v => Math.round(v * 100) / 100;
const isPend = x => x.estado !== 'Cobrado';
const sumN = l => r2(l.reduce((s, x) => s + (Number(x.importe) || 0), 0));
const autName = id => S.data.autonomos.find(a => a.id === id)?.nombre || '—';
function autRows() {
  return S.data.autonomos.map(a => {
    const cs = S.data.autonomo_cargos.filter(x => x.autonomo_id === a.id), p = cs.filter(isPend);
    const tj = S.data.autonomo_tarjetas.filter(x => x.autonomo_id === a.id);
    return { ...a, active: a.estado !== 'Baja', cargos: cs, tarjetas: tj, n_tarj: tj.length, n_pend: p.length, pendiente: sumN(p), cobrado: sumN(cs.filter(x => !isPend(x))), ultimo: cs.map(x => x.fecha).filter(Boolean).sort().pop() || null };
  });
}
const AUT_COLS = [['nombre', 'Nombre', 'strong'], ['nif', 'NIF / CIF'], ['matricula', 'Matrícula'], ['telefono', 'Teléfono'], ['n_tarj', 'Tarjetas', 'int'], ['n_pend', 'Cargos pendientes', 'int'], ['pendiente', 'Pendiente de cobro', 'money'], ['ultimo', 'Último cargo', 'date'], ['estado', 'Estado', 'badge']];
const CARGO_COLS = [['fecha', 'Fecha', 'date'], ['tipo', 'Tipo'], ['concepto', 'Concepto'], ['tarjeta', 'Tarjeta'], ['importe', 'Importe', 'money'], ['estado', 'Estado', 'badge'], ['fecha_cobro', 'Cobrado el', 'date']];
function autCell(r, [k, , type]) {
  const v = r[k];
  if (type === 'date') return `<td>${fmtD(v)}</td>`;
  if (k === 'tarjeta') return `<td title="${esc(v)}">${v ? '•••• ' + esc(String(v).replace(/\s/g, '').slice(-4)) : ''}</td>`;
  if (type === 'money') return `<td class="num">${k === 'pendiente' && v > 0 ? `<b class="debt">${money(v)}</b>` : money(v)}</td>`;
  if (type === 'int') return `<td class="num">${v || ''}</td>`;
  if (type === 'badge') return `<td>${v ? `<span class="b ${BADGE[v] || ''}">${esc(v)}</span>` : ''}</td>`;
  return `<td class="${type === 'strong' ? 'strong' : k === 'concepto' ? 'clip' : ''}" title="${esc(v)}">${esc(v)}</td>`;
}
const tfootRow = (cols, vals, lead = '') => `<tr>${lead}${cols.map((c, i) => c[0] in vals ? (Array.isArray(vals[c[0]]) ? `<td>${vals[c[0]][0]}</td>` : `<td class="num">${vals[c[0]]}</td>`) : i === 0 ? `<td>${t('total')}</td>` : '<td></td>').join('')}</tr>`;
const kc = (label, val, cls, icon) => `<div class="card kpi ${cls}" style="cursor:default"><div class="lbl"><span class="ic">${ic(icon, 16)}</span>${esc(label)}</div><div class="val ${String(val).length > 10 ? 'sm' : ''}">${esc(val)}</div></div>`;

function viewAutonomos(c) {
  if (S.autId && !S.data.autonomos.some(a => a.id === S.autId)) S.autId = null;
  return S.autId ? viewAutDetail(c) : viewAutList(c);
}
function viewAutList(c) {
  const k = 'autonomos', f = S.f[k] || {}, AU = autRows(), ym = iso(new Date()).slice(0, 7), tot = r2(AU.reduce((s, a) => s + a.pendiente, 0));
  c.innerHTML = `
  <div class="kpis">${kc(t('autActive'), AU.filter(a => a.active).length, 'green', 'autonomos')}${kc(t('toCollect'), money(tot), tot > 0 ? 'red' : '', 'euro')}
    ${kc(t('autPendCnt'), S.data.autonomo_cargos.filter(isPend).length, '', 'file')}${kc(t('chargesMonth'), money(sumN(S.data.autonomo_cargos.filter(x => (x.fecha || '').startsWith(ym)))), '', 'fuel')}</div>
  <div class="toolbar">
    <div class="search">${ic('search', 16)}<input id="q" placeholder="${t('search')}" value="${esc(S.q[k] || '')}"></div>
    <select class="sel" data-filter="estado"><option value="">Estado: ${t('all')}</option>${['Activo', 'Baja'].map(o => `<option ${f.estado === o ? 'selected' : ''}>${o}</option>`).join('')}</select>
    <label class="toggle"><input type="checkbox" data-filter="debt" ${f.debt ? 'checked' : ''}>${t('onlyDebt')}</label>
    <span class="count" id="count"></span>
    <button class="btn" data-act="export">${ic('download', 16)}${t('export')}</button>
    <button class="btn primary" data-act="new">${ic('plus', 16)}${t('newAut')}</button>
  </div>
  <div class="card table-wrap"><table class="grid"><thead><tr>${thHTML(AUT_COLS, S.sort[k] || { k: 'nombre', dir: 1 })}</tr></thead><tbody id="tbody"></tbody><tfoot id="tfoot"></tfoot></table></div>`;
  renderAutRows();
}
function viewAutDetail(c) {
  const a = autRows().find(x => x.id === S.autId), k = 'aut_cargos', f = S.f[k] || {}, ym = iso(new Date()).slice(0, 7);
  const months = [...new Set(a.cargos.map(x => (x.fecha || '').slice(0, 7)).filter(Boolean))].sort().reverse();
  const tipos = [...new Set([...listValues('tipo_cargo'), ...a.cargos.map(x => x.tipo).filter(Boolean)])];
  const sel = (key, label, opts, fmt = o => o) => `<select class="sel" data-filter="${key}"><option value="">${label}: ${t('all')}</option>${opts.map(o => `<option value="${esc(o)}" ${f[key] === o ? 'selected' : ''}>${esc(fmt(o))}</option>`).join('')}</select>`;
  const byT = Object.entries(a.cargos.filter(isPend).reduce((m, x) => (m[x.tipo || '—'] = (m[x.tipo || '—'] || 0) + (Number(x.importe) || 0), m), {})).sort((p, q) => q[1] - p[1]);
  const mx = Math.max(1, ...byT.map(x => Math.abs(x[1])));
  c.innerHTML = `
  <div class="card aut-head">
    <button class="btn ghost" data-act="autBack">← ${t('autBack')}</button>
    <span class="ent">${ic('autonomos', 18)}</span>
    <div><h2>${esc(a.nombre)} ${a.estado ? `<span class="b ${BADGE[a.estado] || ''}">${esc(a.estado)}</span>` : ''}</h2>
      <div class="sub">${[a.nif, a.matricula, a.telefono, a.email].filter(Boolean).map(esc).join(' · ') || '&nbsp;'}</div></div>
    <div class="grow"></div>
    <button class="btn" data-act="autEdit">${ic('edit', 15)}${t('editData')}</button>
    <button class="btn primary" data-act="newCargo">${ic('plus', 16)}${t('newCargo')}</button>
  </div>
  <div class="kpis">${kc(t('toCollect'), money(a.pendiente), a.pendiente > 0 ? 'red' : 'green', 'euro')}${kc(t('autPendCnt'), a.n_pend, a.n_pend ? 'amber' : '', 'file')}
    ${kc(t('collected'), money(a.cobrado), 'green', 'check')}${kc(t('chargesMonth'), money(sumN(a.cargos.filter(x => (x.fecha || '').startsWith(ym)))), '', 'fuel')}</div>
  <div class="grid2 aut">
    <div style="min-width:0">
      <div class="toolbar"><div class="search">${ic('search', 16)}<input id="q" placeholder="${t('search')}" value="${esc(S.q[k] || '')}"></div>
        ${sel('tipo', 'Tipo', tipos)}${sel('estado', 'Estado', listValues('estado_cargo'))}${sel('mes', t('month'), months, m => m.slice(5) + '/' + m.slice(0, 4))}
        <span class="count" id="count"></span></div>
      <div class="bulk" id="bulk"></div>
      <div class="card table-wrap" style="max-height:calc(100vh - 400px);min-height:220px"><table class="grid"><thead><tr><th class="ck" data-cselall><input type="checkbox" tabindex="-1"></th>${thHTML(CARGO_COLS, S.sort[k] || { k: 'fecha', dir: -1 })}</tr></thead><tbody id="tbody"></tbody><tfoot id="tfoot"></tfoot></table></div>
    </div>
    <div style="display:flex;flex-direction:column;gap:16px;min-width:0">
      <div class="card"><div class="card-h"><h3>${t('cards')}</h3><div class="grow"></div><button class="btn" data-act="newCard">${ic('plus', 14)}${t('newCard')}</button></div>
        <div class="card-b"><div class="tcards">${a.tarjetas.map(x => `<div class="tcard ${x.estado && x.estado !== 'Activa' ? 'off' : ''}" data-open="autonomo_tarjetas:${x.id}"><span class="ent">${ic('card', 17)}</span>
          <div style="min-width:0"><b>${esc(x.numero)}</b><small>${[x.proveedor, x.matricula, x.caducidad ? 'cad. ' + fmtD(x.caducidad) : ''].filter(Boolean).map(esc).join(' · ')}</small></div><div class="grow"></div>
          ${x.estado ? `<span class="b ${BADGE[x.estado] || ''}">${esc(x.estado)}</span>` : ''}</div>`).join('') || `<div class="empty" style="padding:14px">${t('noCards')}</div>`}</div></div></div>
      <div class="card"><div class="card-h"><h3>${t('byType')}</h3></div><div class="card-b">${byT.length ? `<div class="bars">${byT.map(([n, v]) => `<div class="bar wide"><span title="${esc(n)}">${esc(n)}</span><div class="tr"><div class="fill" style="width:${Math.abs(v) / mx * 100}%"></div></div><b>${money(r2(v))}</b></div>`).join('')}</div>` : `<div class="empty" style="padding:14px">${ic('check', 22)}</div>`}</div></div>
      ${a.notas ? `<div class="card"><div class="card-h"><h3>${t('notes')}</h3></div><div class="card-b" style="white-space:pre-wrap">${esc(a.notas)}</div></div>` : ''}
    </div>
  </div>`;
  renderAutRows();
}
function autCargos() {
  const k = 'aut_cargos', f = S.f[k] || {}, q = norm(S.q[k] || '');
  let l = S.data.autonomo_cargos.filter(x => x.autonomo_id === S.autId).map(x => ({ ...x, importe: x.importe == null ? null : Number(x.importe) }));
  if (f.tipo) l = l.filter(x => x.tipo === f.tipo);
  if (f.estado) l = l.filter(x => (x.estado || 'Pendiente') === f.estado);
  if (f.mes) l = l.filter(x => (x.fecha || '').startsWith(f.mes));
  if (q) l = l.filter(x => q.split(/\s+/).every(w => ['tipo', 'concepto', 'tarjeta', 'matricula', 'notas', 'estado'].some(c => norm(x[c]).includes(w)) || fmtD(x.fecha).includes(w) || String(x.importe ?? '').includes(w)));
  return sortBy(l, S.sort[k] || { k: 'fecha', dir: -1 });
}
function renderAutRows() {
  const body = $('#tbody'), foot = $('#tfoot'); if (!body) return;
  if (!S.autId) {
    const k = 'autonomos', f = S.f[k] || {}, q = norm(S.q[k] || '');
    let l = autRows();
    if (f.estado) l = l.filter(r => (r.estado || 'Activo') === f.estado);
    if (f.debt) l = l.filter(r => r.pendiente > 0);
    if (q) l = l.filter(r => q.split(/\s+/).every(w => ['nombre', 'nif', 'matricula', 'telefono', 'email'].some(c => norm(r[c]).includes(w)) || r.tarjetas.some(x => norm(x.numero).replace(/\s/g, '').includes(w))));
    sortBy(l, S.sort[k] || { k: 'nombre', dir: 1 });
    body.innerHTML = l.map(r => `<tr data-aut="${r.id}" class="${r.active ? '' : 'inactive'}">${AUT_COLS.map(c => autCell(r, c)).join('')}</tr>`).join('')
      || `<tr><td colspan="${AUT_COLS.length}" class="empty">${S.data.autonomos.length ? t('noResults') : `${ic('autonomos', 28)}<br><br><button class="btn primary" data-act="new">${ic('plus', 15)}${t('newAut')}</button>`}</td></tr>`;
    foot.innerHTML = tfootRow(AUT_COLS, { n_pend: l.reduce((s, r) => s + r.n_pend, 0), pendiente: money(r2(l.reduce((s, r) => s + r.pendiente, 0))) });
    $('#count').textContent = `${l.length} ${t('of')} ${S.data.autonomos.length} ${t('records')}`;
    return;
  }
  const l = autCargos();
  body.innerHTML = l.map(x => `<tr data-id="${x.id}" data-tbl="autonomo_cargos" class="${S.autSel.has(x.id) ? 'sel' : ''} ${isPend(x) ? '' : 'paid'}"><td class="ck" data-csel="${x.id}"><input type="checkbox" tabindex="-1" ${S.autSel.has(x.id) ? 'checked' : ''}></td>${CARGO_COLS.map(c => autCell(x, c)).join('')}</tr>`).join('')
    || `<tr><td colspan="${CARGO_COLS.length + 1}" class="empty">${t('noResults')}</td></tr>`;
  const pend = sumN(l.filter(isPend));
  foot.innerHTML = tfootRow(CARGO_COLS, { importe: money(sumN(l)), concepto: [pend ? `<span class="debt">${t('pending')}: ${money(pend)}</span>` : ''] }, '<td></td>');
  $('#count').textContent = `${l.length} ${t('charges')}`;
  const selL = l.filter(x => S.autSel.has(x.id)), allSel = l.length && selL.length === l.length;
  const ck = $('[data-cselall] input'); if (ck) { ck.checked = allSel; ck.indeterminate = selL.length > 0 && !allSel; }
  const n = S.autSel.size, selR = S.data.autonomo_cargos.filter(x => S.autSel.has(x.id));
  $('#bulk').innerHTML = n ? `<b>${n} ${t('selected')}</b> · ${money(sumN(selR))}
    <button class="btn primary" data-act="markPaid">${ic('check', 15)}${t('markPaid')}</button>
    <button class="btn" data-act="markPend">${ic('restore', 15)}${t('markPend')}</button>
    <button class="btn danger" data-act="cargosDelete">${ic('trash', 15)}${t('delete')}</button>
    <button class="btn ghost" data-act="cargosClear">${t('clearSel')}</button>` : '';
  $('#bulk').classList.toggle('on', n > 0);
}
async function cargosEstado(estado) {
  const sel = S.data.autonomo_cargos.filter(x => S.autSel.has(x.id) && (x.estado || 'Pendiente') !== estado);
  if (!sel.length) { S.autSel.clear(); return renderAutRows(); }
  let fc = null;
  if (estado === 'Cobrado') {
    const r = await modal({ title: t('paidT', { n: sel.length }), text: t('paidTxt', { s: money(sumN(sel)) }),
      html: `<div class="f" style="margin-bottom:18px"><label>${t('fechaCobro')}</label><input class="f-in" type="date" id="fdate" value="${iso(new Date())}"></div>`,
      buttons: [{ label: t('cancel'), value: null }, { label: t('markPaid'), cls: 'primary', value: 'y' }] });
    if (r !== 'y') return;
    fc = modal.inputs.fdate || iso(new Date());
  }
  const ids = sel.map(x => x.id);
  try {
    await db.pipeline([[`UPDATE autonomo_cargos SET estado=?, fecha_cobro=?, updated_at=${NOW_SQL}, updated_by=? WHERE id IN (${ids.map(() => '?').join(',')})`, [estado, fc, S.user, ...ids]],
      hist('autonomo_cargos', null, 'update', `${autName(S.autId)}: ${ids.length} ${t('charges')} (${money(sumN(sel))})`, { estado: ['…', estado], fecha_cobro: ['…', fc] })]);
    S.autSel.clear(); toast(t(estado === 'Cobrado' ? 'paidOk' : 'pendOk', { n: ids.length }), 'ok'); await loadAll(); renderShell();
  } catch (e) { toast(e.message, 'err'); }
}
async function cargosDelete() {
  const sel = S.data.autonomo_cargos.filter(x => S.autSel.has(x.id)); if (!sel.length) return;
  const r = await modal({ title: t('delCargosT', { n: sel.length }), text: `${money(sumN(sel))} — ${t('delSelTxt')}`, buttons: [{ label: t('cancel'), value: null }, { label: t('delete'), cls: 'danger', value: 'y' }] });
  if (r !== 'y') return;
  try {
    await db.pipeline([[`DELETE FROM autonomo_cargos WHERE id IN (${sel.map(() => '?').join(',')})`, sel.map(x => x.id)], ...sel.map(x => hist('autonomo_cargos', x.id, 'delete', recName('autonomo_cargos', x), x))]);
    S.autSel.clear(); toast(t('deleted'), 'ok'); await loadAll(); renderShell();
  } catch (e) { toast(e.message, 'err'); }
}
function newCargo() {
  const au = S.data.autonomos.find(x => x.id === S.autId); if (!au) return;
  const tj = S.data.autonomo_tarjetas.filter(x => x.autonomo_id === au.id && (x.estado || 'Activa') === 'Activa');
  openDrawer('autonomo_cargos', null, { autonomo_id: au.id, fecha: iso(new Date()), estado: 'Pendiente', matricula: au.matricula || null, tarjeta: tj.length === 1 ? tj[0].numero : null });
}
const recName = (tbl, r) => tbl === 'autonomo_cargos' ? `${autName(r.autonomo_id)}: ${[r.tipo, r.concepto, money(r.importe)].filter(Boolean).join(' · ')}`
  : tbl === 'autonomo_tarjetas' ? `${autName(r.autonomo_id)}: ${r.numero}` : r[DEF[tbl].key];

/* ---------- Empresa ---------- */
function viewEmpresa(c) {
  const secs = [...new Set(S.data.empresa.map(e => e.seccion || '—'))];
  const done = S.data.empresa.filter(e => e.valor).length, tot = S.data.empresa.length;
  c.innerHTML = `
  <div class="toolbar"><div><b>${t('completed', { a: done, b: tot })}</b><div class="progress" style="margin-top:6px"><div style="width:${tot ? done / tot * 100 : 0}%"></div></div></div>
    <span class="count"></span><button class="btn" data-act="export">${ic('download', 16)}${t('export')}</button><button class="btn primary" data-act="new">${ic('plus', 16)}${t('addDato')}</button></div>
  ${secs.map(s => `<div class="card emp-sec"><div class="card-h"><h3>${esc(s)}</h3></div><div style="padding-top:8px">
    ${S.data.empresa.filter(e => (e.seccion || '—') === s).map(e => `<div class="emp-row" data-id="${e.id}"><span class="k">${esc(e.dato)}</span>
      <span class="v">${e.valor ? esc(e.valor) : `<span class="b amber">${t('pending')}</span>`}</span><span class="n">${esc(e.notas || '')}</span><span style="text-align:right;color:var(--muted)">${ic('edit', 16)}</span></div>`).join('')}
  </div></div>`).join('')}`;
}

/* ---------- Listas ---------- */
function viewListas(c) {
  const cats = [...new Set([...Object.keys(LIST_LABELS), ...S.data.listas.map(l => l.categoria)])];
  c.innerHTML = `<p style="color:var(--muted);margin:0 0 16px">${t('listsTxt')}</p><div class="lists">${cats.map(cat => `
    <div class="card"><div class="card-h"><h3>${esc(LIST_LABELS[cat] || cat)}</h3></div><div class="card-b">
      <div class="chips">${S.data.listas.filter(l => l.categoria === cat).sort((a, b) => (a.orden ?? 0) - (b.orden ?? 0)).map(l => `<span class="lchip">${esc(l.valor)}<button data-dellist="${l.id}" title="${t('delete')}">${ic('x', 12)}</button></span>`).join('')}</div>
      <form class="addrow" data-addlist="${esc(cat)}"><input class="f-in" placeholder="${t('addValue')}" required><button class="btn">${ic('plus', 14)}${t('add')}</button></form>
    </div></div>`).join('')}</div>`;
}

/* ---------- Historial ---------- */
function diffHTML(h) {
  let d; try { d = JSON.parse(h.detalle || 'null'); } catch { d = null; }
  if (!d || !['update', 'baja', 'reactivacion'].includes(h.accion)) return '';
  return `<div class="diff">${Object.entries(d).map(([k, [a, b]]) => `<div><b>${esc(fieldLabel(h.tabla, k))}:</b> <s>${esc(a ?? '∅')}</s> → <ins>${esc(b ?? '∅')}</ins></div>`).join('')}</div>`;
}
function viewHistorial(c) {
  const A = { insert: 'green', update: 'blue', delete: 'red', import: 'violet', restore: 'amber', baja: 'red', reactivacion: 'green' };
  c.innerHTML = `<div class="card table-wrap"><table class="grid hist"><thead><tr><th>${t('when')}</th><th>${t('who')}</th><th>${t('table')}</th><th>${t('action')}</th><th>${t('change')}</th><th></th></tr></thead><tbody>
  ${S.data.historial.map(h => `<tr data-hist="${h.id}"><td style="white-space:nowrap">${fmtTs(h.ts)}</td><td><span class="b">${esc(h.usuario)}</span></td><td>${esc(t(h.tabla) === h.tabla ? h.tabla : t(h.tabla))}</td>
    <td><span class="b ${A[h.accion] || ''}">${esc(t('a_' + h.accion))}</span></td><td><b>${esc(h.resumen || '')}</b>${diffHTML(h)}</td>
    <td>${h.accion === 'delete' && h.detalle ? `<button class="btn" data-restore="${h.id}">${ic('restore', 14)}${t('restore')}</button>` : ''}</td></tr>`).join('') || `<tr><td colspan="6" class="empty">${t('noResults')}</td></tr>`}
  </tbody></table></div>`;
}

/* ---------- Drawer (formulario) ---------- */
function fieldHTML(tbl, f, rec) {
  const v = rec[f.k] ?? '';
  const cls = `f ${f.wide ? 'wide' : ''} ${f.full ? 'full' : ''}`;
  const st = f.exp && v ? dStatus(v) : null, stc = st && st !== 'ok' && (rec.estado === 'Activo' || rec.estado === 'Activa' || tbl === 'empresa') ? st : '';
  const hint = f.exp && v ? `<span class="hint ${stc}">${esc(relDays(daysUntil(v)))}</span>` : '';
  const lab = `<label for="f_${f.k}">${esc(f.label)}${f.req ? ' <span class="req">*</span>' : ''}</label>`;
  if (f.type === 'fk') return `<input type="hidden" name="${f.k}" value="${esc(v)}">`;
  if (f.type === 'calc') return `<div class="${cls}">${lab}<div class="f-ro ${stc ? 'f-in ' + stc : ''}">${fmtD(v) || '—'}</div>${hint}</div>`;
  if (f.type === 'select') {
    const vals = listValues(f.list); if (v && !vals.includes(v)) vals.push(v);
    return `<div class="${cls}">${lab}<select class="f-in" id="f_${f.k}" name="${f.k}"><option value=""></option>${vals.map(o => `<option ${o === v ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select></div>`;
  }
  if (f.type === 'textarea') return `<div class="${cls}">${lab}<textarea class="f-in" id="f_${f.k}" name="${f.k}">${esc(v)}</textarea></div>`;
  const type = f.type === 'number' ? 'number" step="0.01' : f.type;
  return `<div class="${cls}">${lab}<input class="f-in ${stc}" id="f_${f.k}" name="${f.k}" type="${type}" value="${esc(v)}" ${f.req ? 'required' : ''} autocomplete="off">${hint}</div>`;
}
function openDrawer(tbl, id, preset) {
  const raw = id ? S.data[tbl].find(r => r.id === id) : { ...DEF[tbl].defaults, ...(preset || {}) };
  if (!raw) return;
  const rec = tbl === 'trabajadores' ? calcT(raw) : tbl === 'flota' ? calcF(raw) : tbl === 'amazon_viajes' ? calcA(raw) : raw;
  const ro = tbl === 'amazon_viajes' && id && rec.closed; // historial Amazon protegido
  S.drawer = { tbl, id: id || null, orig: raw };
  const title = !id ? t('newRec') : tbl === 'autonomo_cargos' ? [rec.tipo, money(rec.importe)].filter(Boolean).join(' · ') : rec[DEF[tbl].key];
  const issues = rec.issues || [];
  const d = $('#drawer');
  d.innerHTML = `<div class="scrim" data-act="close"></div><div class="panel">
    <div class="dh"><span class="ent">${ic(tbl === 'flota' ? 'truck' : tbl === 'empresa' ? 'empresa' : tbl === 'amazon_viajes' ? 'amazon' : tbl === 'autonomos' ? 'autonomos' : tbl === 'autonomo_tarjetas' ? 'card' : tbl === 'autonomo_cargos' ? 'fuel' : 'user', 18)}</span><div><h2>${esc(title)}</h2><div class="sub">${t(tbl)}${rec.autonomo_id ? ' · ' + esc(autName(rec.autonomo_id)) : ''}${rec.estado ? ' · ' + esc(rec.estado) : ''}</div></div>
      <div style="flex:1"></div><button class="icon-btn" data-act="close" title="${t('close')} (Esc)">${ic('x')}</button></div>
    <form class="db" id="form" novalidate>
      ${ro ? `<p class="note" style="margin-top:14px">${ic('shield', 14)} ${t('protectedTxt')}</p>` : ''}
      ${issues.length ? `<div class="alerts">${issues.map(i => `<span class="b ${i.s === 'exp' ? 'red' : i.s === 'soon' ? 'amber' : 'violet'}">${ic('alert', 13)}${esc(i.l)}${i.d ? ' · ' + fmtD(i.d) : ''}</span>`).join('')}</div>` : ''}
      ${DEF[tbl].groups.map(([g, fs]) => `<fieldset><legend>${esc(g)}</legend><div class="fgrid">${fs.map(f => fieldHTML(tbl, f, rec)).join('')}</div></fieldset>`).join('')}
    </form>
    <div class="df"><span class="meta">${id && raw.updated_at ? esc(t('lastMod', { t: fmtTs(raw.updated_at), u: raw.updated_by || '—' })) : ''}</span>
      ${ro ? `<button class="btn" data-act="close">${t('close')}</button><button class="btn primary" data-act="reabrir">${ic('restore', 15)}${t('reabrir')}</button>` : `
      ${id ? `${['trabajadores', 'autonomos'].includes(tbl)
        ? (raw.estado === 'Baja' ? `<button class="btn" data-act="reactivar" style="color:var(--green)">${ic('restore', 15)}${t('reactivar')}</button>` : `<button class="btn danger" data-act="baja">${ic('user', 15)}${t('darBaja')}</button>`)
        : `<button class="btn danger" data-act="delete">${ic('trash', 15)}${t('delete')}</button>`}${['trabajadores', 'flota', 'amazon_viajes', 'autonomo_cargos'].includes(tbl) ? `<button class="btn" data-act="dup">${ic('copy', 15)}${t('duplicate')}</button>` : ''}` : ''}
      <button class="btn" data-act="close">${t('cancel')}</button><button class="btn primary" data-act="save">${ic('check', 15)}${t('save')}</button>`}</div>
  </div>`;
  if (ro) $$('#form .f-in').forEach(e => { e.disabled = true; });
  d.classList.add('open');
  setTimeout(() => { const first = $('#form .f-in'); if (first && !id) first.focus(); }, 0);
}
function formValues() {
  const { tbl } = S.drawer, out = {};
  for (const f of allFields(tbl)) {
    if (f.type === 'calc') continue;
    const el = $(`#form [name="${f.k}"]`); if (!el) continue;
    let v = el.value.trim();
    out[f.k] = v === '' ? null : f.type === 'number' || f.type === 'fk' ? Number(v) : v;
  }
  return out;
}
function changes() {
  const { orig } = S.drawer, vals = formValues(), diff = {};
  for (const [k, v] of Object.entries(vals)) { const o = orig[k] ?? null; if (String(o ?? '') !== String(v ?? '')) diff[k] = [o, v]; }
  return { vals, diff };
}
async function closeDrawer(force) {
  if (!S.drawer) return;
  if (!force && Object.keys(changes().diff).length) {
    const r = await modal({ title: t('unsaved'), buttons: [{ label: t('cancel'), value: null }, { label: t('discard'), cls: 'danger', value: 'y' }] });
    if (r !== 'y') return;
  }
  S.drawer = null; $('#drawer').classList.remove('open'); $('#drawer').innerHTML = '';
}
const hist = (tabla, id, accion, resumen, detalle) => ['INSERT INTO historial (usuario,tabla,registro_id,accion,resumen,detalle) VALUES (?,?,?,?,?,?)', [S.user, tabla, id, accion, resumen, detalle == null ? null : JSON.stringify(detalle)]];

function setField(k, v) {
  const el = $(`#form [name="${k}"]`); if (!el) return;
  if (el.tagName === 'SELECT' && v && ![...el.options].some(o => o.value === v)) el.add(new Option(v, v));
  el.value = v ?? '';
}
async function bajaReactivar(kind) {
  const { orig } = S.drawer, n = orig.nombre, baja = kind === 'baja';
  const html = `<div class="f" style="margin-bottom:18px"><label>${t(baja ? 'fechaBaja' : 'fechaAlta')}</label><input class="f-in" type="date" id="fdate" value="${iso(new Date())}"></div>`;
  const r = await modal({ title: t(baja ? 'bajaT' : 'reactT', { n }), text: t(baja ? (S.drawer.tbl === 'autonomos' ? 'bajaTxtA' : 'bajaTxt') : 'reactTxt'), html,
    buttons: [{ label: t('cancel'), value: null }, { label: t(baja ? 'darBaja' : 'reactivar'), cls: baja ? 'danger' : 'primary', value: 'y' }] });
  if (r !== 'y') return;
  const d = modal.inputs.fdate || iso(new Date());
  if (baja) { setField('estado', 'Baja'); setField('fecha_baja', d); }
  else { setField('estado', 'Activo'); setField('fecha_alta', d); setField('fecha_baja', ''); }
  return save(false, baja ? 'baja' : 'reactivacion');
}
async function save(force, accion = 'update') {
  const { tbl, id, orig } = S.drawer;
  if (tbl === 'autonomo_cargos') { const e = $('#form [name="estado"]'), fc = $('#form [name="fecha_cobro"]'); if (e && fc && e.value === 'Cobrado' && !fc.value) fc.value = iso(new Date()); }
  const { vals, diff } = changes();
  const miss = allFields(tbl).filter(f => f.req && !vals[f.k]);
  if (miss.length) { const el = $(`#form [name="${miss[0].k}"]`); el.classList.add('exp'); el.focus(); toast(`${miss[0].label}: ${t('required')}`, 'err'); return; }
  const name = recName(tbl, { ...orig, ...vals });
  if (tbl === 'amazon_viajes' && !force && accion === 'update' && (!id || orig.vrid !== vals.vrid)) {
    const n = S.data.amazon_viajes.filter(x => x.vrid === vals.vrid && x.id !== id).length;
    if (n) {
      const r = await modal({ title: t('dupT'), text: t('dupTxt', { n, v: vals.vrid }), buttons: [{ label: t('cancel'), value: null }, { label: t('saveAnyway'), cls: 'primary', value: 'y' }] });
      if (r !== 'y') return;
    }
  }
  const btn = $('[data-act="save"],[data-act="reabrir"]') || {}; btn.disabled = true;
  try {
    if (!id) {
      const cols = Object.keys(vals);
      const [res] = await db.pipeline([[`INSERT INTO ${tbl} (${cols.join(',')},updated_at,updated_by) VALUES (${cols.map(() => '?').join(',')},${NOW_SQL},?)`, [...cols.map(k => vals[k]), S.user]]]);
      await db.pipeline([hist(tbl, res.lastId, 'insert', name, vals)]);
      if (tbl === 'autonomos') { S.autId = res.lastId; S.autSel.clear(); }
    } else {
      if (!Object.keys(diff).length) { await closeDrawer(true); return; }
      const cols = Object.keys(diff);
      const [res] = await db.pipeline([[`UPDATE ${tbl} SET ${cols.map(k => k + '=?').join(',')}, updated_at=${NOW_SQL}, updated_by=? WHERE id=?${force ? '' : ' AND updated_at IS ?'}`,
        [...cols.map(k => vals[k]), S.user, id, ...(force ? [] : [orig.updated_at])]]]);
      if (res.affected === 0) {
        btn.disabled = false;
        const r = await modal({ title: t('conflictT'), text: t('conflictTxt'), buttons: [{ label: t('cancel'), value: null }, { label: t('reload'), value: 'reload' }, { label: t('overwrite'), cls: 'primary', value: 'over' }] });
        if (r === 'over') return save(true, accion);
        if (r === 'reload') { await loadAll(); renderShell(); openDrawer(tbl, id); }
        return;
      }
      await db.pipeline([hist(tbl, id, accion, name, diff)]);
    }
    const amzMsg = tbl !== 'amazon_viajes' ? null : accion === 'reabrir' ? t('reopened')
      : vals.estado === 'OK' ? (calcA({ ...orig, ...vals }).closed ? t('movedHist') : t('okIncomplete')) : null;
    toast(amzMsg || (accion === 'baja' ? t('bajaOk' + (tbl === 'autonomos' ? 'A' : '')) : accion === 'reactivacion' ? t('reactOk' + (tbl === 'autonomos' ? 'A' : '')) : t('saved')), amzMsg === t('okIncomplete') ? '' : 'ok');
    await closeDrawer(true); await loadAll(); renderShell();
  } catch (e) { toast(e.message, 'err'); btn.disabled = false; }
}
async function del() {
  const { tbl, id, orig } = S.drawer;
  const r = await modal({ title: t('confirmDelete'), text: `${recName(tbl, orig)} — ${t('confirmDeleteTxt')}`, buttons: [{ label: t('cancel'), value: null }, { label: t('delete'), cls: 'danger', value: 'y' }] });
  if (r !== 'y') return;
  try {
    await db.pipeline([[`DELETE FROM ${tbl} WHERE id=?`, [id]], hist(tbl, id, 'delete', recName(tbl, orig), orig)]);
    toast(t('deleted'), 'ok'); await closeDrawer(true); await loadAll(); renderShell();
  } catch (e) { toast(e.message, 'err'); }
}
async function restore(hid) {
  const h = S.data.historial.find(x => x.id === hid); if (!h) return;
  const rec = JSON.parse(h.detalle);
  const cols = Object.keys(rec).filter(k => k !== 'created_at');
  try {
    await db.pipeline([[`INSERT INTO ${h.tabla} (${cols.join(',')}) VALUES (${cols.map(() => '?').join(',')})`, cols.map(k => k === 'updated_by' ? S.user : rec[k])], hist(h.tabla, rec.id, 'restore', h.resumen, null)]);
    toast(t('restored'), 'ok'); await loadAll(); renderShell();
  } catch (e) { toast(e.message, 'err'); }
}

/* ---------- Exportar a Excel ---------- */
function loadScript(src) { return new Promise((res, rej) => { if (window.XLSX) return res(); const s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = () => rej(new Error('No se pudo cargar ' + src)); document.head.appendChild(s); }); }
async function exportXlsx() {
  toast(t('exporting'));
  try {
    await loadScript('https://cdnjs.cloudflare.com/ajax/libs/xlsx/0.18.5/xlsx.full.min.js');
    const wb = XLSX.utils.book_new();
    const toDate = v => { const d = parseD(v); return d || v; };
    const sheet = (tbl, extra = []) => {
      const fs = allFields(tbl);
      const data = rows(tbl).map(r => Object.fromEntries([...fs.map(f => [f.label, f.type === 'date' || f.type === 'calc' ? toDate(r[f.k]) : r[f.k]]), ...extra.map(([l, fn]) => [l, fn(r)])]));
      const ws = XLSX.utils.json_to_sheet(data, { cellDates: true, dateNF: 'dd/mm/yyyy' });
      ws['!cols'] = Object.keys(data[0] || {}).map(k => ({ wch: Math.min(40, Math.max(10, k.length + 2)) }));
      XLSX.utils.book_append_sheet(wb, ws, t(tbl).slice(0, 31));
    };
    sheet('trabajadores', [['Próxima caducidad', r => toDate(r.prox_caducidad)], ['Aviso', r => r.issues.map(i => i.l).join(', ') || (r.active ? 'OK' : '—')]]);
    sheet('flota', [['Días seguro', r => r.dias_seguro], ['Aviso', r => r.issues.map(i => i.l).join(', ') || (r.active ? 'OK' : '—')]]);
    sheet('empresa');
    const A = rows('amazon_viajes'), amzRow = r => ({ VRID: r.vrid, FECHA: toDate(r.fecha), 'IMPORTE (sin IVA)': r.importe, COLABORADOR: r.colaborador, 'Nº Factura': r.num_factura, 'Fecha fra': toDate(r.fecha_factura), ESTADO: r.estado });
    const addSheet = (name, data) => { const ws = XLSX.utils.json_to_sheet(data, { cellDates: true, dateNF: 'dd/mm/yyyy' }); ws['!cols'] = Object.keys(data[0] || {}).map(k => ({ wch: Math.max(12, k.length + 2) })); XLSX.utils.book_append_sheet(wb, ws, name); };
    addSheet('Datos Amazon', A.filter(r => !r.closed).map(amzRow));
    addSheet('Historial', A.filter(r => r.closed).map(amzRow));
    addSheet('Resumen Comisiones', amzInvoices().sort((a, b) => (a.fecha_factura || '').localeCompare(b.fecha_factura || '')).map(g => ({ COLABORADOR: g.colaborador, 'Nº Factura': g.num_factura, 'Fecha fra': toDate(g.fecha_factura), 'IMPORTE TOTAL': g.importe, [`COMISIÓN (${pct()}%)`]: g.comision })));
    addSheet('Colaboradores', listValues('colaborador_amazon').map(c => ({ COLABORADOR: c })));
    addSheet('Autónomos', autRows().map(a => ({ Nombre: a.nombre, 'NIF / CIF': a.nif, Teléfono: a.telefono, Email: a.email, Matrícula: a.matricula, 'Fecha alta': toDate(a.fecha_alta), 'Fecha baja': toDate(a.fecha_baja), Estado: a.estado, Tarjetas: a.tarjetas.map(x => x.numero).join(', '), 'Cargos pendientes': a.n_pend, 'Pendiente de cobro': a.pendiente, Cobrado: a.cobrado, Notas: a.notas })));
    addSheet('Tarjetas autónomos', S.data.autonomo_tarjetas.map(x => ({ Autónomo: autName(x.autonomo_id), 'Nº tarjeta': x.numero, Proveedor: x.proveedor, Matrícula: x.matricula, Caducidad: toDate(x.caducidad), Estado: x.estado, Notas: x.notas })));
    addSheet('Cargos autónomos', S.data.autonomo_cargos.map(x => ({ Autónomo: autName(x.autonomo_id), Fecha: toDate(x.fecha), Tipo: x.tipo, Concepto: x.concepto, Tarjeta: x.tarjeta, Matrícula: x.matricula, 'Importe (€)': x.importe == null ? null : Number(x.importe), Estado: x.estado, 'Fecha cobro': toDate(x.fecha_cobro), Notas: x.notas })));
    XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(S.data.listas.map(l => ({ Lista: LIST_LABELS[l.categoria] || l.categoria, Valor: l.valor }))), t('listas'));
    XLSX.writeFile(wb, `MalcomTrans_${iso(new Date())}.xlsx`);
  } catch (e) { toast(e.message, 'err'); }
}

/* ---------- Eventos ---------- */
document.addEventListener('click', async e => {
  const el = e.target.closest('[data-nav],[data-act],[data-go],[data-open],[data-sort],[data-dellist],[data-restore],[data-amztab],[data-sel],[data-selall],[data-csel],[data-cselall],tr[data-inv],tr[data-aut],tr[data-id],.emp-row');
  if (!el) return;
  if (el.dataset.nav) { if (el.dataset.nav === 'autonomos') { S.autId = null; S.autSel.clear(); } return go(el.dataset.nav); }
  if (el.dataset.go === 'autonomos') { S.autId = null; return go('autonomos'); }
  if (el.dataset.go) { if (el.dataset.tab) { S.amzTab = el.dataset.tab; store.set('amzTab', S.amzTab); } return go(el.dataset.go, el.dataset.tab ? {} : { alerts: el.dataset.alerts ? true : false }); }
  if (el.dataset.open) { const [tbl, id] = el.dataset.open.split(':'); return openDrawer(tbl, +id); }
  if (el.dataset.sort) { const tbl = fkey(), cur = S.sort[tbl] || {}; S.sort[tbl] = { k: el.dataset.sort, dir: cur.k === el.dataset.sort ? -cur.dir : 1 }; store.set('sort', S.sort); return renderView(); }
  if (el.dataset.dellist) { const l = S.data.listas.find(x => x.id === +el.dataset.dellist); await db.pipeline([['DELETE FROM listas WHERE id=?', [l.id]], hist('listas', l.id, 'delete', `${LIST_LABELS[l.categoria] || l.categoria}: ${l.valor}`, l)]); await loadAll(); return renderView(); }
  if (el.dataset.restore) return restore(+el.dataset.restore);
  if (el.dataset.amztab) { S.amzTab = el.dataset.amztab; store.set('amzTab', S.amzTab); $('#content').scrollTop = 0; return renderView(); }
  if (el.dataset.sel) { const id = +el.dataset.sel; S.amzSel.has(id) ? S.amzSel.delete(id) : S.amzSel.add(id); return renderAmzRows(); }
  if (el.matches('[data-selall]')) { const l = amzRows('pend'), all = l.every(r => S.amzSel.has(r.id)); l.forEach(r => all ? S.amzSel.delete(r.id) : S.amzSel.add(r.id)); return renderAmzRows(); }
  if (el.matches('tr[data-inv]')) { const [c, n] = el.dataset.inv.split('||'); S.amzTab = 'hist'; S.f.amazon_hist = { colaborador: c }; S.q.amazon_hist = n; return renderView(); }
  if (el.dataset.csel) { const id = +el.dataset.csel; S.autSel.has(id) ? S.autSel.delete(id) : S.autSel.add(id); return renderAutRows(); }
  if (el.matches('[data-cselall]')) { const l = autCargos(), all = l.every(r => S.autSel.has(r.id)); l.forEach(r => all ? S.autSel.delete(r.id) : S.autSel.add(r.id)); return renderAutRows(); }
  if (el.matches('tr[data-aut]')) { S.autId = +el.dataset.aut; S.autSel.clear(); $('#content').scrollTop = 0; return renderView(); }
  if (el.matches('tr[data-id]') && !el.closest('.hist')) return openDrawer(el.dataset.tbl || (S.view === 'amazon' ? 'amazon_viajes' : S.view), +el.dataset.id);
  if (el.matches('.emp-row')) return openDrawer('empresa', +el.dataset.id);
  const a = el.dataset.act;
  if (a === 'close') return closeDrawer();
  if (a === 'save') return save();
  if (a === 'delete') return del();
  if (a === 'baja' || a === 'reactivar') return bajaReactivar(a === 'baja' ? 'baja' : 'reactivacion');
  if (a === 'dup') { const { tbl } = S.drawer, vals = formValues(); if (!DEF[tbl].dupKeep) vals[DEF[tbl].key] = ''; if (tbl === 'autonomo_cargos') Object.assign(vals, { fecha: iso(new Date()), estado: 'Pendiente', fecha_cobro: null }); await closeDrawer(true); return openDrawer(tbl, null, vals); }
  if (a === 'reabrir') { setField('estado', 'Pendiente'); return save(false, 'reabrir'); }
  if (a === 'importAmz') return $('#amzfile').click();
  if (a === 'bulkAssign') return bulkAssign();
  if (a === 'bulkDelete') return bulkDelete();
  if (a === 'clearSel') { S.amzSel.clear(); return renderAmzRows(); }
  if (a === 'new' && S.view === 'amazon') return openDrawer('amazon_viajes', null);
  if (a === 'autBack') { S.autId = null; S.autSel.clear(); $('#content').scrollTop = 0; return renderView(); }
  if (a === 'autEdit') return openDrawer('autonomos', S.autId);
  if (a === 'newCargo' || (a === 'new' && S.view === 'autonomos' && S.autId)) return newCargo();
  if (a === 'newCard') { const au = S.data.autonomos.find(x => x.id === S.autId); return openDrawer('autonomo_tarjetas', null, { autonomo_id: S.autId, matricula: au?.matricula || null }); }
  if (a === 'new' && S.view === 'autonomos') return openDrawer('autonomos', null, { fecha_alta: iso(new Date()) });
  if (a === 'markPaid' || a === 'markPend') return cargosEstado(a === 'markPaid' ? 'Cobrado' : 'Pendiente');
  if (a === 'cargosDelete') return cargosDelete();
  if (a === 'cargosClear') { S.autSel.clear(); return renderAutRows(); }
  if (a === 'new') return openDrawer(S.view, null, S.view === 'empresa' ? { orden: Math.max(0, ...S.data.empresa.map(x => x.orden || 0)) + 1 } : null);
  if (a === 'export') return exportXlsx();
  if (a === 'refresh') { await loadAll(); return renderShell(); }
  if (a === 'theme') { S.theme = S.theme === 'dark' ? 'light' : 'dark'; store.set('theme', S.theme); document.documentElement.dataset.theme = S.theme; return; }
  if (a === 'lang') { S.lang = S.lang === 'es' ? 'ro' : 'es'; store.set('lang', S.lang); return renderShell(); }
  if (a === 'user') return askUser(true);
});
document.addEventListener('input', e => {
  if (e.target.id === 'q') { S.q[fkey()] = e.target.value; reRows(); }
});
document.addEventListener('change', async e => {
  if (e.target.id === 'amzfile') { const f = e.target.files[0]; e.target.value = ''; if (f) importAmazon(f); return; }
  if (e.target.id === 'compct') {
    const v = String(e.target.value).replace(',', '.'); if (v === '' || isNaN(+v)) return;
    try {
      await db.pipeline([[`INSERT INTO ajustes (clave,valor,updated_at,updated_by) VALUES ('amazon_comision_pct',?,${NOW_SQL},?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor, updated_at=excluded.updated_at, updated_by=excluded.updated_by`, [v, S.user]],
        hist('ajustes', null, 'update', `${t('commPct')}: ${v}%`, { amazon_comision_pct: [pct(), +v] })]);
      await loadAll(); renderAmzRows(); toast(t('saved'), 'ok');
    } catch (err) { toast(err.message, 'err'); }
    return;
  }
  const k = e.target.dataset?.filter; if (!k) return;
  const tbl = fkey(); S.f[tbl] = { ...(S.f[tbl] || {}), [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value };
  store.set('filters', S.f); reRows();
});
document.addEventListener('submit', async e => {
  const form = e.target.closest('[data-addlist]'); if (!form) return;
  e.preventDefault();
  const cat = form.dataset.addlist, v = form.querySelector('input').value.trim(); if (!v) return;
  const ord = Math.max(-1, ...S.data.listas.filter(l => l.categoria === cat).map(l => l.orden ?? 0)) + 1;
  try {
    const [r] = await db.pipeline([['INSERT INTO listas (categoria,valor,orden,updated_by) VALUES (?,?,?,?)', [cat, v, ord, S.user]]]);
    await db.pipeline([hist('listas', r.lastId, 'insert', `${LIST_LABELS[cat] || cat}: ${v}`, null)]);
    await loadAll(); renderView(); $(`[data-addlist="${cat}"] input`)?.focus();
  } catch (err) { toast(err.message, 'err'); }
});
document.addEventListener('keydown', e => {
  if ($('.modal')) return;
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName);
  if (S.drawer) {
    if (e.key === 'Escape') { e.preventDefault(); closeDrawer(); }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
    return;
  }
  if (typing) { if (e.key === 'Escape') document.activeElement.blur(); return; }
  if (e.key === '/' && $('#q')) { e.preventDefault(); $('#q').focus(); }
  if (e.key.toLowerCase() === 'n' && ['trabajadores', 'flota', 'empresa'].includes(S.view)) { e.preventDefault(); openDrawer(S.view, null); }
  if (e.key.toLowerCase() === 'n' && S.view === 'amazon' && S.amzTab === 'pend') { e.preventDefault(); openDrawer('amazon_viajes', null); }
  if (e.key.toLowerCase() === 'n' && S.view === 'autonomos') { e.preventDefault(); S.autId ? newCargo() : openDrawer('autonomos', null, { fecha_alta: iso(new Date()) }); }
});

/* ---------- Arranque + refresco automático ---------- */
async function boot() {
  if (!CFG.proxy && (!CFG.url || !CFG.token)) { $('#app').innerHTML = `<div class="loading">Falta config.js (url / token)</div>`; return; }
  $('#app').innerHTML = `<div class="loading" style="grid-column:1/-1"><div class="spin"></div>${t('loading')}</div>`;
  const ok = await loadAll();
  renderShell();
  if (!ok) $('#content').innerHTML = `<div class="empty">${ic('alert', 30)}<br>${t('connErr')}<br><br><button class="btn" data-act="refresh">${ic('refresh', 15)}${t('refresh')}</button></div>`;
  await askUser(false);
  setInterval(async () => {
    if (document.hidden || S.drawer || $('.modal')) return;
    const focusQ = document.activeElement?.id === 'q', pos = focusQ ? document.activeElement.selectionStart : 0;
    if (await loadAll(true)) {
      if (focusQ || document.activeElement?.closest?.('[data-addlist]')) { paintSync(); return; }
      renderShell();
    }
  }, (CFG.refreshSeconds || 60) * 1000);
  setInterval(paintSync, 30000);
}
// Móvil: cada celda lleva el título de su columna (las tablas se ven como tarjetas)
function labelTables() {
  for (const tb of $$('table.grid')) {
    const heads = $$('thead th', tb).map(th => th.textContent.replace(/[▲▼]/g, '').trim());
    for (const tr of $$('tbody tr, tfoot tr', tb)) { let i = 0; for (const td of tr.children) { if (!td.dataset.label && heads[i]) td.dataset.label = heads[i]; td.classList.toggle('nil', !td.textContent.trim() && !td.querySelector('input,button')); i += td.colSpan || 1; } }
  }
}
let lblPending = false;
new MutationObserver(() => { if (lblPending) return; lblPending = true; requestAnimationFrame(() => { lblPending = false; labelTables(); }); }).observe(document.body, { childList: true, subtree: true });
if (CFG.proxy && 'serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => { });
boot();
})();
