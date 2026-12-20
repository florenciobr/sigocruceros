/* Calendario para pedir vacaciones: clic para elegir o quitar un día; arrastrar para elegir (o quitar) varios
   seguidos. Solo deja elegir días laborables desde hoy que no estén ya pedidos. Se envían como lista de fechas. */
(function () {
  var raiz = document.querySelector('[data-vac-cal]');
  var datosEl = document.getElementById('vac-datos');
  if (!raiz || !datosEl) return;
  var D = JSON.parse(datosEl.textContent);
  var puede = parseInt(raiz.dataset.puede, 10) || 0;
  var maximo = Math.min(D.maximo || 30, puede);
  var laborables = new Set(D.laborables);
  var elegidas = new Set(D.elegidas || []);
  var MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
  var MES_C = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
  var meses = raiz.querySelector('[data-meses]'), titulo = raiz.querySelector('[data-titulo]');
  var form = document.querySelector('.vac-enviar'), campo = form.querySelector('[data-fechas]');
  var lista = form.querySelector('[data-elegidos]'), enviar = form.querySelector('[data-enviar]');
  var hoy = D.hoy, inicio = D.inicio, fin = D.fin;
  var primero = new Date(hoy + 'T12:00:00'); primero.setDate(1);
  var ultimo = new Date(fin + 'T12:00:00'); ultimo.setDate(1);
  var desde = new Date(primero);  // primer mes visible

  function iso(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  function elegible(f) { return f >= inicio && f <= fin && laborables.has(f) && !D.ocupados[f]; }
  function cuantosMeses() { return window.matchMedia('(min-width: 900px)').matches ? 2 : 1; }

  function pintar() {
    meses.innerHTML = '';
    var n = cuantosMeses();
    for (var k = 0; k < n; k++) {
      var m = new Date(desde); m.setMonth(m.getMonth() + k);
      if (m > ultimo) break;
      var caja = document.createElement('div'); caja.className = 'vac-mes';
      var h = document.createElement('div'); h.className = 'vac-mes-tit'; h.textContent = MESES[m.getMonth()] + ' ' + m.getFullYear(); caja.appendChild(h);
      var g = document.createElement('div'); g.className = 'vac-grid';
      ['L', 'M', 'M', 'J', 'V', 'S', 'D'].forEach(function (t) { var e = document.createElement('span'); e.className = 'vac-dsem'; e.textContent = t; g.appendChild(e); });
      var d = new Date(m), vacios = (d.getDay() + 6) % 7;
      for (var v = 0; v < vacios; v++) g.appendChild(document.createElement('span'));
      while (d.getMonth() === m.getMonth()) {
        var f = iso(d), b = document.createElement('button');
        b.type = 'button'; b.textContent = d.getDate(); b.dataset.f = f; b.className = 'vac-d';
        if (f === hoy) b.classList.add('hoy');
        if (D.ocupados[f]) { b.classList.add(D.ocupados[f] === 'aprobada' ? 'apr' : 'pend'); b.disabled = true; b.title = D.ocupados[f] === 'aprobada' ? 'Aprobado' : 'En espera'; }
        else if (!elegible(f)) { b.classList.add('no'); b.disabled = true; }
        if (elegidas.has(f)) b.classList.add('sel');
        g.appendChild(b);
        d.setDate(d.getDate() + 1);
      }
      caja.appendChild(g); meses.appendChild(caja);
    }
    var fin2 = new Date(desde); fin2.setMonth(fin2.getMonth() + n - 1);
    titulo.textContent = n > 1 && fin2 <= ultimo ? MESES[desde.getMonth()] + ' – ' + MESES[fin2.getMonth()] : MESES[desde.getMonth()] + ' ' + desde.getFullYear();
    raiz.querySelector('[data-ant]').disabled = desde <= primero;
    var sig = new Date(desde); sig.setMonth(sig.getMonth() + n);
    raiz.querySelector('[data-sig]').disabled = sig > ultimo;
  }

  function resumen() {
    var fs = Array.from(elegidas).sort();
    campo.value = fs.join(',');
    lista.innerHTML = '';
    if (!fs.length) { var s = document.createElement('span'); s.className = 'muted small'; s.textContent = 'Aún no eliges días.'; lista.appendChild(s); }
    fs.forEach(function (f) {
      var d = new Date(f + 'T12:00:00'), c = document.createElement('button');
      c.type = 'button'; c.className = 'vac-chip'; c.title = 'Quitar'; c.dataset.f = f;
      c.textContent = d.getDate() + ' ' + MES_C[d.getMonth()] + ' ×';
      lista.appendChild(c);
    });
    var n = fs.length;
    enviar.disabled = !n || n > maximo;
    enviar.textContent = n ? 'Enviar solicitud (' + n + ' día' + (n === 1 ? '' : 's') + ')' : 'Enviar solicitud';
    if (n > maximo) { var a = document.createElement('div'); a.className = 'exceso small'; a.textContent = 'Elegiste ' + n + ' y puedes pedir hasta ' + maximo + '.'; lista.appendChild(a); }
  }
  function refrescar() {
    meses.querySelectorAll('.vac-d').forEach(function (b) { b.classList.toggle('sel', elegidas.has(b.dataset.f)); });
    resumen();
  }

  // Selección con clic o arrastre (mouse, pluma o dedo)
  var ancla = null, modo = null, base = null, movio = false;
  function rango(a, b) {
    var r = [], x = new Date((a < b ? a : b) + 'T12:00:00'), z = a < b ? b : a;
    while (iso(x) <= z) { var f = iso(x); if (elegible(f)) r.push(f); x.setDate(x.getDate() + 1); }
    return r;
  }
  function aplicar(hasta) {
    elegidas = new Set(base);
    rango(ancla, hasta).forEach(function (f) { if (modo === 'poner') elegidas.add(f); else elegidas.delete(f); });
    refrescar();
  }
  meses.addEventListener('pointerdown', function (e) {
    var b = e.target.closest('.vac-d'); if (!b || b.disabled) return;
    e.preventDefault();
    ancla = b.dataset.f; modo = elegidas.has(ancla) ? 'quitar' : 'poner'; base = new Set(elegidas); movio = false;
    aplicar(ancla);
    try { meses.releasePointerCapture(e.pointerId); } catch (err) { /* nada */ }
  });
  meses.addEventListener('pointerover', function (e) {
    if (!ancla) return;
    var b = e.target.closest('.vac-d'); if (!b || b.dataset.f === ancla && !movio) return;
    movio = true; aplicar(b.dataset.f);
  });
  meses.addEventListener('pointermove', function (e) {  // en pantallas táctiles «pointerover» no siempre llega
    if (!ancla || e.pointerType === 'mouse') return;
    var el = document.elementFromPoint(e.clientX, e.clientY), b = el && el.closest && el.closest('.vac-d');
    if (b && !b.disabled) { movio = true; aplicar(b.dataset.f); }
  });
  document.addEventListener('pointerup', function () { ancla = null; });
  meses.addEventListener('keydown', function (e) {  // teclado: Enter o espacio sobre un día
    var b = e.target.closest('.vac-d');
    if (b && !b.disabled && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); var f = b.dataset.f; if (elegidas.has(f)) elegidas.delete(f); else elegidas.add(f); refrescar(); }
  });
  meses.addEventListener('click', function (e) { if (e.detail === 0) return; e.preventDefault(); });
  lista.addEventListener('click', function (e) { var c = e.target.closest('.vac-chip'); if (c) { elegidas.delete(c.dataset.f); refrescar(); } });
  form.querySelector('[data-limpiar]').addEventListener('click', function () { elegidas.clear(); refrescar(); });
  raiz.querySelector('[data-ant]').addEventListener('click', function () { desde.setMonth(desde.getMonth() - cuantosMeses()); if (desde < primero) desde = new Date(primero); pintar(); });
  raiz.querySelector('[data-sig]').addEventListener('click', function () { desde.setMonth(desde.getMonth() + cuantosMeses()); pintar(); });
  window.addEventListener('resize', function () { pintar(); });
  pintar(); resumen();
})();
