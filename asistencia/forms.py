from datetime import timedelta

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.utils import timezone

from .models import Configuracion, DiaLibre, Empleado, Horario, Marcaje

User = get_user_model()


class FechaInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kw):
        super().__init__(format="%Y-%m-%d", **kw)


class HoraInput(forms.TimeInput):
    input_type = "time"

    def __init__(self, **kw):
        super().__init__(format="%H:%M", **kw)


class DineroField(forms.DecimalField):
    """Acepta «$10,000.00» además de «10000»."""

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace("$", "").replace(",", "").strip()
        return super().to_python(value)


CAMPOS_PERSONALES = [
    "apellido_paterno", "apellido_materno", "nombres", "fecha_nacimiento", "curp", "rfc", "regimen_fiscal", "nss",
    "infonavit", "correo_personal",
]
CAMPOS_NOMINA = [
    "tipo_empleado", "tipo_contrato", "tipo_jornada", "periodicidad_pago", "regimen_pago", "sindicalizado",
    "sueldo_diario", "sueldo_mensual", "tipo_beneficios", "prest_vacaciones", "prima_vacacional", "aguinaldo_dias",
    "banco", "numero_cuenta", "comentarios",
]
CAMPOS_SISTEMA = [
    "numero", "numero_nomina", "nombre", "nombre_completo", "fecha_alta", "email", "puesto", "tipo_horario",
    "grupo_rotacion", "horario_fijo", "horario_alterno", "marca_web", "marca_jornada_pc", "marca_celular", "vista_direccion", "solo_entrada_salida", "checa_asistencia", "comida_pago_aparte", "orden", "alias_planeacion", "captura_puntos", "es_supervisora", "gestiona_puntos",
    "supervisora", "color_equipo", "ajuste_vacaciones",
]
# Sugerencias (se puede escribir otra cosa)
SUGERENCIAS = {
    "tipo_empleado": ["ADMINISTRATIVO", "OPERATIVO", "CONFIANZA"],
    "tipo_contrato": ["Contrato de trabajo con capacitación inicial", "Contrato de trabajo por tiempo indeterminado",
                      "Contrato de trabajo por tiempo determinado", "Contrato de trabajo a prueba"],
    "tipo_jornada": ["Mixta", "Diurna", "Nocturna"],
    "periodicidad_pago": ["Quincenal", "Semanal", "Mensual"],
    "regimen_pago": ["Sueldos", "Asimilados a salarios"],
    "sindicalizado": ["No Sindicalizado", "Sindicalizado"],
    "tipo_beneficios": ["Ley", "Superiores a la ley"],
    "regimen_fiscal": ["Sueldos y Salarios e Ingresos Asimilados a Salarios"],
    "infonavit": ["NO"],
}


def siguiente_id() -> str:
    """Siguiente ID (lector Dahua) consecutivo: el mayor número entero + 1."""
    nums = [int(n) for n in Empleado.objects.values_list("numero", flat=True) if str(n).isdigit()]
    return str(max(nums) + 1) if nums else "1"


def siguiente_nomina(prefijo: str = "CRUV") -> str:
    """Siguiente número de trabajador con el prefijo (CRUV0177 → CRUV0178)."""
    import re

    nums = []
    for n in Empleado.objects.filter(numero_nomina__istartswith=prefijo).values_list("numero_nomina", flat=True):
        m = re.fullmatch(rf"{prefijo}(\d+)", n.strip(), re.I)
        if m:
            nums.append(int(m.group(1)))
    return f"{prefijo}{(max(nums) + 1 if nums else 1):04d}"


class EmpleadoForm(forms.ModelForm):
    class Meta:
        model = Empleado
        fields = CAMPOS_SISTEMA + CAMPOS_PERSONALES + CAMPOS_NOMINA
        widgets = {"fecha_alta": FechaInput(), "fecha_nacimiento": FechaInput(),
                   "comentarios": forms.Textarea(attrs={"rows": 3})}
        field_classes = {"sueldo_diario": DineroField, "sueldo_mensual": DineroField}

    SECCIONES = [
        ("Datos en el sistema", CAMPOS_SISTEMA + ["vac_quedan"]),
        ("Datos personales y fiscales", CAMPOS_PERSONALES),
        ("Nómina, contrato y prestaciones", CAMPOS_NOMINA),
    ]

    def secciones(self):
        for titulo, campos in self.SECCIONES:
            yield titulo, [self[c] for c in campos if c in self.fields]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["horario_fijo"].queryset = Horario.objects.filter(activo=True)
        if "horario_alterno" in self.fields:
            self.fields["horario_alterno"].queryset = Horario.objects.filter(activo=True)
        self.fields["nombre_completo"].required = False
        self.fields["nombre_completo"].help_text = "Se llena solo con apellido paterno, materno y nombre(s) si los capturas abajo."
        self.fields["numero_nomina"].label = "No. de empleado (Nomilínea)"
        self.fields["fecha_alta"].label = "Fecha de inicio (ingreso)"
        for c, ops in SUGERENCIAS.items():
            if c in self.fields:
                self.fields[c].widget.attrs["list"] = f"sug-{c}"
        if not self.instance.pk and not self.is_bound:
            self.fields["numero"].initial = siguiente_id()
            self.fields["numero_nomina"].initial = siguiente_nomina()
            self.fields["numero"].help_text = "Consecutivo sugerido. Debe ser igual al ID en el lector Dahua."
            self.fields["numero_nomina"].help_text = "Consecutivo sugerido."
        self.fields["numero"].label = "ID (lector Dahua)"
        self.fields["email"].required = False
        self.fields["email"].help_text = "Si lo dejas vacío se usa nombreinterno@" + Configuracion.get().dominio_correo
        self.fields["vac_quedan"] = forms.IntegerField(
            label="Días de vacaciones que le quedan", required=False, min_value=-60, max_value=200,
            help_text="Los que tiene disponibles hoy, sin contar las vacaciones ya registradas en el sistema de hoy en adelante. "
            "Puede ser negativo si se le adelantaron días antes de su aniversario. "
            "Vacío en un empleado nuevo = todos los que le tocan por ley.",
        )
        self._quedan_inicial = None
        if self.instance.pk:
            from .services.vacaciones import quedan_sin_solicitudes

            self._quedan_inicial = quedan_sin_solicitudes(self.instance)
            self.fields["vac_quedan"].initial = self._quedan_inicial
        if "ajuste_vacaciones" in self.fields:
            self.fields["ajuste_vacaciones"].required = False
        if not self.instance.pk:
            self.fields.pop("ajuste_vacaciones")

    def clean_color_equipo(self):
        import re

        v = (self.cleaned_data.get("color_equipo") or "").strip().upper()
        if v and not re.fullmatch(r"#[0-9A-F]{6}", v):
            raise forms.ValidationError("Escribe el color como #RRGGBB, por ejemplo #FFFF00.")
        return v

    def clean_ajuste_vacaciones(self):
        return self.cleaned_data.get("ajuste_vacaciones") or 0

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if not email and "nombre" not in self.cleaned_data:
            return email
        if not email:
            email = correo_sugerido(self.cleaned_data.get("nombre", ""))
            if not email:
                raise forms.ValidationError("Escribe el correo o el nombre interno.")
        if Empleado.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(f"Ya hay un empleado con el correo {email}.")
        qs = User.objects.filter(username__iexact=email)
        if self.instance.pk and self.instance.usuario_id:
            qs = qs.exclude(pk=self.instance.usuario_id)
        if qs.exists():
            raise forms.ValidationError("Ya existe un usuario con ese correo.")
        return email

    def clean_numero(self):
        return self.cleaned_data["numero"].strip()

    def clean_rfc(self):
        import re

        v = (self.cleaned_data.get("rfc") or "").strip().upper().replace(" ", "")
        if v and not re.fullmatch(r"[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}", v):
            raise forms.ValidationError("El RFC no tiene el formato correcto (13 caracteres para persona física).")
        return v

    def clean_curp(self):
        import re

        v = (self.cleaned_data.get("curp") or "").strip().upper().replace(" ", "")
        if v and not re.fullmatch(r"[A-Z]{4}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d", v):
            raise forms.ValidationError("La CURP no tiene el formato correcto (18 caracteres).")
        return v

    def clean_nss(self):
        v = (self.cleaned_data.get("nss") or "").strip().replace(" ", "").replace("-", "")
        if v and not (v.isdigit() and len(v) == 11):
            raise forms.ValidationError("El número de seguro social debe tener 11 dígitos.")
        return v

    def clean_numero_cuenta(self):
        return (self.cleaned_data.get("numero_cuenta") or "").strip().replace(" ", "")

    def clean(self):
        c = super().clean()
        tiene_partes = (c.get("apellido_paterno") or "").strip() and (c.get("nombres") or "").strip()
        if not tiene_partes and not (c.get("nombre_completo") or "").strip():
            self.add_error("nombre_completo", "Escribe el nombre real o captura apellido paterno y nombre(s).")
        for x in ("apellido_paterno", "apellido_materno", "nombres"):
            if c.get(x):
                c[x] = c[x].strip().upper()
        return c

    def clean_numero_nomina(self):
        n = (self.cleaned_data.get("numero_nomina") or "").strip()
        if n and Empleado.objects.filter(numero_nomina=n).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Ese número de trabajador ya lo tiene otro empleado.")
        return n

    def save(self, commit=True):
        emp = super().save(commit=False)
        hoy = timezone.localdate()
        quedan = self.cleaned_data.get("vac_quedan")
        if quedan is not None and quedan != self._quedan_inicial:
            # RH captura cuántos días le quedan hoy: a partir de hoy el sistema lleva el saldo
            emp.vac_quedan_corte, emp.vac_usados_corte, emp.vac_corte = quedan, 0, hoy
        elif not self.instance.pk:
            # Nuevo sin captura: le toca completo su periodo vigente
            emp.vac_corte = hoy if emp.fecha_alta < hoy else None
        elif "fecha_alta" in self.changed_data and emp.vac_quedan_corte is None:
            emp.vac_corte = hoy if emp.fecha_alta < hoy else None
        if commit:
            emp.save()
        return emp


def correo_sugerido(nombre_interno: str) -> str:
    import re
    import unicodedata

    base = unicodedata.normalize("NFKD", nombre_interno or "").encode("ascii", "ignore").decode().lower().strip()
    base = re.sub(r"\s+", ".", base)
    base = re.sub(r"[^a-z0-9._-]", "", base).strip(".")
    return f"{base}@{Configuracion.get().dominio_correo}" if base else ""


class BajaForm(forms.Form):
    fecha_baja = forms.DateField(label="Fecha de baja (último día laborado)", widget=FechaInput(), initial=timezone.localdate)
    motivo_baja = forms.CharField(label="Motivo", max_length=200, required=False)


CAMPOS_NEGOCIO = [
    "nombre_empresa", "razon_social", "regimen_capital", "rfc_empresa", "regimen_fiscal", "domicilio_fiscal", "domicilio_centro",
    "telefono_empresa", "correo_contacto", "sitio_web", "responsable_rh",
]
CAMPOS_ENTRADA = ["mensaje_login", "mostrar_frase"]


class ConfiguracionForm(forms.ModelForm):
    class Meta:
        model = Configuracion
        exclude = CAMPOS_NEGOCIO + CAMPOS_ENTRADA + ["color_principal", "color_acento", "color_fondo", "color_texto",
                                                     "estilo_iconos", "familia_iconos"]
        widgets = {"semana_referencia": FechaInput(), "ips_permitidas": forms.Textarea(attrs={"rows": 3})}

    def clean(self):
        d = super().clean()
        if d.get("pedir_aceptacion") and not ((d.get("aviso_privacidad") or "").strip() and (d.get("terminos_uso") or "").strip()):
            raise forms.ValidationError("Para pedir aceptación primero escribe el aviso de privacidad y los términos de uso.")
        return d

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["turno_rotacion_a"].queryset = Horario.objects.filter(activo=True)
        self.fields["turno_rotacion_b"].queryset = Horario.objects.filter(activo=True)


class HorarioForm(forms.ModelForm):
    class Meta:
        model = Horario
        fields = ["nombre", "entrada", "salida", "comida_inicio", "clave_plan", "activo"]
        widgets = {"entrada": HoraInput(), "salida": HoraInput(), "comida_inicio": HoraInput()}


class DiaLibreForm(forms.Form):
    fecha = forms.DateField(widget=FechaInput())
    hasta = forms.DateField(label="Hasta (opcional, para rangos)", widget=FechaInput(), required=False)
    tipo = forms.ChoiceField(choices=DiaLibre.TIPOS)
    nota = forms.CharField(max_length=200, required=False)
    empleados = forms.ModelMultipleChoiceField(
        queryset=Empleado.objects.filter(activo=True), widget=forms.CheckboxSelectMultiple
    )

    def clean(self):
        c = super().clean()
        if c.get("hasta") and c.get("fecha") and c["hasta"] < c["fecha"]:
            raise forms.ValidationError("La fecha final es anterior a la inicial.")
        if c.get("hasta") and c.get("fecha") and (c["hasta"] - c["fecha"]).days > 62:
            raise forms.ValidationError("El rango máximo es de 2 meses.")
        return c


class MarcajeManualForm(forms.Form):
    tipo = forms.ChoiceField(choices=[t for t in Marcaje.TIPOS if t[0] != Marcaje.CHECADA])
    hora = forms.TimeField(widget=HoraInput())
    nota = forms.CharField(label="Motivo de la captura", max_length=200)


class ImportarForm(forms.Form):
    archivo = forms.FileField(help_text="Excel (.xlsx / .xls) o CSV exportado del lector Dahua")


def _inicio_quincena(hoy):
    return hoy.replace(day=1) if hoy.day <= 15 else hoy.replace(day=16)


class PeriodoForm(forms.Form):
    desde = forms.DateField(widget=FechaInput())
    hasta = forms.DateField(widget=FechaInput())
    empleado = forms.ModelChoiceField(queryset=Empleado.objects.all(), required=False, empty_label="Todos")

    def __init__(self, *a, max_dias=120, **kw):
        super().__init__(*a, **kw)
        self.max_dias = max_dias

    def clean(self):
        c = super().clean()
        if c.get("desde") and c.get("hasta"):
            if c["hasta"] < c["desde"]:
                raise forms.ValidationError("La fecha final es anterior a la inicial.")
            if (c["hasta"] - c["desde"]).days > self.max_dias:
                raise forms.ValidationError(
                    "El periodo máximo es de 1 año." if self.max_dias > 300 else "El periodo máximo es de 4 meses."
                )
        return c

    @staticmethod
    def periodos_rapidos(hoy):
        """(etiqueta, desde, hasta) para botones de acceso rápido."""
        q_ini = _inicio_quincena(hoy)
        if q_ini.day == 1:
            q_fin = q_ini.replace(day=15)
            ant_fin = q_ini - timedelta(days=1)
            ant_ini = ant_fin.replace(day=16)
        else:
            q_fin = (q_ini.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            ant_ini, ant_fin = q_ini.replace(day=1), q_ini.replace(day=15)
        mes_ini = hoy.replace(day=1)
        mes_fin = (mes_ini.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        mant_fin = mes_ini - timedelta(days=1)
        lunes = hoy - timedelta(days=hoy.weekday())
        return [
            ("Esta semana", lunes, lunes + timedelta(days=6)),
            ("Quincena actual", q_ini, q_fin),
            ("Quincena anterior", ant_ini, ant_fin),
            ("Mes actual", mes_ini, mes_fin),
            ("Mes anterior", mant_fin.replace(day=1), mant_fin),
        ]


class LoginForm(AuthenticationForm):
    """El usuario es el correo: se acepta en mayúsculas/minúsculas y con espacios.

    Bloquea temporalmente después de varios intentos fallidos (por usuario y por IP).
    """

    def clean_username(self):
        return (self.cleaned_data.get("username") or "").strip().lower()

    def _claves(self):
        from .utils import ip_cliente

        usuario = (self.data.get("username") or "").strip().lower()
        ip = ip_cliente(self.request) if self.request else ""
        return [f"login:u:{usuario}", f"login:ip:{ip}"]

    def clean(self):
        from django.conf import settings
        from django.core.cache import cache

        maximo, minutos = settings.LOGIN_MAX_INTENTOS, settings.LOGIN_BLOQUEO_MIN
        claves = self._claves()
        # por IP se permiten más intentos (varias personas detrás de la misma red de la oficina)
        if (cache.get(claves[0], 0) >= maximo) or (cache.get(claves[1], 0) >= maximo * 4):
            raise forms.ValidationError(
                f"Demasiados intentos fallidos. Espera {minutos} minutos o pide a un administrador que te envíe tu acceso.",
                code="bloqueado",
            )
        try:
            datos = super().clean()
        except forms.ValidationError:
            for k in claves:
                try:
                    cache.incr(k)
                except ValueError:
                    cache.set(k, 1, minutos * 60)
            raise
        cache.delete(claves[0])
        return datos


class NegocioForm(forms.ModelForm):
    class Meta:
        model = Configuracion
        fields = CAMPOS_NEGOCIO
        widgets = {"domicilio_fiscal": forms.Textarea(attrs={"rows": 2}), "domicilio_centro": forms.Textarea(attrs={"rows": 2})}

    def clean_rfc_empresa(self):
        import re

        v = (self.cleaned_data.get("rfc_empresa") or "").strip().upper()
        if v and not re.fullmatch(r"[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}", v):
            raise forms.ValidationError("El RFC no tiene el formato correcto (12 caracteres para persona moral).")
        return v


class EntradaForm(forms.ModelForm):
    class Meta:
        model = Configuracion
        fields = CAMPOS_ENTRADA
