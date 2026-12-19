"""Contenido del sitio público. Editá los textos acá para adaptarlos a tu taller."""

SERVICIOS = [
    {
        "slug": "mecanica-ligera",
        "numero": "01",
        "nombre": "Mantenimiento y mecánica ligera",
        "bajada": "Service, frenos, filtros, batería y todo lo que mantiene tu auto en condiciones día a día.",
        "titulo": "Mantenimiento preventivo para que tu auto no te deje a pie",
        "texto": ("Cambiamos aceite y filtros, revisamos frenos, batería, luces, correas y niveles, y dejamos "
                  "tu vehículo al día con las indicaciones del fabricante. Un buen mantenimiento evita arreglos "
                  "grandes y costosos más adelante."),
        "pasos": [
            ("Revisión inicial", "Inspeccionamos el vehículo y registramos el kilometraje y lo que te preocupa."),
            ("Presupuesto claro", "Te pasamos el detalle de trabajos y repuestos antes de empezar. Vos aprobás."),
            ("Trabajo en taller", "Hacemos el service y las reparaciones acordadas con repuestos adecuados al modelo."),
            ("Control y entrega", "Verificamos el resultado, te avisamos y te explicamos lo que se hizo."),
        ],
        "incluye": ["Cambio de aceite y filtros", "Frenos: pastillas, discos y líquido", "Batería y sistema de carga",
                    "Correas, bujías y luces", "Scanner y revisión de testigos"],
        "faqs": [
            ("¿Cada cuánto conviene hacer el service?", "Depende de cada vehículo y del uso. Lo más seguro es seguir el plan de mantenimiento del manual del fabricante; te ayudamos a interpretarlo."),
            ("¿Puedo traer mis propios repuestos?", "Consultanos antes. Preferimos trabajar con repuestos que podamos garantizar, pero lo hablamos caso por caso."),
            ("¿Me avisan si encuentran algo más?", "Sí. Si aparece otro problema, te lo informamos con el presupuesto y no se hace nada sin tu aprobación."),
        ],
    },
    {
        "slug": "mecanica-pesada",
        "numero": "02",
        "nombre": "Mecánica pesada",
        "bajada": "Motor, caja, embrague y distribución: reparaciones de fondo con diagnóstico previo.",
        "titulo": "Reparaciones mayores con diagnóstico y presupuesto antes de abrir nada",
        "texto": ("Trabajamos en motor, caja de cambios, embrague, distribución y sistema de refrigeración. "
                  "Antes de desarmar hacemos un diagnóstico para saber exactamente qué falla y te explicamos "
                  "las opciones y los costos."),
        "pasos": [
            ("Diagnóstico a fondo", "Pruebas, scanner y revisión para ubicar la falla real."),
            ("Búsqueda de repuestos", "Conseguimos las piezas necesarias y te confirmamos plazos y costos."),
            ("Reparación", "Desarme, reparación y armado con las especificaciones del fabricante."),
            ("Prueba y entrega", "Probamos el vehículo y te entregamos con el detalle del trabajo."),
        ],
        "incluye": ["Motor: juntas, distribución y refrigeración", "Embrague y caja de cambios",
                    "Transmisión y diferencial", "Sistema de escape", "Inyección y encendido"],
        "faqs": [
            ("¿Cuánto tarda una reparación grande?", "Depende de la falla y de la disponibilidad de repuestos. En el diagnóstico te damos una fecha estimada y podés seguir cada fase online."),
            ("¿Cómo sé en qué etapa está mi auto?", "Con el código de seguimiento de tu comprobante entrás a la sección Seguimiento y ves la fase actual, sin necesidad de registrarte."),
            ("¿Qué pasa si no apruebo el presupuesto?", "No se avanza con la reparación. Te devolvemos el vehículo y solo corresponde lo acordado por el diagnóstico."),
        ],
    },
    {
        "slug": "suspension-y-direccion",
        "numero": "03",
        "nombre": "Suspensión y dirección",
        "bajada": "Amortiguadores, rótulas, alineación y balanceo para que el auto responda firme y seguro.",
        "titulo": "Suspensión y dirección en su punto para manejar con seguridad",
        "texto": ("Si el auto rebota, tira hacia un costado, hace ruidos en los baches o el volante vibra, "
                  "probablemente haya piezas desgastadas. Revisamos el tren delantero y trasero, reemplazamos "
                  "lo necesario y dejamos la alineación y el balanceo en orden."),
        "pasos": [
            ("Inspección del tren", "Revisamos amortiguadores, bujes, rótulas, extremos y cubiertas."),
            ("Presupuesto", "Te mostramos qué está gastado y qué conviene cambiar primero."),
            ("Reemplazo de piezas", "Cambiamos los componentes acordados y ajustamos la dirección."),
            ("Alineación y balanceo", "Dejamos el vehículo alineado y probamos en ruta."),
        ],
        "incluye": ["Amortiguadores y espirales", "Rótulas, bujes y extremos", "Caja y bomba de dirección",
                    "Alineación y balanceo", "Revisión de cubiertas"],
        "faqs": [
            ("¿Cómo me doy cuenta de que la suspensión está mal?", "Ruidos en los baches, rebote excesivo, desgaste irregular de cubiertas o que el auto se desvíe son señales típicas."),
            ("¿Alineación y balanceo son lo mismo?", "No. La alineación ajusta los ángulos de las ruedas y el balanceo compensa el peso de cada rueda. Se suelen hacer juntos."),
            ("¿Es peligroso seguir manejando con la dirección dura?", "Puede serlo. Si notás pérdida de asistencia o juego en el volante, pedinos un turno cuanto antes."),
        ],
    },
    {
        "slug": "pedir-diagnostico",
        "numero": "04",
        "nombre": "Pedir diagnóstico (turno)",
        "bajada": "Reservá tu turno y revisamos tu vehículo con scanner para decirte qué le pasa.",
        "titulo": "Reservá un turno de diagnóstico y sabé qué le pasa a tu auto",
        "texto": ("Si no sabés qué falla, empezá por acá. Pedís un turno, traés el vehículo y lo revisamos con "
                  "scanner y pruebas. Después te explicamos el problema y te pasamos un presupuesto sin compromiso."),
        "pasos": [
            ("Pedí tu turno", "Completá el formulario con tus datos y la fecha que te quede cómoda."),
            ("Te confirmamos", "Te contactamos para confirmar día y horario."),
            ("Revisión del vehículo", "Hacemos el diagnóstico en el taller."),
            ("Presupuesto y seguimiento", "Si avanzás con la reparación, recibís un código para seguirla online."),
        ],
        "incluye": ["Lectura de códigos con scanner", "Inspección visual y pruebas", "Informe de lo encontrado",
                    "Presupuesto detallado"],
        "faqs": [
            ("¿Cuánto cuesta el diagnóstico?", "Consultanos al reservar. Te informamos el valor antes de que traigas el auto."),
            ("¿Tengo que dejar el auto?", "Depende de la falla. Lo definimos al confirmar el turno."),
            ("¿Cómo sigo la reparación después?", "Te damos un código en el comprobante de ingreso para consultar cada fase desde el celular."),
        ],
    },
]

SERVICIOS_POR_SLUG = {s["slug"]: s for s in SERVICIOS}
SERVICIOS_CHOICES = [(s["nombre"], s["nombre"]) for s in SERVICIOS]

VENTAJAS = [
    ("Presupuesto antes de trabajar", "Nada se hace sin tu aprobación. Ves el detalle de trabajos y repuestos."),
    ("Seguís tu auto online", "Con tu código de seguimiento ves la fase de la reparación desde el celular."),
    ("Te avisamos por WhatsApp", "Cada cambio de fase y cuando tu vehículo está listo para retirar."),
]

POR_QUE_ELEGIRNOS = [
    ("Diagnóstico primero", "Identificamos la falla real antes de cambiar piezas, para que no pagues de más."),
    ("Comunicación clara", "Te explicamos qué encontramos y qué conviene hacer, en palabras simples."),
    ("Repuestos adecuados", "Trabajamos con repuestos apropiados para cada modelo."),
    ("Todo registrado", "Cada vehículo tiene su historial de reparaciones y kilometraje."),
]
