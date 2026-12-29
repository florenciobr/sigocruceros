from datetime import date, time, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .cifrado import CampoCifrado
from django.utils import timezone


def lunes_de(d: date) -> date:
    return d - timedelta(days=d.weekday())


class Horario(models.Model):
    """Un turno: hora de entrada, salida y hora programada de comida."""

    nombre = models.CharField(max_length=60, unique=True)
    entrada = models.TimeField()
    salida = models.TimeField()
    comida_inicio = models.TimeField("inicio de comida")
    clave_plan = models.CharField(
        "clave en la planeación", max_length=5, blank=True,
        help_text="Cómo aparece este turno en el Excel de planeación mensual (1, 2, 3…).",
    )
    activo = models.BooleanField(default=True)
    corto_de = models.OneToOneField(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="corto", editable=False,
        verbose_name="versión con 1 hora menos de",
    )  # jueves y viernes de la semana en que se trabaja el sábado (46 h semanales desde 2027)

    class Meta:
        ordering = ["entrada", "nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.entrada:%H:%M}–{self.salida:%H:%M})"

    @property
    def etiqueta_corta(self):
        return f"{self.entrada:%H:%M}"


class Configuracion(models.Model):
    """Parámetros del sistema (solo existe un registro)."""

    aviso_privacidad = models.TextField("aviso de privacidad (texto revisado por el abogado)", blank=True)
    terminos_uso = models.TextField("términos de uso y acuerdo de registro de jornada", blank=True)
    pedir_aceptacion = models.BooleanField(
        "pedir aceptación al entrar", default=False,
        help_text="Al activarlo, cada persona debe aceptar el aviso y los términos antes de usar SIGO. "
                  "Si cambias los textos, sube la versión para que vuelvan a aceptar.",
    )
    documentos_version = models.PositiveIntegerField("versión de los documentos", default=1)
    puntos_agentes = models.BooleanField(
        "los agentes ven «Puntos» en Mi desempeño", default=False,
        help_text="Apagado: los agentes no ven ni capturan sus puntos; supervisoras y administradores siguen usando "
                  "Puntos del equipo e importación del Excel.",
    )
    rondin_instrucciones = models.TextField("instrucciones del rondín del comedor", blank=True, default="")
    rondin_aviso_hora = models.TimeField(
        "hora del recordatorio del rondín", default=time(12, 25),
        help_text="De lunes a sábado a esta hora se le recuerda por correo a quien le toca el rondín.",
    )
    ausencias_hora = models.TimeField(
        "hora para marcar ausencias en el planning", default=time(21, 30),
        help_text="A esta hora, quien debía trabajar y no checó entrada queda como AUS en el planning. "
                  "Si después aparece su checada (p. ej. al importar el Dahua), se quita sola.",
    )
    rondin_falta_hora = models.TimeField(
        "hora del aviso de rondín sin asignar", default=time(9, 0),
        help_text="A esta hora se avisa si de hoy al sábado hay días sin nadie para el rondín.",
    )
    rondin_aviso_correo = models.TextField(
        "a quién avisar si falta asignar el rondín", blank=True, default="f.balderas@cruiseline.eu",
        help_text="Si algún día de la semana no tiene a nadie (o quien lo tiene está de vacaciones), se avisa aquí.",
    )
    cierre_auto_correos = models.TextField(
        "correos que reciben el cierre automático", blank=True,
        help_text="Cada día a la hora indicada se les envía el cierre del día desde notificaciones@.",
    )
    cierre_auto_hora = models.TimeField("hora del cierre automático", default=time(21, 0))
    cierre_destinatarios = models.TextField(
        "correos del cierre diario de puntos", blank=True,
        help_text="Uno por línea o separados por coma. Se guardan con el primer envío y se reutilizan.",
    )
    nombre_empresa = models.CharField("nombre comercial", max_length=100, default="")
    # --- Mi negocio: datos de la empresa (se usan en documentos y constancias)
    razon_social = models.CharField("razón social", max_length=200, blank=True)
    regimen_capital = models.CharField("régimen de capital", max_length=120, blank=True,
                                       help_text="Como aparece en la constancia de situación fiscal.")
    rfc_empresa = models.CharField("RFC de la empresa", max_length=13, blank=True)
    regimen_fiscal = models.CharField("régimen fiscal", max_length=120, blank=True)
    registro_patronal = models.CharField("registro patronal IMSS", max_length=20, blank=True)
    domicilio_fiscal = models.TextField("domicilio fiscal", blank=True)
    domicilio_centro = models.TextField(
        "domicilio del centro de trabajo", blank=True,
        help_text="Donde se presta el trabajo y está el lector Dahua. Va en el convenio de registro de jornada.",
    )
    telefono_empresa = models.CharField("teléfono", max_length=30, blank=True)
    correo_contacto = models.EmailField("correo de contacto para el personal", blank=True)
    sitio_web = models.CharField("sitio web", max_length=120, blank=True)
    representante_legal = models.CharField("representante legal", max_length=150, blank=True)
    representante_puesto = models.CharField("puesto del representante", max_length=100, blank=True)
    responsable_rh = models.CharField("responsable de recursos humanos", max_length=150, blank=True)
    # --- Mi negocio: imagen
    logo = models.BinaryField("logotipo", null=True, blank=True, editable=False)
    logo_version = models.PositiveIntegerField(default=0, editable=False)
    color_principal = models.CharField("color principal", max_length=7, default="#1F1D47")
    color_acento = models.CharField("color de acento", max_length=7, default="#1A4A91")
    color_fondo = models.CharField("color de fondo", max_length=7, default="#F4F5FA")
    color_texto = models.CharField("color del texto", max_length=7, default="#1C1B3A")
    ICONOS_LINEAL, ICONOS_MARCADO, ICONOS_RECUADRO = "lineal", "marcado", "recuadro"
    estilo_iconos = models.CharField("estilo de íconos", max_length=12, default=ICONOS_LINEAL, choices=[
        (ICONOS_LINEAL, "Contorno"), (ICONOS_MARCADO, "Línea marcada"), (ICONOS_RECUADRO, "Fondo suave"),
        ("solido", "Activo sólido"),
    ])
    # --- Mi negocio: inicio de sesión
    mensaje_login = models.CharField(
        "mensaje de ayuda al entrar", max_length=160, blank=True,
        help_text="Aparece abajo del formulario de entrada. Ej.: ¿Problemas para entrar? Escribe a rh@tuempresa.com",
    )
    mostrar_frase = models.BooleanField("mostrar la frase del día", default=True)

    tolerancia_min = models.PositiveIntegerField(
        "minutos de tolerancia",
        default=10,
        help_text="Con 10, quien entra 9:10:59 llega a tiempo y desde las 9:11:00 es retardo.",
    )
    retardo_grave_min = models.PositiveIntegerField(
        "retardo grave (minutos)",
        default=25,
        help_text="Un solo retardo MAYOR a estos minutos hace perder el bono de puntualidad.",
    )
    max_retardos_puntualidad = models.PositiveIntegerField(
        "retardos permitidos para bono de puntualidad",
        default=3,
        help_text="Con MÁS de esta cantidad de retardos en el periodo se pierde el bono de puntualidad.",
    )
    max_retardos_despensa = models.PositiveIntegerField(
        "retardos permitidos para bono de despensa",
        default=5,
        help_text="Con MÁS de esta cantidad de retardos en el periodo se pierde el bono de despensa.",
    )

    descanso_min = models.PositiveIntegerField("duración de cada descanso (min)", default=15)
    comida_min = models.PositiveIntegerField("duración de la comida (min)", default=60)
    tolerancia_pausa_min = models.PositiveIntegerField(
        "tolerancia en la comida (min)",
        default=0,
        help_text="Minutos extra antes de marcar exceso en la comida. Los descansos no tienen tolerancia: "
                  "se excede desde el minuto 1.",
    )
    pc_solo_descansos = models.BooleanField(
        "en la computadora solo descansos y baño", default=True,
        help_text="Entrada, salida y comida se registran en el lector facial (Dahua). Quien trabaja en remoto o "
                  "tiene permiso de marcar desde el celular puede registrar todo en la computadora.")
    descanso_cuenta_retardo = models.BooleanField(
        "exceder un descanso cuenta como retardo", default=True,
        help_text="Cada descanso que se pasa de su tiempo (desde el minuto 1) suma un retardo para los bonos.")
    tolerancia_salida_min = models.PositiveIntegerField(
        "tolerancia de salida anticipada (min)", default=3,
        help_text="Si sale antes de su hora por más de estos minutos, se marca como salida anticipada.",
    )
    aviso_salida_tarde_min = models.PositiveIntegerField(
        "aviso de salida tardía (min)", default=10,
        help_text="Si sale más de estos minutos después de su hora, se marca como salida tardía (no es hora extra).",
    )
    desc1_min_despues_entrada = models.PositiveIntegerField(
        "descanso 1: desde (min después de la entrada)", default=120,
        help_text="El descanso 1 se puede tomar a partir de estos minutos después de su hora de entrada…",
    )
    desc1_min_antes_comida = models.PositiveIntegerField(
        "descanso 1: hasta (min antes de la comida)", default=60,
        help_text="…y a más tardar estos minutos antes de su hora de comida.",
    )
    desc2_min_despues_comida = models.PositiveIntegerField(
        "descanso 2: desde (min después de regresar de comer)", default=120,
    )
    desc2_min_antes_salida = models.PositiveIntegerField(
        "descanso 2: hasta (min antes de la salida)", default=60,
    )
    aviso_salida_agente_min = models.PositiveIntegerField(
        "avisar al agente si sale después de (min)", default=10,
        help_text="Al registrar su salida (y en Registros) se le pide salir a la hora de su horario.",
    )

    turno_rotacion_a = models.ForeignKey(
        Horario, on_delete=models.PROTECT, related_name="+", null=True, blank=True,
        verbose_name="turno A de la rotación",
    )
    turno_rotacion_b = models.ForeignKey(
        Horario, on_delete=models.PROTECT, related_name="+", null=True, blank=True,
        verbose_name="turno B de la rotación",
    )
    semana_referencia = models.DateField(
        "semana de referencia",
        null=True, blank=True,
        help_text="Un lunes en el que el grupo 1 tiene el turno A (y el grupo 2 el turno B). "
                  "A partir de ahí se alternan cada semana.",
    )
    trabaja_sabado = models.BooleanField(
        "se trabaja en sábado", default=False,
        help_text="Normalmente sábado y domingo son descanso. Los cambios por producción se marcan día por día "
                  "en Asistencia (código «Laborable»).",
    )
    hora_entrada_especial = models.TimeField(
        "hora de entrada en sábado, domingo y festivos", default=time(10, 0),
        help_text="Esos días el retardo se cuenta desde esta hora (con 10 min de tolerancia: 10:11 es retardo y "
                  "10:26 es retardo mayor a 25 min).",
    )
    hora_salida_especial = models.TimeField("hora de salida en sábado, domingo y festivos", default=time(19, 0))
    comida_especial_desde = models.TimeField(
        "sábado, domingo y festivos: la comida puede empezar desde", default=time(13, 0),
        help_text="Según producción unos comen a la 1, otros a las 2 o a las 3. Lo que se vigila es que dure lo permitido.",
    )
    comida_especial_hasta = models.TimeField("… y a más tardar a las", default=time(15, 0))
    falta_quita_despensa = models.BooleanField("una falta (AUS) quita los vales de despensa", default=True)
    falta_quita_puntualidad = models.BooleanField("una falta (AUS) quita el bono de puntualidad", default=False)

    vacaciones_tabla = models.TextField(
        "días de vacaciones por año de antigüedad",
        default="1:12\n2:14\n3:16\n4:18\n5:20\n6-10:22\n11-15:24\n16-20:26\n21-25:28\n26-30:30\n31-35:32",
        help_text="Una línea por año o rango de años: «año:días» o «desde-hasta:días». Valores de la Ley Federal del Trabajo (2023).",
    )
    vacaciones_en_dos_partes = models.BooleanField(
        "adelantar la mitad desde los 6 meses",
        default=True,
        help_text="Activado: desde los 6 meses de cada año de servicio se pueden pedir por adelantado hasta la mitad "
                  "de los días del siguiente aniversario (6 de 12, 7 de 14, 8 de 16…). Los días se suman completos "
                  "en cada aniversario y el adelanto se descuenta.",
    )
    dominio_correo = models.CharField(
        "dominio del correo de los empleados", max_length=100, default="",
        help_text="Al dar de alta, el correo se propone como nombreinterno@este-dominio.",
    )

    comida_precio = models.DecimalField(
        "precio de la comida (subsidiada)", max_digits=8, decimal_places=2, default=45,
        help_text="Primera comida del día, con subsidio.",
    )
    comida_precio_extra = models.DecimalField(
        "precio de comida extra", max_digits=8, decimal_places=2, default=95,
        help_text="Cada comida adicional del mismo día (sin subsidio). La registra un administrador.",
    )
    comida_hora_limite = models.TimeField(
        "hora límite para pedir o cancelar comida", default=time(13, 0),
        help_text="Después de esta hora ya no se puede pedir ni cancelar.",
    )
    dias_descanso_extra = models.TextField(
        "otros días sin comedor ni rondín", blank=True,
        help_text="Además de los de descanso obligatorio por ley (1 ene, 1er lunes de feb, 3er lunes de mar, 1 may, "
                  "16 sep, 3er lunes de nov, 25 dic). Uno por línea: «24/12/2026 Nochebuena».",
    )
    comida_minimo = models.PositiveSmallIntegerField(
        "mínimo de comidas para hacer el pedido", default=10,
        help_text="El comedor pide un mínimo por día. Si a la hora límite no se junta, ese día no se pide y a nadie "
                  "se le descuenta (los pedidos se cancelan solos). 0 = sin mínimo.",
    )
    comida_minimo_desde = models.DateField(
        "el mínimo aplica a comidas desde", null=True, blank=True,
        help_text="Días anteriores no se tocan.",
    )
    comida_dias_anticipacion = models.PositiveSmallIntegerField(
        "días hábiles de anticipación del pedido", default=1,
        help_text="1 = la comida se pide el día hábil anterior antes de la hora límite (la del lunes, el viernes). "
                  "0 = el mismo día.",
    )

    codigo_vigencia_min = models.PositiveIntegerField("vigencia del código (min)", default=10)
    codigo_max_intentos = models.PositiveIntegerField("intentos por código", default=5)
    ips_permitidas = models.TextField(
        "redes permitidas para marcar desde la computadora",
        blank=True,
        help_text="Opcional. Una IP o red por línea (ej. 192.168.1.0/24). Vacío = desde cualquier lugar.",
    )

    class Meta:
        verbose_name = "configuración"
        verbose_name_plural = "configuración"

    def __str__(self):
        return "Configuración"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        from .middleware import memoria

        (memoria() or {}).pop("configuracion", None)  # lo que siga en esta petición ya lee lo nuevo

    def clean(self):
        if self.semana_referencia and self.semana_referencia.weekday() != 0:
            raise ValidationError({"semana_referencia": "Debe ser un lunes."})

    @classmethod
    def get(cls):
        """La configuración. Dentro de una página se lee de la base una sola vez (ver middleware.UsuarioActual);
        cada llamada recibe su propia copia, para que un formulario con errores no altere lo que ven los demás."""
        import copy

        from .middleware import memoria

        m = memoria()
        obj = m.get("configuracion") if m is not None else None
        if obj is None:
            obj = cls.objects.select_related("turno_rotacion_a", "turno_rotacion_b").filter(pk=1).first()
            if obj is None:
                obj, _ = cls.objects.get_or_create(pk=1)
            if m is not None:
                m["configuracion"] = obj
        return copy.copy(obj) if m is not None else obj


class Empleado(models.Model):
    ROTATIVO = "ROTATIVO"
    FIJO = "FIJO"
    REMOTO = "REMOTO"
    TIPOS_HORARIO = [
        (ROTATIVO, "Rotativo (alterna cada semana)"),
        (FIJO, "Fijo (siempre el mismo horario)"),
        (REMOTO, "Remoto (elige su horario cada semana)"),
    ]
    GRUPOS = [(1, "Grupo 1"), (2, "Grupo 2")]

    numero = models.CharField(
        "número de empleado", max_length=30, unique=True,
        help_text="Debe coincidir con el ID de la persona en el lector Dahua.",
    )
    numero_nomina = models.CharField(
        "número de trabajador (Nomilínea)", max_length=30, blank=True,
        help_text="El número que usa el contador para la nómina en Nomilínea.",
    )
    nombre = models.CharField(
        "nombre interno", max_length=80, help_text="Como se le conoce en la empresa. Es el que aparece en pantallas y reportes."
    )
    nombre_completo = models.CharField("nombre real con apellidos", max_length=150, default="")
    email = models.EmailField("correo empresarial", unique=True)
    puesto = models.CharField(max_length=100, blank=True)
    # ---- Datos personales, fiscales y de nómina (para Contabilidad)
    apellido_paterno = models.CharField("apellido paterno", max_length=80, blank=True)
    apellido_materno = models.CharField("apellido materno", max_length=80, blank=True)
    nombres = models.CharField("nombre(s) del empleado", max_length=100, blank=True)
    rfc = CampoCifrado("RFC", limite=13, blank=True)
    regimen_fiscal = models.CharField("régimen fiscal", max_length=120, blank=True)
    curp = CampoCifrado("CURP", limite=18, blank=True)
    nss = CampoCifrado("número de seguro social", limite=11, blank=True)
    fecha_nacimiento = models.DateField("fecha de nacimiento", null=True, blank=True)
    infonavit = models.CharField("INFONAVIT", max_length=60, blank=True, help_text="«NO» o el número de crédito.")
    tipo_beneficios = models.CharField("tipo de beneficios", max_length=60, blank=True)
    prest_vacaciones = models.PositiveIntegerField("vacaciones (días por contrato)", null=True, blank=True)
    prima_vacacional = models.DecimalField("prima vacacional", max_digits=5, decimal_places=2, null=True, blank=True,
                                           help_text="Ej. 0.25 = 25 %.")
    aguinaldo_dias = models.PositiveIntegerField("aguinaldo (días)", null=True, blank=True)
    banco = models.CharField(max_length=60, blank=True)
    numero_cuenta = CampoCifrado("número de cuenta / CLABE", limite=30, blank=True)
    correo_personal = models.EmailField("correo electrónico personal", blank=True)
    periodicidad_pago = models.CharField("periodicidad del pago", max_length=30, blank=True)
    sueldo_diario = models.DecimalField("sueldo diario", max_digits=10, decimal_places=2, null=True, blank=True)
    sueldo_mensual = models.DecimalField("sueldo mensual", max_digits=12, decimal_places=2, null=True, blank=True)
    tipo_empleado = models.CharField("tipo de empleado", max_length=40, blank=True,
                                     help_text="Administrativo / Operativo / Confianza.")
    tipo_contrato = models.CharField("tipo de contrato", max_length=150, blank=True)
    tipo_jornada = models.CharField("tipo de jornada", max_length=40, blank=True)
    regimen_pago = models.CharField("régimen de pago", max_length=60, blank=True)
    sindicalizado = models.CharField(max_length=40, blank=True)
    comentarios = models.TextField(blank=True)

    tipo_horario = models.CharField(max_length=10, choices=TIPOS_HORARIO, default=ROTATIVO)
    grupo_rotacion = models.PositiveSmallIntegerField("grupo de rotación", choices=GRUPOS, default=1)
    horario_fijo = models.ForeignKey(
        Horario, on_delete=models.PROTECT, null=True, blank=True, related_name="empleados_fijos",
        help_text="Para empleados fijos. En remotos se usa si no eligieron horario esa semana.",
    )
    horario_alterno = models.ForeignKey(
        Horario, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        verbose_name="horario alterno",
        help_text="Otra hora de entrada que también es válida (p. ej. 8:30–13:30 o 9:00–14:00). Cada día se toma la "
                  "que corresponde a su hora de llegada, así no se le marca retardo si entra en la otra.",
    )
    marca_web = models.BooleanField("puede marcar desde su computadora", default=True)
    vista_direccion = models.BooleanField(
        "vista de Dirección", default=False,
        help_text="Entra a un panel de dirección (ventas, cumplimiento, tendencia, cobertura y vacaciones) con el menú "
                  "simplificado, y puede enviarse el resumen por correo con un botón. Debe ser administrador.",
    )
    marca_jornada_pc = models.BooleanField(
        "registra toda su jornada en la computadora (remoto)", default=False,
        help_text="Excepción para quien trabaja remoto o fuera de la oficina: registra entrada, comida y salida "
                  "(además de descansos y pausas) en SIGO desde su computadora, desde cualquier red, siempre con el "
                  "código que llega a su correo. Desmárcalo cuando vuelva a la oficina y regresará a checar en el Dahua.",
    )
    marca_celular = models.BooleanField(
        "puede registrar desde el celular", default=False,
        help_text="Excepción: deja registrar entrada, descansos, comida y salida desde el teléfono. Por regla nadie puede.",
    )
    checa_asistencia = models.BooleanField(
        "registra asistencia", default=True,
        help_text="Desmarca para directivos que no checan (no aparecen en Hoy, Asistencia, Planning ni reportes).",
    )
    comida_pago_aparte = models.BooleanField(
        "la comida se paga aparte", default=False,
        help_text="Sus pedidos del comedor no se descuentan en nómina; aparecen por separado.",
    )
    solo_entrada_salida = models.BooleanField(
        "solo entrada y salida", default=False,
        help_text="No tiene descansos ni comida: solo registra entrada y salida.",
    )

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="empleado"
    )
    activo = models.BooleanField(default=True)
    fecha_alta = models.DateField("fecha de ingreso a la empresa", default=timezone.localdate)
    captura_puntos = models.BooleanField(
        "captura puntos de venta", default=False,
        help_text="Agente que registra contratos, cabinas y puntos en «Mis puntos».",
    )
    es_supervisora = models.BooleanField(
        "supervisora de puntos de venta", default=False,
        help_text="Ve los puntos de todo el equipo y modifica la columna RESA.",
    )
    gestiona_puntos = models.BooleanField(
        "corrige puntos de todos y RESA", default=False,
        help_text="Sin ser supervisora, ve los puntos de todo el equipo y corrige los de cualquier agente y la columna RESA.",
    )
    supervisora = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="equipo",
        limit_choices_to={"es_supervisora": True}, verbose_name="equipo (supervisora)",
    )
    # La imagen vive en FotoEmpleado (aparte, para no cargarla en cada consulta); aquí solo si hay y su versión
    tiene_foto = models.BooleanField(default=False, editable=False)
    foto_version = models.PositiveIntegerField(default=0, editable=False)
    acceso_enviado = models.DateTimeField("último envío de contraseña", null=True, blank=True, editable=False)
    color_equipo = models.CharField(
        "color del equipo", max_length=7, blank=True,
        help_text="Solo supervisoras: color de su equipo en la planeación, p. ej. #FFFF00 (amarillo) o #00B0F0 (azul).",
    )
    alias_planeacion = models.CharField(
        "nombre en la planeación", max_length=60, blank=True,
        help_text="Si en el Excel de planeación aparece con otro nombre (p. ej. «CARLOS D.»).",
    )
    orden = models.PositiveIntegerField(
        "orden en lista", null=True, blank=True,
        help_text="Posición en las listas y reportes (como la lista del contador, por antigüedad). "
        "Si lo dejas vacío va al final, ordenado por fecha de ingreso.",
    )
    vac_usados_corte = models.PositiveIntegerField(
        "días de vacaciones ya usados en su periodo actual", default=0,
        help_text="Días que ya tomó de su periodo vigente antes de usar este sistema.",
    )
    vac_quedan_corte = models.IntegerField(
        "días de vacaciones que le quedan", null=True, blank=True,
        help_text="Días que le quedaban a la fecha de corte (capturados por RH). Puede ser negativo si se le "
        "adelantaron días antes de su aniversario. Si está vacío se usan los días usados.",
    )
    vac_corte = models.DateField(
        "fecha de captura de días usados", null=True, blank=True,
        help_text="Se llena sola al capturar los días ya usados.",
    )
    ajuste_vacaciones = models.IntegerField(
        "días extra por acuerdo", default=0,
        help_text="Días que un administrador concede de más (+) o descuenta (−) por acuerdo, fuera de lo que marca la ley.",
    )
    fecha_baja = models.DateField(null=True, blank=True)
    motivo_baja = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = [models.F("orden").asc(nulls_last=True), "fecha_alta", "numero"]

    def __str__(self):
        return f"{self.numero} · {self.nombre}"

    @property
    def nombre_de_pila(self) -> str:
        """Nombre(s) real(es) para saludar, p. ej. «Andrés» (no el nombre interno)."""
        if self.nombres.strip():
            base = self.nombres
        else:
            partes = self.nombre_completo.split()
            # El nombre real viene como «PATERNO MATERNO NOMBRES»
            base = " ".join(partes[2:]) if len(partes) >= 3 else (partes[-1] if partes else self.nombre)
        return " ".join(p.capitalize() for p in base.split())

    def save(self, *args, **kwargs):
        # Con apellidos y nombre capturados por separado, el nombre real se arma solo: «PATERNO MATERNO NOMBRES»
        partes = [x.strip() for x in (self.apellido_paterno, self.apellido_materno, self.nombres) if x and x.strip()]
        if self.nombres.strip() and self.apellido_paterno.strip():
            self.nombre_completo = " ".join(partes).upper()[:150]
        for c in ("rfc", "curp"):
            setattr(self, c, (getattr(self, c) or "").strip().upper())
        super().save(*args, **kwargs)

    @property
    def es_agente(self):
        """Agente de ventas: captura puntos. Supervisoras, administrativos, contador e IT no cuentan como agentes."""
        return self.captura_puntos and not self.es_supervisora and not self.gestiona_puntos

    @property
    def clave_orden(self):
        """Para ordenar en Python igual que en la base: orden en lista, luego antigüedad."""
        return (self.orden is None, self.orden or 0, self.fecha_alta, self.numero)

    def clean(self):
        if self.tipo_horario == self.FIJO and not self.horario_fijo_id:
            raise ValidationError({"horario_fijo": "Selecciona el horario fijo."})

    def activo_en(self, fecha: date) -> bool:
        if fecha < self.fecha_alta:
            return False
        if self.fecha_baja and fecha > self.fecha_baja:
            return False
        return True


class AsignacionSemanal(models.Model):
    """Horario de un empleado para una semana concreta (lunes a domingo).

    Sustituye al cálculo automático (rotación / fijo). Los remotos la crean al elegir su horario.
    """

    empleado = models.ForeignKey(Empleado, on_delete=models.CASCADE, related_name="asignaciones")
    semana = models.DateField(help_text="Lunes de la semana")
    horario = models.ForeignKey(Horario, on_delete=models.PROTECT)
    elegido_por_empleado = models.BooleanField(default=False)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        unique_together = [("empleado", "semana")]
        ordering = ["semana"]

    def save(self, *args, **kwargs):
        self.semana = lunes_de(self.semana)
        super().save(*args, **kwargs)


class DiaLibre(models.Model):
    SABADO = "SABADO"
    VACACIONES = "VACACIONES"
    PERMISO = "PERMISO"
    INCAPACIDAD = "INCAPACIDAD"
    FESTIVO = "FESTIVO"
    TIPOS = [
        (SABADO, "Sábado de descanso por productividad"),
        (VACACIONES, "Vacaciones"),
        (PERMISO, "Permiso"),
        (INCAPACIDAD, "Incapacidad"),
        (FESTIVO, "Día festivo"),
    ]
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="dias_libres")
    fecha = models.DateField(db_index=True)
    tipo = models.CharField(max_length=12, choices=TIPOS, default=SABADO)
    nota = models.CharField(max_length=200, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        unique_together = [("empleado", "fecha")]
        ordering = ["-fecha"]
        verbose_name = "día libre"
        verbose_name_plural = "días libres"


class Importacion(models.Model):
    PENDIENTE = "PENDIENTE"
    APLICADA = "APLICADA"
    DAHUA = "DAHUA"
    EMPLEADOS = "EMPLEADOS"
    PLANEACION = "PLANEACION"
    tipo = models.CharField(max_length=10, default=DAHUA)
    nombre_archivo = models.CharField(max_length=255)
    contenido = models.BinaryField(editable=False)
    estado = models.CharField(max_length=10, default=PENDIENTE)
    subido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)
    total_filas = models.PositiveIntegerField(default=0)
    importados = models.PositiveIntegerField(default=0)
    duplicados = models.PositiveIntegerField(default=0)
    sin_empleado = models.JSONField(default=list, blank=True)
    errores = models.JSONField(default=list, blank=True)
    fecha_min = models.DateField(null=True, blank=True)
    fecha_max = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-creado"]
        verbose_name = "importación Dahua"
        verbose_name_plural = "importaciones Dahua"


class Marcaje(models.Model):
    ENTRADA = "ENTRADA"
    SALIDA = "SALIDA"
    DESC1_INI = "DESC1_INI"
    DESC1_FIN = "DESC1_FIN"
    COMIDA_INI = "COMIDA_INI"
    COMIDA_FIN = "COMIDA_FIN"
    DESC2_INI = "DESC2_INI"
    DESC2_FIN = "DESC2_FIN"
    BANO_INI = "BANO_INI"
    BANO_FIN = "BANO_FIN"
    CHECADA = "CHECADA"
    TIPOS = [
        (ENTRADA, "Entrada"),
        (DESC1_INI, "Sale a descanso 1"),
        (DESC1_FIN, "Regresa de descanso 1"),
        (COMIDA_INI, "Sale a comer"),
        (COMIDA_FIN, "Regresa de comer"),
        (DESC2_INI, "Sale a descanso 2"),
        (DESC2_FIN, "Regresa de descanso 2"),
        (SALIDA, "Salida"),
        (BANO_INI, "Inicia pausa"),
        (BANO_FIN, "Termina pausa"),
        (CHECADA, "Checada en lector facial"),
    ]

    WEB = "WEB"
    DAHUA = "DAHUA"
    MANUAL = "MANUAL"
    ORIGENES = [(WEB, "Computadora (con código)"), (DAHUA, "Lector facial Dahua"), (MANUAL, "Captura manual RH")]

    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="marcajes")
    fecha_hora = models.DateTimeField(db_index=True)
    tipo = models.CharField(max_length=12, choices=TIPOS)
    origen = models.CharField(max_length=6, choices=ORIGENES)
    ip = models.GenericIPAddressField(null=True, blank=True)
    importacion = models.ForeignKey(Importacion, on_delete=models.SET_NULL, null=True, blank=True, related_name="marcajes")
    anulado = models.BooleanField(default=False)
    nota = models.CharField(max_length=200, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["fecha_hora"]
        indexes = [models.Index(fields=["empleado", "fecha_hora"])]
        constraints = [
            models.UniqueConstraint(
                fields=["empleado", "fecha_hora", "origen"],
                condition=models.Q(origen="DAHUA"),
                name="dahua_sin_duplicados",
            )
        ]

    def __str__(self):
        return f"{self.empleado.numero} {self.get_tipo_display()} {timezone.localtime(self.fecha_hora):%Y-%m-%d %H:%M}"

    @property
    def fecha_local(self):
        return timezone.localtime(self.fecha_hora).date()


class CodigoVerificacion(models.Model):
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="codigos")
    accion = models.CharField(max_length=12, choices=Marcaje.TIPOS)
    codigo_hash = models.CharField(max_length=100)
    solicitado_en = models.DateTimeField(help_text="Momento en que presionó el botón (hora oficial del registro)")
    expira = models.DateTimeField()
    intentos = models.PositiveSmallIntegerField(default=0)
    usado = models.BooleanField(default=False)
    invalidado = models.BooleanField(default=False)
    ip = models.GenericIPAddressField(null=True, blank=True)
    marcaje = models.OneToOneField(Marcaje, on_delete=models.SET_NULL, null=True, blank=True, related_name="codigo")
    motivo = models.CharField(max_length=120, blank=True, help_text="Pausa: WC, llamada personal u otro motivo")

    class Meta:
        ordering = ["-solicitado_en"]


class SolicitudVacaciones(models.Model):
    PENDIENTE = "PENDIENTE"
    APROBADA = "APROBADA"
    RECHAZADA = "RECHAZADA"
    CANCELADA = "CANCELADA"
    ESTADOS = [(PENDIENTE, "Pendiente"), (APROBADA, "Aprobada"), (RECHAZADA, "Rechazada"), (CANCELADA, "Cancelada")]

    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="solicitudes_vacaciones")
    desde = models.DateField()
    hasta = models.DateField()
    dias = models.PositiveIntegerField(help_text="Días laborables que abarca")
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE, db_index=True)
    comentario = models.CharField("comentario del empleado", max_length=300, blank=True)
    lote = models.CharField(max_length=32, blank=True, db_index=True)  # días pedidos juntos en el calendario (uno por registro)
    respuesta = models.CharField("comentario de RH", max_length=300, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    resuelto_en = models.DateTimeField(null=True, blank=True)
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-desde"]
        verbose_name = "solicitud de vacaciones"
        verbose_name_plural = "solicitudes de vacaciones"
        indexes = [models.Index(fields=["estado", "desde", "hasta"], name="vac_estado_fechas")]

    def __str__(self):
        return f"{self.empleado.nombre}: {self.desde:%d/%m/%Y}–{self.hasta:%d/%m/%Y} ({self.get_estado_display()})"

    @property
    def color(self):
        return {"PENDIENTE": "ambar", "APROBADA": "verde", "RECHAZADA": "rojo"}.get(self.estado, "gris")


class MenuDia(models.Model):
    """Menú de un día: hasta 3 opciones de platillo y 3 opciones de guarnición."""

    fecha = models.DateField(unique=True)
    platillo_1 = models.CharField("platillo opción 1", max_length=150)
    platillo_2 = models.CharField("platillo opción 2", max_length=150, blank=True)
    platillo_3 = models.CharField("platillo opción 3", max_length=150, blank=True)
    guarnicion_1 = models.CharField("guarnición opción 1", max_length=150, blank=True)
    guarnicion_2 = models.CharField("guarnición opción 2", max_length=150, blank=True)
    guarnicion_3 = models.CharField("guarnición opción 3", max_length=150, blank=True)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["fecha"]
        verbose_name = "menú del día"
        verbose_name_plural = "menú"

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y}: {', '.join(self.platillos)}"

    @property
    def platillos(self):
        return [p for p in (self.platillo_1, self.platillo_2, self.platillo_3) if p]

    @property
    def guarniciones(self):
        return [g for g in (self.guarnicion_1, self.guarnicion_2, self.guarnicion_3) if g]


class PedidoComida(models.Model):
    ACTIVO = "ACTIVO"
    CANCELADO = "CANCELADO"
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="pedidos_comida")
    fecha = models.DateField(db_index=True)
    precio = models.DecimalField(max_digits=8, decimal_places=2)
    platillo = models.CharField(max_length=150, blank=True)
    guarnicion1 = models.CharField("guarnición 1", max_length=150, blank=True)
    guarnicion2 = models.CharField("guarnición 2", max_length=150, blank=True)
    extra = models.BooleanField(default=False, help_text="Comida adicional autorizada por un administrador")
    estado = models.CharField(max_length=10, default=ACTIVO, db_index=True)
    nota = models.CharField(max_length=200, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cancelado_en = models.DateTimeField(null=True, blank=True)
    cancelado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["fecha", models.F("empleado__orden").asc(nulls_last=True), "empleado__fecha_alta"]
        constraints = [
            models.UniqueConstraint(
                fields=["empleado", "fecha"], condition=models.Q(extra=False, estado="ACTIVO"), name="una_comida_por_dia"
            )
        ]


class CodigoDia(models.Model):
    """Código de asistencia puesto a mano por un administrador para un empleado y un día.

    Sustituye al código que el sistema calcula (p. ej. retardo justificado → A, falta justificada → ABPP,
    suspensión → SUSP). El código especial LAB marca un día de descanso como laborable (por producción).
    """

    LAB = "LAB"
    CODIGOS = [
        ("A", "A · Asistencia"),
        ("AB", "AB · Asistencia con retardo"),
        ("ABC", "ABC · Retardo mayor a 25 min"),
        ("AUS", "AUS · Falta"),
        ("R", "R · Descanso"),
        ("RW", "RW · Descanso trabajado"),
        ("V", "V · Vacaciones"),
        ("I", "I · Incapacidad IMSS"),
        ("ABP", "ABP · Permiso sin goce de sueldo"),
        ("ABPP", "ABPP · Permiso con goce de sueldo"),
        ("OH", "OH · Día festivo oficial"),
        ("OHW", "OHW · Festivo trabajado"),
        ("TD", "TD · Día de baja"),
        ("FL", "FL · Permiso por defunción"),
        ("SUSP", "SUSP · Suspensión"),
        (LAB, "Laborable por producción (se calcula A / AB / AUS)"),
    ]
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="codigos_dia")
    fecha = models.DateField(db_index=True)
    codigo = models.CharField(max_length=5, choices=CODIGOS)
    nota = models.CharField(max_length=200, blank=True)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        unique_together = [("empleado", "fecha")]
        ordering = ["fecha"]
        verbose_name = "código manual de asistencia"
        verbose_name_plural = "códigos manuales de asistencia"


class PlanDia(models.Model):
    """Lo que dice la planeación mensual (Excel de RH) para un empleado en un día."""

    DESCANSO = "R"
    CODIGOS = [
        ("", "Trabaja"), ("R", "Descanso"), ("V", "Vacaciones"), ("AUS", "Ausencia"), ("SUSP", "Suspensión"),
        ("OH", "Festivo"), ("I", "Incapacidad"), ("ABPP", "Permiso con goce"), ("ABP", "Permiso sin goce"),
    ]
    empleado = models.ForeignKey(Empleado, on_delete=models.CASCADE, related_name="plan")
    fecha = models.DateField(db_index=True)
    horario = models.ForeignKey(Horario, on_delete=models.PROTECT, null=True, blank=True)
    codigo = models.CharField(max_length=5, blank=True, choices=CODIGOS)
    valor = models.CharField("valor en el Excel", max_length=30, blank=True)
    origen = models.CharField(max_length=10, default="EXCEL")  # EXCEL, MANUAL o AUTO (ausencia del fin del día)
    actualizado = models.DateTimeField(auto_now=True)
    # AUS que puso el sistema al final del día; guarda lo que había para regresarlo si aparece la checada
    aus_automatico = models.BooleanField(default=False)
    codigo_previo = models.CharField(max_length=5, blank=True)
    creado_por_aus = models.BooleanField(default=False)

    class Meta:
        ordering = ["fecha"]
        constraints = [models.UniqueConstraint(fields=["empleado", "fecha"], name="un_plan_por_dia")]

    @property
    def etiqueta(self):
        if self.horario_id and not self.codigo:
            return self.horario.clave_plan or self.horario.etiqueta_corta
        return {"R": "D", "V": "VAC"}.get(self.codigo, self.codigo)


class RegistroPuntos(models.Model):
    """Lo que un agente (o RESA, si empleado está vacío) registró de ventas en un día."""

    CAMPOS = [
        ("contratos", "Contratos"), ("cabinas", "Cabinas"), ("puntos_contrato", "Puntos/contrato"),
        ("ad", "AD"), ("puntos_ad", "Puntos AD"), ("etapa4", "Etapa 4"), ("puntos_e4", "Puntos E4"),
    ]
    DECIMALES = {"contratos", "cabinas", "puntos_contrato", "ad", "puntos_ad", "etapa4", "puntos_e4"}  # todo admite decimales

    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, null=True, blank=True, related_name="puntos")
    fecha = models.DateField(db_index=True)
    contratos = models.DecimalField("contratos", max_digits=8, decimal_places=2, default=0)
    cabinas = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    puntos_contrato = models.DecimalField("puntos/contrato", max_digits=8, decimal_places=2, default=0)
    ad = models.DecimalField("AD", max_digits=8, decimal_places=2, default=0)
    puntos_ad = models.DecimalField("puntos AD", max_digits=8, decimal_places=2, default=0)
    etapa4 = models.DecimalField("etapa 4", max_digits=8, decimal_places=2, default=0)
    puntos_e4 = models.DecimalField("puntos E4", max_digits=8, decimal_places=2, default=0)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["fecha"]
        constraints = [
            models.UniqueConstraint(fields=["empleado", "fecha"], name="puntos_un_registro_por_dia"),
            models.UniqueConstraint(fields=["fecha"], condition=models.Q(empleado__isnull=True), name="puntos_una_resa_por_dia"),
        ]

    @property
    def es_resa(self):
        return self.empleado_id is None

    def vacio(self):
        return not any(getattr(self, c) for c, _ in self.CAMPOS)


class MetaPuntos(models.Model):
    """Meta mensual de puntos por grupo de antigüedad (la editan supervisoras y administradores)."""

    mes = models.DateField(unique=True, help_text="Primer día del mes.")
    meta_anio = models.DecimalField("meta: más de 1 año", max_digits=7, decimal_places=2, default=22)
    meta_semestre = models.DecimalField("meta: de 6 a 12 meses", max_digits=7, decimal_places=2, default=18)
    meta_global = models.DecimalField("meta global del equipo", max_digits=9, decimal_places=2, null=True, blank=True)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="+")
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-mes"]


class CierreDiario(models.Model):
    """Cierre del día de puntos de venta (lo captura la supervisora y se envía por correo a las 9 PM)."""

    CAMPOS = [
        ("agents", "Agents"), ("bk", "BK"), ("reports_ad", "Reports/AD"),
        ("points_bk", "Points BK"), ("points_report_ad", "Points Report/AD"), ("total_points", "Total points"),
    ]
    DECIMALES = {"bk", "reports_ad", "points_bk", "points_report_ad", "total_points"}

    fecha = models.DateField(unique=True)
    agents = models.PositiveIntegerField(default=0)
    bk = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    reports_ad = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    points_bk = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    points_report_ad = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    total_points = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="+")
    actualizado = models.DateTimeField(auto_now=True)
    enviado_en = models.DateTimeField(null=True, blank=True)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    enviado_a = models.TextField(blank=True)

    class Meta:
        ordering = ["-fecha"]


class EnvioProgramado(models.Model):
    """Registro de envíos automáticos (evita mandar dos veces el mismo día)."""

    tipo = models.CharField(max_length=40)
    fecha = models.DateField()
    enviado_en = models.DateTimeField(auto_now_add=True)
    resultado = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tipo", "fecha"], name="envio_unico_por_dia")]


class CierreEnvio(models.Model):
    """Copia de lo que se envió en cada cierre (los datos tal como salieron en el correo)."""

    MANUAL = "MANUAL"
    AUTOMATICO = "AUTO"
    fecha = models.DateField(db_index=True)
    tipo = models.CharField(max_length=10, default=MANUAL)
    enviado_en = models.DateTimeField(auto_now_add=True)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    destinatarios = models.TextField(blank=True)
    capturado = models.BooleanField(default=True)
    agents = models.PositiveIntegerField(default=0)
    bk = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    reports_ad = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    points_bk = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    points_report_ad = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    total_points = models.DecimalField(max_digits=9, decimal_places=2, default=0)

    class Meta:
        ordering = ["-fecha", "-enviado_en"]


class CambioHorario(models.Model):
    """Intercambio de horario de un día entre dos personas (p. ej. Celia entra a las 9 y Denis a las 11).

    Manda sobre el horario fijo, la planeación y las asignaciones: con él se calculan retardo, descansos, comida y salida.
    """

    fecha = models.DateField(db_index=True)
    empleado = models.ForeignKey(Empleado, on_delete=models.CASCADE, related_name="cambios_horario")
    horario = models.ForeignKey(Horario, on_delete=models.PROTECT)
    con = models.ForeignKey(Empleado, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                            verbose_name="cambió con")
    motivo = models.CharField(max_length=200, blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "empleado__orden"]
        constraints = [models.UniqueConstraint(fields=["empleado", "fecha"], name="un_cambio_por_dia")]


RONDIN_INSTRUCCIONES = """Revisar muy bien el refrigerador, área de comida y fregadero, ya que es importante mantenerlos limpios, ordenados y en buenas condiciones de higiene.
Toda la comida debe estar etiquetada; si no, dejarla en la mesa para que se etiquete o se tire.
No debe haber trastes sucios en el fregadero.
No debe permanecer comida por más de 3 días. La única excepción es lo que se deje de viernes para lunes, pero el lunes por la tarde ya no debería quedar (salud e higiene).
La basura debe depositarse donde corresponde.
Cambiar los garrafones con agua en caso de estar vacíos (si necesitas ayuda para moverlos, pídela sin problema).
Procurar que cada cosa quede nuevamente en su lugar."""


class RondinComedor(models.Model):
    """Rondín de limpieza del comedor: a quién le toca cada día y si hizo las dos revisiones."""

    fecha = models.DateField(unique=True)
    empleado = models.ForeignKey(Empleado, on_delete=models.CASCADE, related_name="rondines")
    hecho_1 = models.DateTimeField("1.er rondín hecho", null=True, blank=True)
    hecho_2 = models.DateTimeField("2.º rondín hecho", null=True, blank=True)
    hecho_1_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+", help_text="Administrador que lo marcó (vacío = lo marcó el agente)")
    hecho_2_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    nota = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["fecha"]

    @property
    def horas(self):
        """Lunes a viernes 12:30 y 19:00; sábado 13:00 y 18:00."""
        return (time(13, 0), time(18, 0)) if self.fecha.weekday() == 5 else (time(12, 30), time(19, 0))


class Bitacora(models.Model):
    """Registro inmutable de cambios a la evidencia laboral (quién, cuándo, valor anterior y nuevo).

    En PostgreSQL un disparador impide modificar o borrar filas de esta tabla.
    """

    CREAR, CAMBIAR, BORRAR = "CREAR", "CAMBIAR", "BORRAR"
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    usuario_texto = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    accion = models.CharField(max_length=8)
    modelo = models.CharField(max_length=40, db_index=True)
    objeto_id = models.BigIntegerField(null=True)
    empleado_id_ref = models.BigIntegerField(null=True, db_index=True)
    empleado_texto = models.CharField(max_length=150, blank=True)
    antes = models.JSONField(null=True, blank=True)
    despues = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha", "-id"]


class AjusteVacaciones(models.Model):
    """Corrección manual del saldo de vacaciones hecha por RH o un administrador, con su motivo."""

    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="ajustes_vacaciones")
    fecha = models.DateField()
    antes = models.IntegerField("le quedaban")
    despues = models.IntegerField("le quedan")
    motivo = models.CharField(max_length=300)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado", "-id"]

    @property
    def diferencia(self):
        return self.despues - self.antes


class AceptacionDocumento(models.Model):
    """Constancia de que la persona leyó y aceptó el aviso de privacidad y los términos de uso (con versión)."""

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="aceptaciones")
    version = models.PositiveIntegerField()
    acepta_biometria = models.BooleanField("consiente el uso de huella o rostro en el reloj", default=False)
    fecha = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha"]
        constraints = [models.UniqueConstraint(fields=["usuario", "version"], name="una_aceptacion_por_version")]


class DocumentoEmpleado(models.Model):
    """Expediente laboral: documentos del empleado en PDF o imagen, guardados cifrados en la base."""

    # (clave, nombre, etapa, se pide al dar de alta)
    TIPOS = [
        ("INE", "Identificación oficial (INE o pasaporte)", "Identificación", True),
        ("CURP", "CURP", "Identificación", True),
        ("CSF", "Constancia de situación fiscal (RFC)", "Identificación", True),
        ("NSS", "Número de Seguridad Social (IMSS)", "Identificación", True),
        ("ACTA", "Acta de nacimiento", "Identificación", True),
        ("DOMICILIO", "Comprobante de domicilio", "Identificación", True),
        ("ESTUDIOS", "Comprobante de estudios", "Identificación", False),
        ("CUENTA", "Datos bancarios para nómina (estado de cuenta o CLABE)", "Identificación", False),
        ("INFONAVIT", "Aviso de retención INFONAVIT / FONACOT", "Identificación", False),
        ("SOLICITUD", "Solicitud de empleo o currículum", "Contratación", False),
        ("CONTRATO", "Contrato individual de trabajo firmado", "Contratación", True),
        ("ALTA_IMSS", "Aviso de alta ante el IMSS", "Contratación", True),
        ("AVISO", "Aviso de privacidad firmado", "Contratación", True),
        ("BIOMETRICO", "Consentimiento de datos biométricos (Dahua)", "Contratación", True),
        ("CONVENIO", "Convenio de registro electrónico de jornada", "Contratación", True),
        ("ANEXO", "Anexo de asignación de cuenta (nombre interno y correo)", "Contratación", True),
        ("REGLAMENTO", "Acuse del reglamento interior de trabajo", "Contratación", False),
        ("MEDICO", "Certificado médico de aptitud para el puesto", "Contratación", False),
        ("MODIFICATORIO", "Convenio modificatorio (horario, puesto o sueldo)", "Durante la relación", False),
        ("ACTA_ADM", "Acta administrativa", "Durante la relación", False),
        ("INCAPACIDAD", "Incapacidad del IMSS", "Durante la relación", False),
        ("JUSTIFICANTE", "Justificante de ausencia (permiso, cita, defunción…)", "Durante la relación", False),
        ("VACACIONES", "Constancia de vacaciones firmada", "Durante la relación", False),
        ("DC3", "Constancia de capacitación (DC-3)", "Durante la relación", False),
        ("RENUNCIA", "Renuncia voluntaria firmada", "Terminación", False),
        ("FINIQUITO", "Finiquito o convenio de terminación", "Terminación", False),
        ("BAJA_IMSS", "Aviso de baja ante el IMSS", "Terminación", False),
        ("OTRO", "Otro documento", "Otros", False),
    ]
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="documentos")
    tipo = models.CharField(max_length=14, choices=[(t[0], t[1]) for t in TIPOS])
    archivo = models.BinaryField(editable=False)  # cifrado
    nombre_archivo = models.CharField(max_length=200)
    mime = models.CharField(max_length=60)
    tamano = models.PositiveIntegerField(default=0)
    vence = models.DateField("vence", null=True, blank=True, help_text="Para identificaciones o contratos con vigencia.")
    nota = models.CharField(max_length=200, blank=True)
    desde = models.DateField("justifica desde", null=True, blank=True,
                             help_text="Incapacidades y justificantes: primer día de ausencia que cubre.")
    hasta = models.DateField("justifica hasta", null=True, blank=True)
    subido = models.DateTimeField(auto_now_add=True)
    subido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        ordering = ["empleado", "tipo", "-subido"]
        verbose_name = "documento del expediente"


class VentanaDescanso(models.Model):
    """Horario en que se puede salir a cada descanso según la hora de entrada del turno.

    El descanso solo se puede iniciar dentro de su ventana; fuera de ella la computadora lo niega.
    Si un día o una hora de entrada no tiene ventana aquí, se usa la regla general de Configuración.
    """

    LV, SAB, DOM = "LV", "S", "D"
    DIAS = [(LV, "Lunes a viernes"), (SAB, "Sábado"), (DOM, "Domingo y festivos")]

    dias = models.CharField("días", max_length=2, choices=DIAS, default=LV)
    hora_entrada = models.TimeField("turno que entra a las")
    desc1_desde = models.TimeField("descanso 1 desde")
    desc1_hasta = models.TimeField("descanso 1 hasta")
    desc2_desde = models.TimeField("descanso 2 desde", null=True, blank=True)
    desc2_hasta = models.TimeField("descanso 2 hasta", null=True, blank=True)
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["dias", "hora_entrada"]
        constraints = [models.UniqueConstraint(fields=["dias", "hora_entrada"], name="ventana_descanso_unica")]
        verbose_name = "horario de descanso"
        verbose_name_plural = "horarios de descanso"

    def __str__(self):
        return f"{self.get_dias_display()} · entrada {self.hora_entrada:%H:%M}"

    @staticmethod
    def grupo(fecha, festivo=False) -> str:
        if festivo or fecha.weekday() == 6:
            return VentanaDescanso.DOM
        return VentanaDescanso.SAB if fecha.weekday() == 5 else VentanaDescanso.LV


class PeriodoGasto(models.Model):
    """Fondo para gastos (por lo general mensual): cuánto se asigna y para qué fechas."""

    nombre = models.CharField(max_length=80)
    desde = models.DateField()
    hasta = models.DateField()
    asignado = models.DecimalField("monto asignado", max_digits=10, decimal_places=2, default=4000)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-desde"]

    def __str__(self):
        return self.nombre


class Gasto(models.Model):
    fecha = models.DateField(db_index=True)
    concepto = models.CharField(max_length=150)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    comprobante = models.BinaryField(null=True, blank=True, editable=False)
    comprobante_tipo = models.CharField(max_length=40, blank=True)  # image/jpeg o application/pdf
    comprobante_nombre = models.CharField(max_length=150, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+")

    class Meta:
        ordering = ["fecha", "creado"]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y} {self.concepto} ${self.monto}"


class FotoEmpleado(models.Model):
    """Foto del trabajador: JPEG cuadrado de 320 px (services/fotos.py)."""

    empleado = models.OneToOneField(Empleado, on_delete=models.CASCADE, primary_key=True, related_name="foto")
    imagen = models.BinaryField()
    actualizada = models.DateTimeField(auto_now=True)
    subida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")


class RevisionMinimoComida(models.Model):
    """Registro de que un día del comedor ya se revisó contra el mínimo a su hora límite (se revisa una sola vez).

    Así, lo que el administrador, Contabilidad o Dirección registren después de la hora límite ya no se cancela.
    """

    fecha = models.DateField(unique=True)
    revisado_en = models.DateTimeField(auto_now_add=True)
    pedidas = models.PositiveSmallIntegerField(default=0)
    cancelado = models.BooleanField(default=False)
    reactivado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name="+")

    class Meta:
        ordering = ["-fecha"]


class Conexion(models.Model):
    """Última vez que cada usuario usó SIGO y desde dónde. Una fila por usuario: no guarda historial."""

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True,
                                   related_name="conexion")
    ultima = models.DateTimeField()
    ip = models.GenericIPAddressField(null=True, blank=True)
    dispositivo = models.CharField(max_length=60, blank=True)
    salio = models.BooleanField(default=False)  # presionó «Salir» o se cerró su sesión
