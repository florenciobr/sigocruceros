"""Foto del trabajador: verla (miniatura), tomarla o subirla RH, y subir la suya el propio trabajador."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import Empleado, FotoEmpleado
from .services import fotos
from .utils import solo_empleado, solo_rh


@login_required
def foto_empleado(request, pk):
    emp = get_object_or_404(Empleado, pk=pk)
    if not fotos.puede_ver(request.user, emp):
        raise Http404
    f = FotoEmpleado.objects.filter(empleado=emp).first()
    if f is None:
        raise Http404
    r = HttpResponse(bytes(f.imagen), content_type="image/jpeg")
    r["Cache-Control"] = "private, max-age=2592000"  # la dirección cambia con ?v= cuando hay foto nueva
    return r


def _aplicar(request, emp):
    if request.POST.get("quitar"):
        fotos.quitar(emp)
        messages.success(request, "Foto quitada.")
        return
    try:
        fotos.guardar(emp, request.FILES.get("foto") or request.FILES.get("foto_cam"), request.user)
        messages.success(request, "Foto guardada.")
    except fotos.ErrorFoto as e:
        messages.error(request, str(e))


@require_POST
@solo_rh
def empleado_foto(request, pk):
    emp = get_object_or_404(Empleado, pk=pk)
    _aplicar(request, emp)
    return redirect(request.POST.get("volver") or reverse("empleado_editar", args=[emp.pk]))


@solo_empleado
def mi_foto(request):
    emp = request.empleado
    if request.method == "POST":
        _aplicar(request, emp)
        return redirect("mi_foto")
    return render(request, "asistencia/portal/mi_foto.html", {"emp": emp})
