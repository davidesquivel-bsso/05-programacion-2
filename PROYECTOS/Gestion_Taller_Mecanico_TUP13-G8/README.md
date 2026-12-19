# Sistema de gestión de taller mecánico (Django)

Sitio público del taller (inicio, nosotros, servicios, contacto, pedido de turno) más un panel interno con clientes,
vehículos, repuestos, órdenes de reparación con 4 fases, presupuestos, turnos, pagos, seguimiento público por código
y bot de WhatsApp. Diseño oscuro con acento amarillo, basado en las capturas del template elegido.

## Puesta en marcha

```bash
python -m venv venv && source venv/bin/activate      # en Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # editá los datos del taller
python manage.py migrate
python manage.py cargar_demo                          # roles, usuarios y datos de ejemplo (opcional)
python manage.py runserver
```

Rutas principales:

| Dirección | Qué es |
|---|---|
| `/` | Sitio público: inicio, `/nosotros/`, `/servicios/`, `/contacto/`, `/turno/` |
| `/seguimiento/` | Consulta pública del estado con el código de la reparación |
| `/login/` | Ingreso del personal |
| `/panel/` | Panel interno (clientes, órdenes, turnos, solicitudes, repuestos, etc.) |
| `/admin/` | Administración de Django |

Abrí http://localhost:8000. Usuarios de la demo (contraseña `taller1234`, cambiala fuera de desarrollo):
`admin`, `recepcion`, `mecanico`. Para crear tu propio administrador: `python manage.py createsuperuser`.

Pruebas automáticas: `python manage.py test` (41 pruebas).

## Personalizar el sitio público

- **Datos del taller** (nombre, dirección, teléfono, correo, WhatsApp, horarios y mapa): variables `TALLER_*` en `.env`.
  El mapa usa la URL de «Insertar un mapa» de Google Maps (`TALLER_MAPA_URL`).
- **Textos de los 4 servicios** (mantenimiento y mecánica ligera, mecánica pesada, suspensión y dirección, pedir
  diagnóstico): `taller/sitio.py`. Revisá que lo que dicen coincida con lo que realmente ofrece tu taller.
- **Fotos**: el diseño original usa fotografías; no se incluyen. Si copiás tus fotos en `taller/static/taller/img/`
  con los nombres de `LEEME.txt` (`hero.jpg`, `banner.jpg`, `mecanica-ligera.jpg`, etc.) se usan solas.
  Sin fotos se ve un fondo de fibra de carbono. Usá imágenes propias o con licencia que permita usarlas en tu sitio.
- **Colores y tipografías**: variables al comienzo de `taller/static/taller/estilos.css`.

### Pedidos que llegan desde el sitio

`/turno/` y `/contacto/` guardan una **solicitud**. Recepción las ve en el panel (Solicitudes del sitio, con
contador de nuevas). «Cargar turno» busca o crea el cliente y el vehículo y abre el formulario de turno ya
completado; al guardarlo, la solicitud queda atendida. Los formularios tienen un campo trampa contra robots y un
límite de pedidos por IP.

## Google Calendar (turnos)

Cada turno se guarda solo en el Google Calendar del taller: al crearlo aparece el evento, si se cambia el día,
la hora o el estado se actualiza, y si se cancela o se borra desaparece. Los pedidos de turno que llegan por el
sitio web (todavía sin horario) quedan como evento de **día completo «A confirmar»** en la fecha que pidió el
cliente; cuando recepción los convierte en turno, ese aviso se reemplaza por el turno con su hora. Los turnos
pendientes se ven en amarillo y los confirmados en verde.

Funciona con una **cuenta de servicio** de Google (un «usuario robot» que solo maneja ese calendario). Se configura una vez:

1. Entrá a <https://console.cloud.google.com/>, creá un proyecto y habilitá la **Google Calendar API**
   (Menú → APIs y servicios → Biblioteca).
2. En *IAM y administración → Cuentas de servicio* creá una cuenta de servicio. Dentro de ella, en *Claves*,
   creá una clave de tipo **JSON** y descargala. Copiala a la carpeta del proyecto como `credenciales-google.json`
   (ya está ignorada por git: **no la subas a ningún lado ni la compartas**).
3. En Google Calendar creá un calendario nuevo para el taller (o usá uno existente). En *Configuración y uso
   compartido → Compartir con determinadas personas* agregá el **email de la cuenta de servicio** (figura en el
   JSON, campo `client_email`) con el permiso **«Hacer cambios en eventos»**.
4. En el mismo calendario, *Integrar el calendario → ID del calendario*: copiá ese valor.
5. En `.env`:
   ```
   GOOGLE_CALENDAR_ID=el-id-que-copiaste@group.calendar.google.com
   GOOGLE_CREDENCIALES_ARCHIVO=credenciales-google.json
   ```
   Si tu hosting no permite subir archivos, pegá el contenido del JSON en una sola línea en `GOOGLE_CREDENCIALES_JSON`.
6. Comprobá la conexión: `python manage.py probar_calendario`. Crea un evento de prueba y lo borra; si algo falla,
   explica qué revisar.
7. Para cargar los turnos que ya existían: `python manage.py sincronizar_calendario`.

Cosas a saber:

- Si Google no responde o las credenciales fallan, **el turno se guarda igual** y el error queda en el log
  (nunca se pierde un turno por esto). Corré `sincronizar_calendario` para reenviar lo que haya quedado pendiente.
- Con una cuenta de servicio no se puede invitar por email al cliente al evento (Google no lo permite sin
  Google Workspace); al cliente se lo sigue avisando por WhatsApp.
- El evento incluye el nombre y el teléfono del cliente. Compartí el calendario solo con quienes trabajan en el taller.
- La sincronización se hace al guardar, con un tiempo máximo de espera de 8 segundos.
- La duración de cada turno en el calendario es `DURACION_TURNO_MIN` (60 por defecto).
- Los cambios hechos **directamente en Google Calendar** (mover un evento) no vuelven al sistema: la fuente de
  verdad es el panel del taller.

## Tienda online

Los clientes compran desde `/tienda/` (sin crear cuenta): repuestos, cubiertas, aceites, filtros, baterías,
accesorios y herramientas. La tienda usa **el mismo stock** que las reparaciones, así que nunca se vende algo que
ya se usó en un trabajo y viceversa.

**Publicar un producto**: Panel → Repuestos → editar (o crear) → tildar «Publicar en la tienda», elegir categoría,
descripción y foto (JPG, PNG o WebP de hasta 3 MB). Tiene que tener precio de venta. Los productos sin stock se
ven como «Sin stock» y no se pueden comprar.

**Cómo compra el cliente**: agrega al carrito → «Finalizar compra» → elige retiro en el taller o envío a domicilio y
cómo paga → recibe un **código de pedido** (`PED-XXXXXXXX`) con el que sigue su compra en `/seguimiento/` o en
`/tienda/pedido/<código>/`, sin cuenta. Si dejó marcada la opción, se le avisa por WhatsApp.

| Entrega | Pago posible |
|---|---|
| Retiro en el taller | Pagar en el taller al retirar, o transferencia |
| Envío a domicilio (con costo fijo `TIENDA_COSTO_ENVIO`) | Solo transferencia |

**Estados del pedido** (Panel → Pedidos de la tienda; solo recepción y administración):
Pendiente de pago → Pagado → Listo (para retirar / enviado) → Entregado. También se puede cancelar.
Con pago en el taller se puede pasar de «Pendiente» a «Listo» y se registra el cobro al entregar. Con transferencia
hay que «Confirmar pago» cuando veas la plata en tu cuenta.

**Stock**: se **reserva al confirmar el pedido** y se devuelve si se cancela. Los precios se leen siempre de la base
(el cliente no puede alterarlos) y quedan guardados en cada pedido, aunque después cambies el precio.
Los pedidos sin pagar se pueden vencer solos: `python manage.py vencer_pedidos` cancela los de más de
`TIENDA_DIAS_RESERVA` días (3 por defecto) y devuelve el stock. Conviene programarlo una vez por día.

**Configuración** (en `.env`): `TIENDA_ACTIVA` (0 oculta la tienda), `TIENDA_COSTO_ENVIO`,
`TIENDA_DATOS_TRANSFERENCIA` (titular, CBU y alias; separá las líneas con ` | `) y `TIENDA_DIAS_RESERVA`.

**Lo que esta versión no hace** (para que lo tengas presente): no cobra online con tarjeta o Mercado Pago (el pago
se confirma a mano), no emite facturas, no calcula el envío según la zona y no maneja variantes (talle, color) ni
descuentos. Si cancelás un pedido que ya estaba pagado, el sistema te recuerda devolver el dinero, pero la
devolución es manual.

## Roles

| Rol | Cómo se asigna | Qué puede hacer |
|---|---|---|
| Administrador | superusuario | Todo, incluido el panel `/admin/` |
| Recepción | grupo `Recepcion` | Clientes, vehículos, órdenes, turnos, pagos, catálogos, pedidos de la tienda |
| Mecánico | grupo `Mecanico` | Ver sus órdenes (y las sin asignar), cargar ítems, cambiar de fase, enviar presupuestos |

Los grupos se crean con `cargar_demo` o a mano desde `/admin/`.

## Flujo de una reparación

1. **Turno** (opcional): se pide por el sitio, por WhatsApp o en el taller. Máximo por día y horario configurables.
   «Recibir vehículo» crea la orden desde el turno.
2. **Orden**: al crearla se genera un código no secuencial (`TLR-XXXXXXXX`). «Imprimir comprobante» incluye el QR.
3. **Diagnóstico → Búsqueda de repuestos → En reparación → Finalizado**. Cada cambio queda registrado con fecha,
   usuario y un mensaje opcional para el cliente, que se ve en el seguimiento y se envía por WhatsApp.
4. **Presupuesto**: se arma con los ítems de la orden y se envía. El cliente lo aprueba o rechaza desde su link
   (o lo registra recepción). Mientras esté pendiente o rechazado, la orden no puede pasar a «En reparación».
   Si cambian los ítems, el presupuesto vuelve a «sin presupuesto» y hay que reenviarlo.
5. **Stock**: los repuestos se descuentan al pasar a «En reparación». Si falta stock, el cambio se bloquea
   hasta que se cargue el ingreso en Repuestos.
6. **Pagos**: señas, parciales y saldo; no se puede cobrar más que el saldo pendiente.

## Seguimiento público (sin login)

- `/seguimiento/` pide el código; `/seguimiento/TLR-XXXXXXXX/` muestra las 4 fases, fecha estimada, mensajes
  del taller y el presupuesto con botones para aprobar.
- No muestra datos personales del cliente, la patente va parcialmente oculta y no muestra pagos ni notas internas.
- Hay límite de intentos por IP. Detrás de un proxy (nginx, etc.) configurá el proxy para que `REMOTE_ADDR`
  sea la IP real del visitante.

## Bot de WhatsApp

Usa la **WhatsApp Cloud API de Meta**. Sin credenciales funciona en modo simulado (los envíos se registran
en consola), así que podés probarlo antes de configurar nada:

```bash
python manage.py probar_bot "hola"
python manage.py probar_bot "1" --telefono 5491122334455
python manage.py probar_bot "TURNO 15/03 09:30 cambio de aceite" --telefono 5491122334455
```

Qué entiende: menú (`1` estado, `2` horarios y ubicación, `3` turno, `4` hablar con una persona), el código de
seguimiento en cualquier mensaje, y `TURNO día/mes hora:minutos motivo` para pedir turno (queda pendiente hasta
que recepción lo confirme). Reconoce al cliente por su teléfono.

### Conectarlo a WhatsApp real

1. En https://developers.facebook.com creá una app tipo **Business** y agregá el producto **WhatsApp**.
2. Copiá el **Phone number ID** y un **token de acceso permanente** (usuario del sistema) a `.env`
   (`WHATSAPP_PHONE_ID`, `WHATSAPP_TOKEN`). El **App Secret** va en `WHATSAPP_APP_SECRET`: se usa para
   validar la firma de cada webhook.
3. Elegí un texto cualquiera como `WHATSAPP_VERIFY_TOKEN`.
4. En WhatsApp > Configuración > Webhook cargá `https://TU-DOMINIO/whatsapp/webhook/` con ese token de
   verificación y suscribite al campo `messages`. En desarrollo podés exponer tu máquina con ngrok o similar.
5. Poné `SITE_URL` con tu dominio público: se usa en los links que manda el bot y en el QR.

Límites a tener en cuenta:
- Meta solo permite texto libre dentro de las 24 h posteriores al último mensaje del cliente. Para avisos
  proactivos fuera de esa ventana (por ejemplo «tu auto está listo») hay que usar **plantillas aprobadas**.
  Se puede ampliar en `taller/whatsapp.py`.
- El número del cliente se guarda con código de país, sin `+` ni espacios. Si WhatsApp lo envía con un
  prefijo distinto, el bot compara los últimos 8 dígitos.
- El webhook responde en el mismo pedido. Con mucho volumen conviene mover los envíos a Celery + Redis.

## Estructura

```
config/                   configuración del proyecto
taller/models.py          clientes, vehículos, servicios, repuestos, órdenes, ítems, cambios de estado, pagos, turnos
taller/views.py           panel, altas y ediciones, seguimiento público y webhook
taller/views_sitio.py     páginas públicas (inicio, servicios, contacto, turno)
taller/views_tienda.py    tienda pública (catálogo, carrito, pedido) y pedidos en el panel
taller/tienda.py          carrito y creación de pedidos con descuento de stock
taller/calendario.py      sincronización de turnos con Google Calendar
taller/sitio.py           textos de los servicios y del sitio
taller/bot.py             lógica del bot (independiente de Meta)
taller/whatsapp.py        envío y validación de firma
taller/notificaciones.py  avisos automáticos de fase, presupuesto y turno
taller/tests.py           pruebas
```

## Pasar a producción

- `DJANGO_DEBUG=0`, una `DJANGO_SECRET_KEY` larga y aleatoria, `DJANGO_ALLOWED_HOSTS` con tu dominio y HTTPS.
- `python manage.py collectstatic` y servir `staticfiles/` (por ejemplo con WhiteNoise o nginx).
- `gunicorn config.wsgi` detrás de un proxy. Para varios usuarios simultáneos, cambiá SQLite por PostgreSQL
  en `DATABASES` y hacé copias de seguridad.
- Las **fotos de los productos** se guardan en `media/` (`MEDIA_ROOT`). En producción Django no las sirve: configurá tu
  servidor web (nginx, o el mapeo de archivos de PythonAnywhere) para servir `/media/` desde esa carpeta, y hacé copia de
  seguridad de ella junto con la base de datos.
- Para los turnos en Google Calendar, cargá las variables `GOOGLE_*` en el servidor (mejor `GOOGLE_CREDENCIALES_JSON`
  si no podés subir archivos).
- Cambiá las contraseñas de la demo o no cargues la demo.
