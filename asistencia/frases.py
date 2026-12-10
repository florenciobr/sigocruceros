"""Frase motivacional del día (cambia cada día, la misma para todos)."""

from django.utils import timezone

FRASES = [
    ("El éxito es la suma de pequeños esfuerzos repetidos día tras día.", "Robert Collier"),
    ("No cuentes los días, haz que los días cuenten.", "Muhammad Ali"),
    ("Siempre parece imposible hasta que se hace.", "Nelson Mandela"),
    ("Fallas el 100 % de los tiros que no haces.", "Wayne Gretzky"),
    ("Tu actitud, no tu aptitud, determinará tu altitud.", "Zig Ziglar"),
    ("No tienes que ser grande para empezar, pero tienes que empezar para ser grande.", "Zig Ziglar"),
    ("La disciplina es el puente entre las metas y los logros.", "Jim Rohn"),
    ("La motivación te pone en marcha; el hábito te mantiene en camino.", "Jim Rohn"),
    ("Las oportunidades no suceden: las creas.", "Chris Grosser"),
    ("Un viaje de mil millas comienza con un solo paso.", "Lao Tse"),
    ("La única forma de hacer un gran trabajo es amar lo que haces.", "Steve Jobs"),
    ("La excelencia es hacer cosas comunes de una manera poco común.", "Booker T. Washington"),
    ("La diferencia entre lo ordinario y lo extraordinario es ese pequeño extra.", "Jimmy Johnson"),
    ("La suerte es lo que sucede cuando la preparación se encuentra con la oportunidad.", "Séneca"),
    ("Un cliente satisfecho es la mejor estrategia de negocios.", "Michael LeBoeuf"),
    ("Las ventas dependen de la actitud del vendedor, no de la del prospecto.", "W. Clement Stone"),
    ("El fracaso es la oportunidad de comenzar de nuevo, con más inteligencia.", "Henry Ford"),
    ("Si crees que puedes o crees que no puedes, en ambos casos tienes razón.", "Henry Ford"),
    ("Reunirse es un comienzo, mantenerse juntos es progreso, trabajar juntos es éxito.", "Henry Ford"),
    ("El talento gana partidos; el trabajo en equipo gana campeonatos.", "Michael Jordan"),
    ("He fallado una y otra vez en mi vida; por eso he tenido éxito.", "Michael Jordan"),
    ("Tus clientes más insatisfechos son tu mayor fuente de aprendizaje.", "Bill Gates"),
    ("La perseverancia no es una carrera larga: son muchas carreras cortas, una tras otra.", "Walter Elliot"),
    ("Ganar no lo es todo, pero querer ganar sí lo es.", "Vince Lombardi"),
    ("Haz lo que puedas, con lo que tengas, donde estés.", "Theodore Roosevelt"),
    ("El mejor momento para plantar un árbol fue hace 20 años; el segundo mejor es ahora.", "Proverbio chino"),
    ("La calidad significa hacer lo correcto cuando nadie está mirando.", "Henry Ford"),
    ("Cada «no» te acerca a un «sí».", "Mark Cuban"),
    ("Somos lo que hacemos repetidamente.", "Will Durant"),
    ("Empieza donde estás. Usa lo que tienes. Haz lo que puedas.", "Arthur Ashe"),
    ("El que tiene un porqué para vivir puede soportar casi cualquier cómo.", "Friedrich Nietzsche"),
]


def frase_del_dia(fecha=None):
    fecha = fecha or timezone.localdate()
    texto, autor = FRASES[fecha.toordinal() % len(FRASES)]
    return {"texto": texto, "autor": autor}
