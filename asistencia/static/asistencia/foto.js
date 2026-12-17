/* Foto del trabajador: cámara de la computadora (getUserMedia) o del celular (capture), o subir un archivo. */
(function () {
  document.querySelectorAll('[data-foto]').forEach(function (caja) {
    var form = caja.querySelector('form'), arch = caja.querySelector('[data-archivo]'), archCam = caja.querySelector('[data-archivo-cam]');
    var cam = caja.querySelector('[data-cam]'), video = caja.querySelector('[data-video]'), flujo = null;
    function enviar(file) {
      if (!file) return;
      var dt = new DataTransfer(); dt.items.add(file); arch.files = dt.files;
      archCam.value = '';
      form.requestSubmit ? form.requestSubmit() : form.submit();
    }
    function cerrar() { if (flujo) { flujo.getTracks().forEach(function (t) { t.stop(); }); flujo = null; } cam.hidden = true; }
    arch.addEventListener('change', function () { if (arch.files.length) { form.requestSubmit ? form.requestSubmit() : form.submit(); } });
    archCam.addEventListener('change', function () { enviar(archCam.files[0]); });
    caja.querySelector('[data-subir]').addEventListener('click', function () { arch.click(); });
    caja.querySelector('[data-tomar]').addEventListener('click', function () {
      var tactil = window.matchMedia('(pointer: coarse)').matches;
      if (tactil || !(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) { archCam.click(); return; }
      navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 960 } }, audio: false })
        .then(function (s) { flujo = s; video.srcObject = s; cam.hidden = false; video.play(); })
        .catch(function () { archCam.click(); });  // sin cámara o sin permiso: elegir archivo
    });
    caja.querySelector('[data-cerrar]').addEventListener('click', cerrar);
    caja.querySelector('[data-capturar]').addEventListener('click', function () {
      var w = video.videoWidth, h = video.videoHeight, lado = Math.min(w, h);
      if (!lado) return;
      var c = document.createElement('canvas'); c.width = c.height = Math.min(640, lado);
      c.getContext('2d').drawImage(video, (w - lado) / 2, (h - lado) / 2, lado, lado, 0, 0, c.width, c.height);
      c.toBlob(function (b) { cerrar(); enviar(new File([b], 'foto.jpg', { type: 'image/jpeg' })); }, 'image/jpeg', 0.9);
    });
  });
})();
