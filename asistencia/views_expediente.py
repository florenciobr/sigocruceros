"""Expediente laboral del empleado (documentos)."""

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import DocumentoEmpleado, Empleado
from .services import expediente as exp
from .utils import rh_o_contabilidad, solo_rh


@rh_o_contabilidad
def expediente(request, pk):
    emp = get_object_or_404(Empleado, pk=pk)
    if request.method == "POST":
        from datetime import date

        def fecha(campo):
            try:
                return date.fromisoformat(request.POST.get(campo) or "")
            except ValueError:
                return None

        vence, desde, hasta = fecha("vence"), fecha("desde"), fecha("hasta")
        archivos = request.FILES.getlist("archivo")
        if not archivos:
            messages.error(request, "Elige el archivo a subir.")
        for f in archivos:
            try:
                exp.guardar(emp, request.POST.get("tipo", ""), f, request.user, vence, request.POST.get("nota", ""), desde, hasta)
            except ValueError as e:
                messages.error(request, f"{f.name}: {e}")
            else:
                messages.success(request, f"Se guardó «{f.name}» en el expediente.")
        return redirect("expediente", pk=emp.pk)
    etapas, faltan = exp.expediente(emp)
    return render(request, "asistencia/rh/expediente.html", {
        "emp": emp, "etapas": etapas, "faltan": faltan, "tipos": DocumentoEmpleado.TIPOS,
        "tipo_inicial": request.GET.get("tipo", ""),
    })


@rh_o_contabilidad
def documento_ver(request, pk):
    doc = get_object_or_404(DocumentoEmpleado, pk=pk)
    r = HttpResponse(exp.contenido(doc), content_type=doc.mime)
    modo = "attachment" if request.GET.get("descargar") else "inline"
    r["Content-Disposition"] = f'{modo}; filename="{doc.empleado.numero_nomina or doc.empleado.numero}_{doc.tipo}_{doc.nombre_archivo}"'
    r["Cache-Control"] = "private, no-store"
    r["X-Content-Type-Options"] = "nosniff"
    return r


@require_POST
@solo_rh
def documento_borrar(request, pk):
    doc = get_object_or_404(DocumentoEmpleado, pk=pk)
    emp = doc.empleado
    nombre = doc.nombre_archivo
    doc.delete()  # queda registrado en la Bitácora
    messages.success(request, f"Se quitó «{nombre}» del expediente.")
    return redirect("expediente", pk=emp.pk)
