/* Buscador del menú lateral: páginas y (para RH) empleados. Atajos: Ctrl/⌘ + K o «/». Flechas y Enter. */
(function () {
  var caja = document.querySelector('.lat-buscar');
  if (!caja) return;
  var input = caja.querySelector('input'), lista = caja.querySelector('.lat-resultados'), url = caja.dataset.buscar;
  var t = null, pedido = 0, sel = -1, enlaces = [];
  if (/Mac|iPhone|iPad/.test(navigator.platform)) caja.querySelector('kbd').textContent = '⌘K';

  function el(tag, cls, txt) { var e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; }
  function cerrar() { lista.hidden = true; input.setAttribute('aria-expanded', 'false'); sel = -1; }
  function marcar(i) {
    enlaces.forEach(function (a, k) { a.classList.toggle('sel', k === i); a.setAttribute('aria-selected', k === i ? 'true' : 'false'); });
    sel = i; if (enlaces[i]) enlaces[i].scrollIntoView({ block: 'nearest' });
  }
  function pintar(d, q) {
    lista.innerHTML = ''; enlaces = [];
    if (d.paginas.length) {
      lista.appendChild(el('div', 'lr-tit', 'Páginas'));
      d.paginas.forEach(function (p) {
        var a = el('a', 'lr-item'); a.href = p.url; a.setAttribute('role', 'option');
        a.appendChild(el('b', null, p.txt)); if (p.sub) a.appendChild(el('span', 'muted', p.sub));
        lista.appendChild(a); enlaces.push(a);
      });
    }
    if (d.empleados.length) {
      lista.appendChild(el('div', 'lr-tit', 'Empleados'));
      d.empleados.forEach(function (e) {
        var fila = el('div', 'lr-emp');
        var a = el('a', 'lr-item'); a.href = e.ficha; a.setAttribute('role', 'option');
        var img = el('img', 'avatar'); img.width = img.height = 26; img.alt = ''; img.src = e.foto || caja.dataset.avatar; a.appendChild(img);
        var txt = el('span', 'lr-txt'); txt.appendChild(el('b', null, e.nombre));
        txt.appendChild(el('span', 'muted', (e.completo || '') + (e.activo ? '' : ' · baja'))); a.appendChild(txt);
        fila.appendChild(a); enlaces.push(a);
        var ch = el('span', 'lr-chips');
        [['Vacaciones', e.vacaciones], ['Historial', e.historial]].forEach(function (c) { var x = el('a', null, c[0]); x.href = c[1]; ch.appendChild(x); });
        fila.appendChild(ch); lista.appendChild(fila);
      });
    }
    if (!enlaces.length) lista.appendChild(el('div', 'lr-vacio', 'Sin resultados para «' + q + '»'));
    lista.hidden = false; input.setAttribute('aria-expanded', 'true'); marcar(enlaces.length ? 0 : -1);
  }
  function buscar() {
    var q = input.value.trim();
    if (!q) { cerrar(); return; }
    var n = ++pedido;
    fetch(url + '?q=' + encodeURIComponent(q), { headers: { 'X-Requested-With': 'fetch' }, credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { if (n === pedido) pintar(d, q); })
      .catch(function () { if (n === pedido) { lista.innerHTML = ''; lista.appendChild(el('div', 'lr-vacio', 'No se pudo buscar. Revisa tu conexión.')); lista.hidden = false; } });
  }
  input.addEventListener('input', function () { clearTimeout(t); t = setTimeout(buscar, 160); });
  input.addEventListener('focus', function () { if (input.value.trim() && lista.childElementCount) lista.hidden = false; });
  input.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown' && enlaces.length) { e.preventDefault(); marcar((sel + 1) % enlaces.length); }
    else if (e.key === 'ArrowUp' && enlaces.length) { e.preventDefault(); marcar((sel - 1 + enlaces.length) % enlaces.length); }
    else if (e.key === 'Enter' && enlaces[sel]) { e.preventDefault(); location.href = enlaces[sel].href; }
    else if (e.key === 'Escape') { input.value = ''; cerrar(); input.blur(); }
  });
  document.addEventListener('click', function (e) { if (!caja.contains(e.target)) cerrar(); });
  document.addEventListener('keydown', function (e) {
    var escribiendo = /INPUT|TEXTAREA|SELECT/.test((document.activeElement || {}).tagName || '') || (document.activeElement || {}).isContentEditable;
    if ((e.key === 'k' || e.key === 'K') && (e.ctrlKey || e.metaKey)) { e.preventDefault(); input.focus(); input.select(); }
    else if (e.key === '/' && !escribiendo) { e.preventDefault(); input.focus(); }
  });
})();
