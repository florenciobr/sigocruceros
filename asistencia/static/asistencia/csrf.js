/* Evita el «403 · La verificación CSRF ha fallado».
   Pasa cuando una página quedó abierta con un token viejo: se inició sesión de nuevo en otra pestaña o en el
   celular, la sesión venció, o el navegador mostró una copia guardada al usar «atrás». Antes de enviar cualquier
   formulario se pone el token vigente (el de la cookie), y si la página viene de la copia guardada, se recarga. */
(function () {
  function vigente() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : null;
  }
  document.addEventListener('submit', function (e) {
    var t = vigente();
    if (!t || !e.target || !e.target.querySelectorAll) return;
    e.target.querySelectorAll('input[name="csrfmiddlewaretoken"]').forEach(function (i) { i.value = t; });
  }, true);
  window.addEventListener('pageshow', function (e) { if (e.persisted) location.reload(); });
})();
