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

**Comprobante de transferencia**: si el cliente elige transferencia, en la página de su pedido aparece «Subí tu
comprobante» (foto, captura o PDF de hasta 5 MB). Mientras el pedido siga «Pendiente de pago» puede reemplazarlo.
En el panel, el pedido muestra «Ver comprobante» y en la lista aparece «con comprobante». Vos revisás que la plata
haya llegado y tocás «Confirmar pago»; el sistema no valida el comprobante solo. Los comprobantes se guardan en la
carpeta `privado/` (`PRIVATE_MEDIA_ROOT`), **sin URL pública**: solo los ve el personal con sesión iniciada.

**Fotos de ejemplo**: `python manage.py cargar_fotos_tienda` carga seis productos con foto (pastillas Mopar, escobillas
Bosch, filtro Fram, cubierta, aceite Mobil 5W30 y batería EnerBox). Se puede correr varias veces y no pisa los productos
que ya tienen foto. Tus propias fotos las subís desde Panel → Repuestos.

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

## Stock: ingresos e importación

**Registrar un ingreso de mercadería** (Panel → Repuestos → «Registrar ingreso»): elegís fecha, proveedor, n.º de remito
o factura y hasta 6 productos con cantidad y costo. Cada cantidad se suma al stock y, si dejás tildada la opción,
el precio de costo del producto pasa a ser el de ese ingreso. Todo queda en el **historial** («Historial de ingresos»),
donde se busca por proveedor, remito o producto y se ve quién lo cargó.

**Importar desde Excel o CSV** (Panel → Repuestos → «Importar desde Excel»): descargá la plantilla (.xlsx o .csv), completala
y subila. Antes de guardar se muestra una **vista previa** con qué pasa con cada fila (nuevo, actualiza o error) y
las filas con errores se omiten sin frenar el resto.
- Columnas: `codigo` (obligatoria), `nombre`, `proveedor`, `stock`, `stock_minimo`, `precio_costo`, `precio_venta`,
  `categoria`, `en_tienda` (si/no) y `descripcion`. También entiende nombres como «Producto», «Cantidad» o «Precio de venta».
- Si el código ya existe se actualizan solo las columnas con datos: una celda vacía no borra nada.
- Para la columna `stock` elegís: **sumar** al stock actual (queda registrado como un ingreso) o **reemplazar** (para un
  recuento de inventario; en ese caso no se crea ingreso).
- Los precios pueden escribirse como `1.500,50`. Máximo 2000 filas y 2 MB por archivo. Las fotos se cargan después, producto por producto.
- `python manage.py cargar_fotos_tienda` carga productos de ejemplo con foto.

Solo administración y recepción pueden registrar ingresos e importar; los mecánicos ven el stock pero no lo modifican.

## Cuenta del cliente e historial

Los clientes entran en `/cuenta/ingresar/` (hay un enlace «Ingresar» / «Mi cuenta» en el menú del sitio) y ven:
sus **reparaciones en curso**, sus **vehículos** con el **historial completo de mantenimientos y reparaciones** (filtrable,
con fecha, kilometraje, trabajos hechos, importe y saldo), los próximos turnos y sus compras de la tienda.

- **Cómo se crea la cuenta**: el cliente se registra en `/cuenta/registro/` con su email, una contraseña y dos datos que
  solo tiene quien dejó el auto: el **código de una de sus reparaciones** (`TLR-…`) y la **patente** de ese vehículo. Si
  coinciden, queda vinculado a su ficha de cliente. Una ficha solo puede tener una cuenta.
- **Qué ve y qué no**: solo lo suyo. Nunca ve las observaciones internas, ni datos de otros clientes. Una cuenta de cliente
  no puede entrar al panel del taller.
- **Mantenimiento o reparación**: cada servicio tiene un tipo (Panel → Servicios → editar). Una orden cuenta como
  *mantenimiento* si todos sus servicios del catálogo son de mantenimiento; si no, como *reparación*. Los servicios que
  ya tenías se clasificaron solos según su nombre (aceite, filtros, alineación, etc.): revisalos.
- **Contraseña olvidada**: no hay recuperación por email. Desde Administración → Usuarios podés cambiarla (el usuario es el email del cliente).
  Los clientes pueden cambiarla ellos desde «Cambiar contraseña».
- Cuenta de ejemplo (con `cargar_demo`): `lucia@example.com` / `taller1234`.

## Respaldos automáticos

El sistema guarda una copia de seguridad de **todo lo que no se puede volver a generar**: la base de datos (clientes, órdenes, stock, pagos, turnos…), las fotos de productos (`media/`) y los comprobantes de transferencia (`privado/`). Cada respaldo es un `.zip` con fecha (`taller-20261217-020000.zip`) en la carpeta `respaldos/`.

**Cómo funciona**

- **Solo, sin configurar nada:** mientras alguien de recepción use el panel, si pasaron más de 24 horas desde el último respaldo se hace uno en segundo plano (`RESPALDOS_AUTO=1`).
- **Programado (recomendado en producción):** una tarea diaria a la madrugada, así no depende de que alguien entre al panel.
  - Windows: `.\herramientas\programar_respaldo_windows.ps1` (PowerShell, desde la carpeta del proyecto). Crea la tarea «Respaldo Taller»; si la compu estaba apagada, lo hace al prenderse.
  - Linux (cron): `0 2 * * * cd /ruta/al/proyecto && venv/bin/python manage.py respaldar --silencioso`
- **A mano:** `python manage.py respaldar`, o el botón «Hacer un respaldo ahora» en **Respaldos** del panel (solo para superusuarios, que también pueden descargar cada archivo).
- **Se verifica:** apenas se hace, se comprueba que el zip esté entero y que la base pase `integrity_check`. Si algo falla, el panel muestra un aviso en rojo. También avisa si el último respaldo tiene más de 48 horas (`RESPALDOS_AVISO_HORAS`).
- **No se llena el disco:** se conservan los últimos 14, uno por semana (8 semanas) y uno por mes (6 meses). Los «antes de restaurar» nunca se borran solos.

**Segunda copia (importante):** un respaldo en el mismo disco que el sistema no te salva si el disco se rompe, te roban la compu o hay un incendio. Poné en `.env` `RESPALDOS_COPIA_DIR=` apuntando a un disco externo, a una carpeta sincronizada (OneDrive, Google Drive, Dropbox) o a una carpeta de red, y cada respaldo se copia también ahí. Si esa copia falla, el respaldo principal igual se hace y el panel te avisa.

**Restaurar** (vuelve todo al estado de un respaldo; cerrá el sistema primero):

```
python manage.py restaurar                          # lista los respaldos
python manage.py restaurar taller-20261217-020000.zip --si
```

Antes de reemplazar nada, hace un respaldo del estado actual (`antes-de-restaurar-…`), por si te arrepentís.

**Ojo con:**

- El respaldo **no incluye el archivo `.env`** (contraseñas, claves de WhatsApp y Google): guardalo aparte en un lugar seguro.
- Los respaldos tienen **datos personales de tus clientes y sus comprobantes**: guardalos en un lugar con acceso restringido y no los mandes por mail ni por chat.
- Probá restaurar en otra carpeta al menos una vez: un respaldo que nunca se probó no es una garantía.
- Si pasás a PostgreSQL, el respaldo de la base lo tenés que hacer con `pg_dump` (el sistema avisa y no lo intenta).

## Proveedores y órdenes de compra

En **Proveedores** cargás a quién le comprás (contacto, teléfono, email). En **Compras** armás órdenes de compra:

- **Pedido sugerido por stock bajo:** lista los productos que están en su mínimo o por debajo, agrupados por proveedor, con una cantidad sugerida (deja el stock en el doble del mínimo y descuenta lo que ya está pedido y sin recibir). Tildás lo que querés y crea una orden en borrador por proveedor.
- **Orden manual:** elegís proveedor y cargás los productos, cantidades y costos.
- **Enviar:** descargás el PDF, o «Enviar por mail al proveedor» (con el PDF adjunto; necesita el email del proveedor y el correo configurado).
- **Recepción:** cuando llega la mercadería, «Registrar recepción» y poné cuánto llegó de cada producto (puede ser en partes). Suma el stock, deja un ingreso con el remito y, si querés, registra el pago como gasto.

Los nombres de proveedor que ya estaban escritos en los repuestos se convierten en proveedores al actualizar.

## Caja y gastos

- **Gastos:** alquiler, luz, sueldos, mercadería, etc., con categoría y medio de pago.
- **Caja:** por día (con navegación día anterior/siguiente) y por mes. Muestra lo cobrado (pagos de reparaciones + pedidos de la tienda ya pagados, sin los cancelados), los gastos y el resultado, desglosado por medio de pago. El neto en efectivo es lo que tendría que haber en la caja física.
- **Excel del mes** (cobros y gastos en dos hojas) para el contador.
- Solo lo ven administración y recepción; los mecánicos no.

## PDF

- **Presupuesto / detalle de la orden:** botón «PDF del presupuesto» en la orden. El cliente también lo descarga desde su página de seguimiento (esa versión no incluye su teléfono).
- **Orden de compra** para el proveedor.

## Correo

Sin configurar, los mails se muestran en la consola del servidor y no salen. Para enviarlos de verdad completá en `.env` `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER` y `EMAIL_HOST_PASSWORD` (con Gmail: `smtp.gmail.com`, puerto 587 y una **contraseña de aplicación**, no tu clave normal). Probalo con:

```
python manage.py probar_correo tu-mail@ejemplo.com
```

Qué manda el sistema (a clientes que dejaron su email; se apaga con `EMAIL_AVISOS=0`): acuse de recibo del pedido de turno o consulta, aviso cuando el turno se confirma o cancela, cambios de fase de la reparación, el presupuesto con el PDF, y novedades del pedido de la tienda. Además, **recuperar contraseña** (cuenta del cliente y personal) con un enlace que dura 2 horas, y las órdenes de compra a proveedores. Si un mail falla, se registra y el sistema sigue funcionando.

Con muchos mails conviene un servicio de envío (Brevo, Mailjet, SendGrid): es el mismo SMTP, solo cambian los datos. Los enlaces de los mails usan `SITE_URL`: configuralo con tu dirección real.

## Facturación electrónica (ARCA, ex AFIP)

Desde el detalle de una **orden** o de un **pedido de la tienda** el botón **Facturar** emite la factura electrónica, la guarda (menú **Facturas**),
genera el PDF con **CAE y código QR**, se puede **enviar por mail** al cliente y se puede **anular con una nota de crédito**.
Una factura autorizada nunca se edita ni se borra.

> **Leé esto antes de usarlo con facturas reales.** La conexión con los servidores de ARCA se programó siguiendo el manual oficial del
> web service (WSFEv1 + WSAA) y se probó con respuestas simuladas, **no contra los servidores reales** (requieren tu CUIT y tu certificado).
> Por eso el sistema arranca en modo **simulación** y el camino es: simulación → **homologación** (pruebas de ARCA, sin validez fiscal) → **producción**.
> No pases a producción sin haber emitido varias facturas de prueba en homologación, y consultá con tu contador qué tipo de factura y qué IVA corresponden.

### Qué factura emite
- `ARCA_CONDICION=monotributo` → **Factura C** (sin IVA discriminado).
- `ARCA_CONDICION=responsable_inscripto` → **Factura A** (cliente responsable inscripto/monotributista, requiere su CUIT) o **Factura B** (resto).
  Los precios del sistema se consideran **con IVA incluido**: el neto y el IVA (`ARCA_ALICUOTA_IVA`, 21 % por defecto) se separan al facturar.
- Los datos del cliente (tipo y n.º de documento, condición frente al IVA) se cargan en su ficha y se pueden corregir al facturar.
  Desde diciembre de 2026 ARCA exige informar la **condición de IVA del receptor** (RG 5616): el sistema siempre la envía.

### Pasos para conectarlo (una sola vez)
1. Tené a mano tu **CUIT** y la **clave fiscal** (nivel 3 o superior).
2. En ARCA, con clave fiscal, dá de alta el servicio **«Administración de Certificados Digitales»** y el de **«Facturación Electrónica»** (WSFE).
   Creá un **punto de venta** de tipo **«RECE para aplicativo y web services»** (Administración de puntos de venta y domicilios). Anotá el número.
3. Generá tu clave y el pedido de certificado:
   ```
   python manage.py arca_generar_clave --cuit 20XXXXXXXXX --alias taller
   ```
   Crea `certificados/taller.key` (privada: **no la compartas ni la subas a ningún lado**) y `certificados/taller.csr`.
4. **Homologación (pruebas):** en ARCA entrá a **WSASS** (autoservicio de certificados de testing), creá un certificado con el `.csr` y asocialo al servicio
   `wsfe`. Descargá el `.crt` y guardalo en `certificados/`. Los certificados de homologación y de producción son distintos.
5. En el `.env`:
   ```
   ARCA_ENTORNO=homologacion
   ARCA_CUIT=20XXXXXXXXX
   ARCA_PUNTO_VENTA=1
   ARCA_CERT=certificados/taller.crt
   ARCA_CLAVE=certificados/taller.key
   ARCA_CONDICION=monotributo
   ARCA_RAZON_SOCIAL=Nombre o razón social
   ARCA_DOMICILIO=Dirección comercial
   ARCA_INICIO_ACTIVIDADES=01/03/2020
   ```
6. Probá la conexión: `python manage.py arca_probar` (o **Facturas → Estado de ARCA**). Tiene que informar autenticación correcta y el último número emitido.
7. Emití facturas de prueba, mirá el PDF (dice «PRUEBA (HOMOLOGACIÓN)») y el QR.
8. **Producción:** repetí el paso 4 con **«Administración de Certificados Digitales»** (certificado real, usando el mismo `.csr`), delegá el servicio
   `wsfe` al certificado en el **Administrador de Relaciones de Clave Fiscal**, y cambiá `ARCA_ENTORNO=produccion` con el `.crt` de producción.

### Cosas que conviene saber
- **Numeración:** el sistema le pregunta a ARCA el último número autorizado y usa el siguiente. Si se corta la conexión justo al emitir, el comprobante queda
  **«Sin confirmar»** y no se puede emitir otro igual hasta tocar **«Verificar con ARCA»** en su detalle (confirma si ARCA lo autorizó o libera el número).
- **Rechazos:** si ARCA rechaza, se muestra el motivo exacto y se puede corregir y reintentar; el rechazo no consume número.
- **Anular:** botón «Anular con nota de crédito» (por el total, asociada a la factura original). Para correcciones parciales hablá con tu contador.
- **Ticket de acceso:** se guarda en `privado/arca/` y se reutiliza hasta que vence (ARCA no deja pedir uno nuevo mientras hay otro vigente).
- **Seguridad:** `certificados/`, `*.key`, `*.crt` y `.env` están en `.gitignore`. Las facturas solo las ve el personal de gestión (recepción y admin);
  no tienen URL pública. Los **respaldos** incluyen las facturas (base de datos) pero **no** el certificado: guardalo aparte.
- Para pasar de monotributo a responsable inscripto (o al revés) cambiá `ARCA_CONDICION`; las facturas ya emitidas no se modifican.
- `ARCA_TOPE_SIN_IDENTIFICAR`: monto desde el cual el sistema exige DNI/CUIT del cliente antes de enviar (0 = lo valida solo ARCA).

## API e integraciones

Para que otros sistemas (contabilidad, listas de precios de proveedores, una tienda externa, un tablero propio) lean y carguen datos del taller,
y para que el taller les avise cuando pasa algo. Se maneja desde el menú **API** (solo administradores).

**API REST (`/api/v1/`, JSON).** Cada sistema usa su propia **clave** (se crea en el panel y se muestra **una sola vez**; en la base solo queda su huella).
Se envía en la cabecera `Authorization: Bearer tk_...`. Hay claves de *solo lectura* y de *lectura y escritura*, se pueden **revocar** o eliminar en cualquier momento
y tienen un límite de pedidos por minuto (`API_LIMITE_POR_MINUTO`, 120 por defecto).
Recursos: clientes, vehículos, órdenes (incluido cambiar la fase, que avisa al cliente), repuestos (stock, **actualización de precios en lote** e **ingreso de mercadería**),
pedidos de la tienda, facturas de ARCA (con PDF), pedidos de turno/consultas y caja entre fechas. La lista completa con ejemplos está en **API → Documentación**.
Los lotes son «todo o nada»: si una línea falla no se cambia nada y el error dice cuál.

**Avisos automáticos (webhooks).** En **API → Nuevo aviso automático** cargás la dirección `https://…` de otro sistema y los eventos que le interesan
(orden creada / cambió de fase, pedido de la tienda, solicitud de turno, factura autorizada). El taller le hace un `POST` con JSON **firmado** (HMAC-SHA256 con un secreto
propio de cada aviso; la documentación trae el código para verificarlo), reintenta si falla y deja el historial con botón de reenvío.

Seguridad a tener en cuenta:
- Una clave da acceso a **datos personales de clientes**: tratala como una contraseña, una por sistema, y revocala si dudás. Usá siempre **https** (ver «Pasar a producción»).
- Los avisos solo salen a direcciones **https públicas**: se rechazan `localhost`, redes privadas y direcciones internas de la nube. Para pruebas locales o un sistema en tu red interna existen
  `WEBHOOKS_PERMITIR_HTTP=1` y `WEBHOOKS_PERMITIR_REDES_PRIVADAS=1` en el `.env`.
- Los avisos pueden llegar repetidos: el receptor debe usar el campo `id` para no procesar dos veces el mismo y rechazar los que tengan más de 5 minutos.
- Los avisos se envían desde el propio servidor; si está apagado en ese momento no se envían (la lista de entregas muestra los que fallaron para reenviarlos).

## Roles

| Rol | Cómo se asigna | Qué puede hacer |
|---|---|---|
| Administrador | superusuario | Todo, incluido el panel `/admin/` |
| Recepción | grupo `Recepcion` | Clientes, vehículos, órdenes, turnos, pagos, catálogos, pedidos de la tienda |
| Cliente | cuenta propia (`/cuenta/`) | Solo su historial, sus vehículos y sus compras; no entra al panel |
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
taller/views_stock.py     ingresos de mercadería e importación de productos
taller/importador.py      lectura y validación de archivos Excel/CSV
taller/views_cuenta.py    cuenta del cliente: registro, ingreso e historial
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
- Los **comprobantes de transferencia** se guardan en `privado/` (`PRIVATE_MEDIA_ROOT`). No la sirvas con el servidor web:
  tiene datos bancarios de tus clientes. Incluila en las copias de seguridad.
- Para los turnos en Google Calendar, cargá las variables `GOOGLE_*` en el servidor (mejor `GOOGLE_CREDENCIALES_JSON`
  si no podés subir archivos).
- Cambiá las contraseñas de la demo o no cargues la demo.
- Configurá los **respaldos** (sección «Respaldos automáticos»): tarea diaria y `RESPALDOS_COPIA_DIR` en otro disco o
  carpeta sincronizada. No sirvas la carpeta `respaldos/` desde el servidor web.
