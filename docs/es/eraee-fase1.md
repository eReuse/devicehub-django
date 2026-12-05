# Integración con e-RAEE — Fase 1: datos y exportación por lote

Estado (2026-12-05): pasos 1 a 5 de la fase 1 implementados en la rama
`feature/eraee-fase1` (catálogos, registro de la organización, códigos de los
tipos de producto, preguntas al donante, movimiento del lote, `report.py` y
pestaña e-RAEE del lote con su hoja descargable), más las ofertas de donación
por invitación, la respuesta del donante a lo recibido (aceptar o indicar
diferencias) y los datos de demo. La página de ayuda (paso 7) está publicada
pero oculta; falta enlazarla desde las pantallas. El resumen anual (paso 6)
está pendiente. El documento describe también cómo encaja en el flujo B2B de
lotes de entrada y salida y el plan de la fase 2 (envío por servicio web).

## Objetivo

Que una entidad de preparación para la reutilización (PxR) pueda, desde
DeviceHub, obtener **todo lo que tiene que declarar en la plataforma e-RAEE
del MITECO** para cada lote de entrada y de salida, sin volver a teclear lo que
DeviceHub ya sabe (número de serie, marca, modelo, tipo, destino).

La fase 1 **no envía nada al Ministerio**: prepara los datos, los valida con las
mismas reglas que e-RAEE y los exporta. El envío por servicio web es la fase 2,
y reutilizará todo lo que se construye aquí.

Referencias:

- Orden TED/1032/2024 (plataforma electrónica de gestión de RAEE), anexo I.2:
  datos de entradas y salidas de gestores, incluidos los centros PxR.
- *E-RAEE. Servicios web. Manual de integración*, rev. 64 (15/04/2026):
  operaciones `sendWasteEntries`, `sendWasteOutputs`, `sendWasteOutputsByReference`
  y los catálogos de sus anexos 1–20.
- Los XSD que publica el servicio junto al WSDL
  (`https://servicio.mapa.gob.es/raee-service/soap-raee/common.xsd` y
  `wasteSupport.xsd`): contienen todos los catálogos como enumeraciones,
  incluidos los ~8.000 municipios que el manual no lista.

## Fuera de alcance de la fase 1

- Cliente SOAP, credenciales de servicio web, cola de envíos (fase 2).
- Documentos de identificación en e-SIR o en el SDR de la ARC (fase 3).
- Enviar nada a e-RAEE (fase 2). Cuando exista, **el envío será siempre una
  acción deliberada del operador, nunca un efecto secundario de un cambio de
  estado**: una declaración ante la Administración no debe salir sin que
  alguien la mire. La configuración de estados solo decidirá en qué estados
  aparece el botón «Declarar en e-RAEE»; al pulsarlo se muestra lo que se va a
  enviar, con la validación, y se pide confirmación. Después, el operador
  puede enviar en el momento o aprobar para un envío programado. Es distinto
  del mecanismo `StateDefinition.auto_issue_dte`, que sí emite al cambiar de
  estado.
- Números de etiqueta RAEE devueltos por e-RAEE: en la fase 1 solo se guardan
  si el usuario los anota a mano. Desde la fase 2 se guardan por dispositivo
  al declarar la entrada (véase «Flujo B2B»).

## Decisiones principales

1. **Una app nueva, `eraee`**, en vez de añadir campos a `Institution`, `Lot` y
   `DeviceType`. Estos modelos son internacionales (código de país ISO, ISIC
   de Naciones Unidas); los datos de e-RAEE son específicos de España. Sigue el
   patrón de `InstitutionLabelSettings` y `InstitutionDPPSettings`: tablas 1 a 1
   que solo existen si la organización las usa.
2. **Activación por organización**, no global. Solo se muestra si la
   organización ha rellenado y activado su registro de residuos. Un ajuste
   `ERAEE_ENABLED` (por defecto `False`) permite apagarlo en toda la instancia.
3. **Los catálogos del Ministerio son datos, no código.** Se cargan desde CSV
   con un comando de gestión y guardan de dónde salen. Los CSV se generan a
   partir de los XSD del servicio (`script-utils/eraee_catalogs_from_xsd.py`),
   no del PDF: son la referencia exacta de lo que el servicio acepta. Los
   catálogos cambian (LER-RAEE, productos reutilizados).
4. **Un lote puede entrar como residuo o como producto.** Un equipo donado
   para reutilizar que nunca ha sido residuo no se declara en e-RAEE. La
   marca está en el lote y, si no es residuo, la exportación no se ofrece.
   Como la mayor parte entra como residuo aunque sea reutilizable, el valor
   por defecto será «residuo».
5. **El peso se estima por tipo y se puede corregir por lote.** DeviceHub no
   pesa dispositivos y las entidades no suelen pesar: estiman. El peso
   unitario por defecto de cada tipo es, por tanto, el caso normal y no un
   aviso. Si un lote tiene un peso real medido (ticket de báscula), los pesos
   se reescalan para que la suma coincida y se avisa de ello.

## Modelo de datos

### `WasteCatalogEntry` — catálogos de e-RAEE

Una sola tabla para todos los catálogos que necesitamos.

| Campo | Tipo | Notas |
|---|---|---|
| `catalog` | char, choices | `ccaa` (anexo 2), `operation` (3), `registration_type` (4), `depositor_type` (5), `device_type` (6), `brand` (7), `province` (10), `municipality` (11), `collector_type` (13), `treatment_group` (15), `ler_raee` (16), `reuse_product` (17) |
| `code` | char | Código tal como lo espera el servicio web |
| `label` | char | Descripción oficial |
| `parent_code` | char, opcional | Provincia de un municipio, CCAA de una provincia |
| `use` | char(1), opcional | `D`/`P` cuando el catálogo lo distingue (LER-RAEE, productos) |
| `source_revision` | char | p. ej. `MANUAL_INTEGRACION_RAEE_SERVICIOS_WEB_Rev64` |
| `active` | bool | Los códigos que desaparecen se desactivan, no se borran |

Restricción única `(catalog, code)`. Carga con
`manage.py load_eraee_catalogs <carpeta>`, que lee un CSV por catálogo
(`eraee/catalogs/*.csv`) generado una vez a partir de los anexos del manual.

### `InstitutionWasteRegistration` — el perfil de residuos de la organización

1 a 1 con `Institution`. Es lo que la organización «registra en su perfil».

| Campo | Ejemplo | Para qué |
|---|---|---|
| `enabled` | `True` | Activa las pantallas de e-RAEE para la organización |
| `nima` | `0812345678` | Identifica la instalación en todos los envíos |
| `registration_number` | `08G04...` | Nº de inscripción en el RPGR |
| `registration_type` | `G04` | Tipo de inscripción (anexo 4) |
| `center_type` | `04` | Tipo de centro (anexo 1): `04` gestor de tratamiento |
| `ccaa_code`, `province_code`, `municipality_code` | `09`, `08`, `08019` | Códigos de catálogo; la dirección de texto sigue en `Institution` |
| `default_entry_operation` | `R1401` | Operación en el centro para entradas (PxR) |
| `declarants` | | Usuarios autorizados a declarar, además de los administradores (véase «Quién puede declarar») |

El NIF ya está en `Institution.registered_id` y no se duplica. La validación
exige que `Institution.registered_id` exista y que `country == "ES"`.

### Quién puede declarar

Las declaraciones a e-RAEE se hacen en nombre de la organización, así que
solo las preparan, corrigen, aprueban, envían y anulan **los administradores
y los usuarios que estos autoricen**. La lista de autorizados está en la
pantalla «Inscripción e-RAEE» (`InstitutionWasteRegistration.declarants`) y
la comprobación es `InstitutionWasteRegistration.can_declare(user)`.

Los roles de DeviceHub son flags en `User` (`is_admin`,
`is_circuit_manager`, `is_shop`). Este permiso no se añade ahí porque solo
tiene sentido con e-RAEE: así queda en la app `eraee`, como el resto de
datos españoles, y no hace falta tocar `User`.

| Acción | Quién |
|---|---|
| Inscripción, códigos de los tipos, usuarios autorizados, credenciales del servicio web | Administradores |
| Corregir o rellenar las respuestas del donante | Administradores y autorizados |
| Preparar, aprobar, enviar y anular declaraciones (fase 2) | Administradores y autorizados |
| Ver las respuestas del donante | Quien ya ve la pestaña Donante del lote |
| Ver las declaraciones de un lote (fase 2) | Usuarios de la organización |

### `DeviceTypeWasteMapping` — correspondencia de tipos

1 a 1 con `DeviceType`. Cada organización traduce sus propios tipos.

| Campo | Ejemplo para «Laptop» | Para qué |
|---|---|---|
| `ler_raee` | `20013662` | Código LER-RAEE de la entrada (anexo 16) |
| `eraee_device_type` | (anexo 6) | Tipo de aparato de e-RAEE |
| `use` | `D` | Doméstico o profesional; debe ser coherente con el LER-RAEE |
| `treatment_group` | `16` | Grupo de tratamiento para salidas a reciclaje (anexo 15) |
| `reuse_product` | `02106` | Producto reutilizado para salidas PxR (anexo 17) |
| `default_unit_weight_kg` | `2.2` | Peso por unidad si no hay otro |

La relación entre dispositivo y tipo ya existe: `ProductCache.type` contra
`DeviceType.name`, sin distinguir mayúsculas (`DeviceType.display_map`).

### `LotWasteMovement` — datos del movimiento de un lote

El modelo se implementa con el paso 4, porque `validate` necesita sus datos;
su pantalla, con el paso 5 (pestaña del lote). Si el donante ya respondió a
las preguntas del paso 3, el movimiento de entrada se precarga con sus
respuestas: residuo o producto, NIF, razón social, tipo de depositario y
provincia.

1 a 1 con `Lot`, opcional. Se crea desde la pestaña e-RAEE del lote.

| Campo | Entrada | Salida |
|---|---|---|
| `direction` | `in` | `out` |
| `is_waste` | Entra como RAEE (sí) o como donación de producto (no) | — |
| `date` | Fecha de entrega | Fecha de salida |
| `depositor_type` | Tipo de depositario (anexo 5): `01` particular, `05` productor de RAEE profesional, `06` otro gestor, `09` poseedor... | — |
| `destination_type` | — | `manager` (otro gestor), `shop` (comercio o usuario final, producto reutilizado), `foreign` (extranjero) |
| `counterparty_nif`, `counterparty_name` | Quién entrega | Comercio o gestor de destino |
| `counterparty_nima`, `counterparty_registration_number`, `counterparty_registration_type` | Si está en el RPGR | Si el destino es un gestor |
| `counterparty_province_code`, `counterparty_municipality_code`, `counterparty_address` | Obligatoria la provincia para tipos `02`, `03`, `09` | Obligatoria la dirección si el destino es un comercio |
| `operation` | Operación en el centro (`R1401` por defecto) | Operación en el centro de la que sale |
| `destination_operation` | — | Operación en destino (salidas a gestor) |
| `transporter_nif`, `transporter_name`, `transporter_nima`, `transporter_registration_number`, `transporter_registration_type` | | |
| `di_identifier` / `delivery_notes` | DI de e-SIR o albaranes (uno de los dos) | igual |
| `measured_weight_kg` | Opcional (báscula) | Opcional |
| `eraee_reference` | Opcional: código de lote o contenedor de e-RAEE que acompaña al material | Opcional |
| `observations` | | |

El tipo de recogida del anexo 13 (SRAP, el propio gestor, negociante) no se
guarda todavía: los XSD del servicio no lo publican como catálogo. Se
añadirá con la fase 2 si el envío lo necesita.

`LotWasteMovement.from_donor(lot)` crea un movimiento de entrada sin guardar
con las respuestas del donante, para que la pestaña del lote lo proponga.
No se reutiliza `Donor` (solo guarda un email para el flujo web de
donaciones) ni `LotProperty` (clave/valor sin tipos ni validación). En la
pestaña del lote se puede precargar el nombre del donante si existe.

### `DonorWasteDeclaration` — lo que responde el donante

Se implementa con el paso 3. 1 a 1 con `Donor` (el donante de un lote de
entrada) o con `DonationOffer` (la oferta, antes de que exista el lote). Al
aceptar la oferta, una señal `post_save` de `Donor` pasa las respuestas al
donante del lote nuevo; si luego se borra la oferta, las respuestas se quedan
con el donante.

| Campo | Notas |
|---|---|
| `handover` | `product` (donación o transferencia para reutilizar) o `waste` (RAEE) |
| `data_erasure` | `certified` (borrados, con certificado), `erased` (borrados, sin certificado) o `receiver` (que los borre el receptor) |
| `nif`, `name` | Quién entrega; obligatorios si es residuo |
| `depositor_type` | Catálogo de tipos de entregador; obligatorio si es residuo |
| `province_code` | Obligatorio si es residuo |
| `estimated_units`, `estimated_weight_kg` | Opcionales |
| `answered_at` | Cuándo respondió |

`handover` y `data_erasure` no son específicos de España: si entidades de
otros países los quieren, se pueden pasar más adelante a la app `lot`. En la
fase 1 viven en `eraee` para no tocar los modelos compartidos.

### Peso por dispositivo

Opcional y sin modelo nuevo: una propiedad de usuario `eraee:weight_kg` en el
dispositivo (`UserProperty`) tiene prioridad sobre el peso por defecto del tipo.

## Lógica: `eraee/report.py`

Funciones puras, sin vistas, que la fase 2 reutilizará para construir los
mensajes SOAP.

- `device_lines(lot, movement)`: una línea por dispositivo del lote, leída de
  `ProductCache` por raíz canónica como hace la exportación de dispositivos
  (`DeviceExportService`, en `device/services/exporter.py`), con ID corto,
  tipo, marca, modelo, número de serie, códigos e-RAEE de su tipo, peso y de
  dónde sale el peso (`device`, `type_default`, `scaled`). Un dispositivo del
  lote sin fila en `ProductCache` sale igualmente, sin tipo, para que la
  validación lo señale.
- `grouped_lines(lot, movement)`: agrupa como lo pide e-RAEE (`deviceData`
  del servicio). Entradas: por `(LER-RAEE, tipo de aparato, uso)`, y dentro,
  unidades por marca (`brand` o, si no está en el catálogo, `otherBrand`),
  unidades por peso unitario (`quantity`) y números de serie. Salidas a un
  comercio o usuario final: por producto reutilizado. Otras salidas: por
  LER-RAEE y grupo de tratamiento. Bloques de como máximo 1000 unidades
  (límite del servicio).
- `resolve_brand(manufacturer)`: normaliza el fabricante («Hewlett-Packard
  Co.» → «HP») y lo busca en el catálogo de marcas. Si no está, se declara
  con el nombre normalizado, para que «Dell» y «Dell Inc.» cuenten como una
  sola marca. El catálogo de e-RAEE es
  sobre todo de electrodomésticos: HP, Lenovo, Dell o Apple no están, así que
  la mayoría de equipos informáticos irán como texto libre.
- `validate(lot, movement)`: devuelve una lista de problemas con nivel
  `error` o `warning` y, cuando existe, el código de error equivalente de
  e-RAEE.

### Reglas de validación

Errores (impiden exportar):

- La organización no tiene registro de residuos activo, o le falta NIF, NIMA,
  inscripción o códigos de CCAA, provincia o municipio.
- El lote no tiene movimiento (los datos e-RAEE de la pestaña del lote).
- Entrada: falta el tipo de depositario, su NIF o su razón social, o la
  provincia para los tipos `02`, `03` y `09`.
- Salida: falta el destino, su NIF o su razón social; si es otro gestor, su
  NIMA, su inscripción y la operación en destino.
- El lote no es residuo (`is_waste = False`) en una entrada.
- Lote sin dispositivos; dispositivos sin tipo, con un tipo que la
  organización no tiene, o cuyo tipo no tiene los códigos que pide el
  movimiento.
- Dispositivos sin peso: ni propio ni por defecto en su tipo. e-RAEE exige
  al menos un peso aproximado.
- Tipo de aparato y uso: se informan los dos o ninguno, y deben ser coherentes
  con el LER-RAEE (e-RAEE 1000000041/42).
- Entrada de un particular en un gestor de tratamiento con una operación que
  no es de preparación para la reutilización (e-RAEE 1000000043).
- Salida de producto reutilizado: la operación de origen tiene que ser de
  preparación para la reutilización y, si el destino es un comercio, hacen
  falta NIF, razón social, CCAA y dirección (e-RAEE 2000000016/17).
- Transportista nacional sin NIF, NIMA o inscripción cuando la instalación es
  un gestor de tratamiento (e-RAEE 4000000004).
- Ni DI ni albarán.

Avisos (permiten exportar):

- Diferencia de más del 10 % entre el peso medido y el estimado (e-RAEE la
  marca como alarma en el cuadre de entradas y salidas).
- Marcas que no están en el catálogo y se enviarán como texto libre (un solo
  aviso por lote, con la lista).
- Dispositivos sin número de serie.
- Números de serie repetidos en el lote (puede ser el mismo equipo
  registrado dos veces).
- El número de dispositivos no coincide con el que estimó el donante.
- El donante indicó diferencias con lo ofrecido y aún no ha aceptado.

## Exportaciones

En la pestaña e-RAEE del lote (`eraee/exporter.py`), solo para quien puede
declarar y solo si la validación no tiene errores:

1. **Hoja del lote (xlsx, y csv de las líneas)**, con `openpyxl` y `csv`
   como la exportación de dispositivos (`DeviceExportService`), y el mismo
   parámetro (`?_export=xlsx` o `?_export=csv`):
   - Hoja «Movimiento»: datos de la organización y del movimiento, en el orden
     de los formularios de la web de e-RAEE.
   - Hoja «Líneas e-RAEE»: `grouped_lines`, una fila por línea a dar de alta.
   - Hoja «Dispositivos»: `device_lines`, para auditoría y para el número de
     serie.
   - Hoja «Validación»: la salida de `validate`.
2. **Resumen anual de la organización** (en el panel de administración,
   eligiendo el año): unidades y toneladas por LER-RAEE en entradas, por
   producto reutilizado en salidas PxR y por grupo de tratamiento en salidas a
   reciclaje. Sirve para cuadrar con el informe de memoria que genera e-RAEE
   (`generateMemory`), que está en toneladas.

Opcional dentro de la fase 1, si sobra tiempo: exportar las líneas como el XML
de `sendWasteEntries` / `sendWasteOutputs` y validarlo contra el XSD del manual.
Adelanta la mitad de la fase 2 sin conectar con el Ministerio.

## Pantallas

| Dónde | Qué | Quién |
|---|---|---|
| Administración → tarjeta «e-RAEE» → «Inscripción e-RAEE» ✅ | `InstitutionWasteRegistration` | Administradores |
| Administración → Tipos de producto → botón «Códigos e-RAEE» ✅ | Tabla con los códigos de todos los tipos, con selectores filtrados por uso | Administradores |
| Lotes → «Ofertas de donación» ✅ | Invitar a un donante por email, lista de ofertas, y en cada una el enlace para copiar, sus respuestas y aceptar (crea el lote), rechazar o borrar | Administradores |
| Página de la oferta (`/lot/offer/<uuid>/`) ✅ | El donante describe los equipos, la recogida y, si la organización usa e-RAEE, contesta las preguntas en un segundo paso | El donante, sin cuenta |
| Página web del donante → «Aceptar» o «Indicar diferencias» ✅ | Comentario opcional; diferencias con lo ofrecido, a aclarar por correo; preguntas al donante (`DonorWasteDeclaration`) antes de aceptar | El donante, sin cuenta |
| Lote → pestaña «Donante» ✅ | Contacto y recogida (email, y de la oferta: organización, persona, teléfono, dirección, fecha y equipos) y respuestas del donante, que se pueden corregir | Administradores y gestores de circuito del lote (antes, solo los gestores de circuito veían la pestaña) |
| Lote → pestaña «e-RAEE» ✅ | Formulario del movimiento (propuesto con las respuestas del donante mientras no se guarda), lo que hay que corregir y revisar, las líneas a declarar, los dispositivos y la descarga | La ven los usuarios de la organización; editan y descargan los autorizados a declarar |

Todas solo aparecen si `ERAEE_ENABLED` está activo y, salvo la de
inscripción, si la organización tiene su registro activo. Selectores con búsqueda para
municipios y marcas (catálogos grandes).

Ayuda contextual: una página nueva en el sitio de ayuda (ereuse-doc3) y el
icono de ayuda de cada pantalla enlazando a ella. La página ya existe, oculta
mientras dura la prueba piloto (véase el paso 7); los iconos aún no enlazan
a ella.

## Pruebas

- Carga de catálogos: idempotente, desactiva códigos que desaparecen.
- Validación: un caso por regla, con el código de error de e-RAEE en el
  nombre del test.
- Agrupación: varias marcas y pesos en una línea, partición a 1000 unidades,
  dispositivos con y sin peso propio, reescalado con peso medido.
- Exportación: cabeceras y número de filas de cada hoja; sin fechas con zona
  horaria (openpyxl).
- Permisos y visibilidad: con `ERAEE_ENABLED` apagado no hay pestaña ni
  URLs; otra organización no ve el lote.

## Flujo B2B: cómo encaja en los lotes

Esta sección describe hacia dónde va la integración una vez exista el envío
(fase 2). De ella, la fase 1 implementa las ofertas de donación por
invitación y las preguntas al donante (paso 3): son sencillas y permiten
enseñar el flujo a un reacondicionador antes de tener envío.

### Por qué importa también la entrada

e-RAEE **no admite una salida de RAEE sin su entrada previa** (art. 8 de la
Orden). Además, las salidas de RAEE enteros se declaran con las **referencias
de etiqueta que e-RAEE asigna a cada aparato al dar de alta la entrada**
(`sendWasteEntries` las devuelve y `sendWasteOutputsByReference` las usa). Si
DeviceHub guarda la etiqueta de cada dispositivo al declarar la entrada, la
salida se prepara casi sola. Por eso el valor está sobre todo en la salida,
pero depende de haber declarado bien la entrada.

### Ofertas de donación: el donante inicia la entrega

Antes, el primer contacto («tengo 30 portátiles») pasaba fuera de DeviceHub y
el donante solo intervenía al final, para confirmar los equipos ya
inventariados. Ahora la entrega puede empezar en DeviceHub, **por
invitación**: no hay formulario público, para no recibir spam, ni cuentas de
donante.

1. **Un administrador invita al donante** con su email (Lotes → «Ofertas de
   donación»). Se crea una `DonationOffer` (app `lot`) cuyo UUID es la
   credencial, como en la página del donante. Si la instancia envía correo,
   el donante recibe el enlace; si no (las instancias de demo), el
   administrador lo copia y se lo envía a mano. El enlace está siempre en la
   ficha de la oferta.
2. **El donante describe la oferta** sin cuenta: organización, contacto, qué
   equipos y cuántos, dirección de recogida y desde cuándo. Si la
   organización usa e-RAEE, un segundo paso hace las mismas preguntas que la
   página del donante (`DonorWasteDeclaration`), con el nombre y las unidades
   ya rellenos. Al enviarla, quien invitó recibe un aviso por correo. Puede
   cambiarla mientras la organización no responda.
3. **El administrador acepta o rechaza.** Aceptar crea el lote de entrada
   (nombre y grupo a elegir) con el `Donor` ya añadido y sus respuestas, y el
   movimiento e-RAEE del lote sale propuesto con el NIF, el nombre, el tipo
   de entregador y la dirección de recogida.
4. **Sigue el flujo de siempre:** recogida, inventario, el donante acepta
   los equipos en su página o indica diferencias (véase la sección
   siguiente) y se prepara la declaración.

### Lo recibido frente a lo ofrecido: el donante acepta o indica diferencias

La página del donante ya existía: lista los equipos que la organización ha
registrado al recibirlos (lo que de verdad ha llegado) y el donante los
aceptaba con un enlace (`AcceptDonorView`, que marcaba `reconciliation` y
avisaba a los suscritos al lote). Ahora es un formulario en la misma página,
con un **comentario** opcional y dos botones:

- **Aceptar**, con o sin comentario: marca `reconciliation` y avisa como
  antes (si la organización usa e-RAEE, pasa antes por sus preguntas). El
  aviso lleva el comentario.
- **Indicar diferencias**, con el comentario obligatorio (faltan equipos,
  hay equipos que no son suyos...): guarda la fecha en `Donor.differences`,
  avisa por correo y no acepta. Las diferencias se aclaran fuera de
  DeviceHub (correo, teléfono); después el donante acepta desde la misma
  página. La fecha se conserva como constancia.

Avisa a los suscritos al lote y, si viene de una oferta, a quien invitó al
donante. La pestaña Donante muestra el estado (aceptado, diferencias por
aclarar o pendiente) y el comentario; Participantes marca las diferencias, y
la pestaña e-RAEE avisa mientras no se acepte. Abrir el enlace antiguo de
aceptar ya no acepta (lleva a la página): así ningún programa que abra
enlaces puede aceptar por el donante. No se genera un albarán de recepción:
la propia lista de la página hace ese papel, y el número de albarán o DI va
en el movimiento e-RAEE.

Estados: invitada, pendiente (enviada por el donante), aceptada y
rechazada. Una oferta aceptada no se puede borrar: es parte de la historia
del lote, que la enlaza desde la página del donante.

### Lote de entrada (donante → reacondicionador)

1. **El donante responde en la página que ya usa** (fase 1, paso 3). El
   donante abre su enlace, ve los dispositivos del lote y los acepta o indica
   diferencias (`Donor`, `DonorView`). Al aceptar se añaden unas pocas
   preguntas:
   - **Cómo se entrega:** como producto (donación o transferencia para
     reutilizar) o como residuo (RAEE).
   - **Borrado de datos:** ya borrados con certificado, ya borrados sin
     certificado, o que los borre el receptor.
   - **Si es residuo:** NIF, razón social, tipo de entregador (`05` productor
     de RAEE profesional en el caso de una empresa), provincia y, si los
     tiene, unidades y peso aproximados.
2. **Si es producto**, no se declara nada en e-RAEE. Queda constancia en el
   lote y, si se pide, se emite un justificante de donación.
3. **Si es residuo**, DeviceHub crea un **borrador de declaración de entrada**
   con lo que ya sabe: el donante como entregador, la operación por defecto
   de la organización (`R1401`), los códigos y el peso estimado de cada tipo
   (`DeviceTypeWasteMapping`) y el DI o albarán del transporte.
4. **El borrador se actualiza al registrar los equipos.** Cada dispositivo
   que entra en el lote aporta su número de serie y su marca, y se avisa si
   las cantidades no cuadran con lo que dijo el donante.
5. **El operador revisa** las líneas agrupadas, corrige pesos o códigos si
   hace falta y la envía ahora o la aprueba para el envío programado (véase
   «Envío por servicio web»). DeviceHub guarda lo enviado, la respuesta y
   **la etiqueta de cada dispositivo**.

El borrado de datos no forma parte de e-RAEE, pero sí de la relación B2B: va
en el mismo formulario del donante y, si el equipo pasa por Workbench, se
acompaña del certificado de borrado.

### Lote de salida (reacondicionador → gestor mayorista o comercio)

DeviceHub elige la operación de e-RAEE según lo que sale:

| Qué sale | Operación e-RAEE | Qué aporta DeviceHub |
|---|---|---|
| RAEE enteros no reparables | `sendWasteOutputsByReference` | Las etiquetas guardadas en la entrada, el grupo de tratamiento y el destino |
| Fracciones de desmontaje (cables, placas, plásticos…) | `sendWasteOutputs` con LER de componente (anexo 18) y peso | Partidas por peso: hace falta poder añadir al lote líneas sin número de serie, porque hoy desmontar es solo un estado |
| Aparatos preparados para la reutilización, hacia un comercio o un beneficiario | `sendWasteOutputs` con código de producto reutilizado (anexo 17) | El código de la tabla de tipos y los datos del destino; puede enlazar con la entrega a beneficiarios |

El flujo es el mismo que en la entrada:

1. Al marcar el lote como listo para salir, DeviceHub genera el borrador.
2. Los datos del destino (NIF, NIMA, inscripción, operación en destino) y del
   transportista salen de una **libreta de gestores y transportistas
   habituales** de la organización, para no teclearlos cada vez.
3. Se valida con las reglas de e-RAEE. El operador la revisa y la envía ahora
   o la aprueba para el envío programado.
4. Si hay un error, se anula (`unsuscribeOutputCode`) y se reenvía: e-RAEE no
   permite modificar por servicio web.

Cuando un aparato se prepara para la reutilización, `treatReferenceCodes`
registra el tratamiento de su etiqueta.

### Automatizar sin perder el control

- **Borrador automático, aprobación de una persona.** La configuración de
  estados y lotes solo decide cuándo se crea el borrador y dónde aparecen los
  botones. Un cambio de estado nunca aprueba ni envía una declaración.
- **Estados de una declaración:** borrador → aprobada → enviando → aceptada o
  rechazada → anulada. Una aprobada que caduca (véase más abajo) vuelve a
  borrador.
- **Bandeja de declaraciones** de la organización: borradores por revisar,
  aprobadas a la espera del envío programado, rechazadas con su motivo.
- **Registro de auditoría** de cada declaración: quién la aprobó, cuándo se
  envió, qué se envió, qué respondió e-RAEE (incluidos sus códigos de error) y
  las anulaciones.
- **Sin acceso al servicio web**, el mismo borrador se exporta para teclearlo
  en la web de e-RAEE (la exportación de la fase 1) y se marca a mano como
  declarado, anotando las etiquetas si se quiere usar después la salida por
  referencia.

### Envío por servicio web (SOAP)

Si la entidad comparte con DeviceHub su acceso a los servicios web de e-RAEE,
DeviceHub envía las declaraciones directamente.

**Credenciales.** La entidad pide a e-RAEE el acceso a servicios web: el
usuario es su NIF y la contraseña es una específica para servicios web,
distinta de la del acceso a la web, y se puede cambiar desde e-RAEE si deja
de compartirse. En DeviceHub:

- Solo los administradores de la organización la introducen, en la pantalla
  «Inscripción e-RAEE».
- Se guarda **cifrada** con una clave de la instancia que viene de una
  variable de entorno, no de la base de datos. Hoy el token del servicio de
  firma (`signing_auth_token`) se guarda en claro y se vuelve a pintar en el
  formulario. Para e-RAEE no se haría así: la contraseña no se muestra nunca
  y, si el campo se deja vacío, se conserva la guardada.
- Un botón «Probar conexión» comprueba el acceso sin dar de alta nada. Falta
  confirmar qué operación del servicio sirve para eso.
- Sin credenciales, solo se ofrece la exportación.

**Al ver una declaración** válida, el operador elige:

- **«Enviar ahora»**: muestra lo que se enviará, pide confirmación, envía en
  el momento y enseña la respuesta (etiquetas asignadas o errores).
- **«Aprobar para el envío programado»**: queda aprobada y sale en el
  siguiente envío programado, por ejemplo cada noche. Hasta entonces se puede
  retirar la aprobación. Es la versión automática del «enviar todo lo
  revisado»: en lugar de que alguien pulse un botón cada día, la aprobación de
  cada declaración ya decide que se envíe.

En la bandeja también se puede «Enviar ahora las aprobadas» sin esperar a la
hora programada.

**Garantías del envío programado:**

- **Se envía exactamente lo que se aprobó.** Al aprobar, el contenido de la
  declaración queda fijado. Si después cambia el lote (un dispositivo añadido
  o quitado, un peso corregido), la aprobación caduca, la declaración vuelve a
  borrador y se avisa para revisarla de nuevo.
- **Se vuelve a validar justo antes de enviar**, porque los catálogos o la
  inscripción de la organización pueden haber cambiado. Si falla, no se envía
  y queda en la bandeja con el motivo.
- **Quien aprobó tiene que seguir autorizado** cuando sale el envío. Si
  entretanto ha perdido la autorización o se ha dado de baja, la
  declaración vuelve a borrador para que la apruebe otra persona.
- **Orden de envío:** primero las entradas y después las salidas. Una salida
  por referencia que depende de una entrada todavía no aceptada espera al
  siguiente envío.
- **Errores:** los de red se reintentan con espera. Los que devuelve e-RAEE
  (sus códigos de validación) no se reintentan: la declaración queda
  rechazada con el código y el texto.
- **Sin envíos dobles:** la declaración pasa a «enviando» antes de llamar al
  servicio, y la respuesta se guarda en cuanto llega. Si el proceso se corta
  en medio, la declaración queda marcada para revisión manual en vez de
  reenviarse a ciegas.
- **Aviso al terminar:** un correo a quien aprobó las declaraciones, o a los
  administradores, con el resumen de aceptadas y rechazadas.

**Cómo se programa.** DeviceHub no tiene hoy un planificador de tareas. El
envío sería un comando, `manage.py send_eraee_declarations`, que procesa las
aprobadas de todas las organizaciones con credenciales. Se puede ejecutar de
dos formas:

- con cron en la máquina;
- con un servicio más en `docker-compose.yml` que lo lance en bucle, como ya
  hace el servicio `certbot`.

La hora se configura por instancia. Un envío al día encaja con el art. 3.2 de
la Orden, que permite actualizar una vez al día cuando hay varios
movimientos.

El acto deliberado es **la aprobación de cada declaración por una persona**.
Lo único automático es cuándo viaja.

### Reacondicionadores que no son gestores

Si la entidad no está inscrita como gestor, no declara en e-RAEE: lo declara
el gestor que recibe. DeviceHub genera entonces un **documento de entrega**
con la lista de dispositivos, LER-RAEE, pesos y números de serie, para que el
receptor registre su entrada. Si el receptor también usa DeviceHub, el lote
se le puede transferir digitalmente.

## Plan de trabajo de la fase 1

1. ✅ App `eraee`, modelos `WasteCatalogEntry`, `InstitutionWasteRegistration`
   y `DeviceTypeWasteMapping`, migraciones (la 0002 carga los catálogos) y
   comando `load_eraee_catalogs`.
2. ✅ Pantallas de administración: «Inscripción e-RAEE» (tarjeta en el panel
   de administración) y «Códigos e-RAEE» (botón en Tipos de producto), en
   castellano y catalán. Ocultas si `DEVICEHUB_ERAEE` no está activo.
3. ✅ **Preguntas al donante.** Si la organización tiene el registro e-RAEE
   activo, el botón «Aceptar» de la página del donante (`DonorView`, que
   guarda antes el comentario) lleva a un formulario de `eraee` con las
   preguntas (`DonorWasteDeclaration`). Al guardarlo se sigue con la
   aceptación de siempre (`DonorAnswerMixin.accept_donor`: marca la
   conciliación y avisa a los suscritos al lote y a quien invitó al
   donante). El reacondicionador ve las respuestas en la pestaña Donante del
   lote; las pueden corregir los administradores y los usuarios autorizados
   a declarar, que se eligen en «Inscripción e-RAEE». Sin registro e-RAEE,
   «Aceptar» acepta directamente, sin preguntas.
4. ✅ Modelo `LotWasteMovement` (sin pantalla) y `report.py` con validación y
   agrupación, y sus pruebas.
5. ✅ Pestaña del lote, con el formulario del movimiento, y exportación
   xlsx/csv.
6. Resumen anual.
7. ✅ en parte: **página de ayuda.** Publicada como página oculta en
   https://docs.ereuse.org/help/es/eraee/ (fuera del menú, de la búsqueda y
   del sitemap, con `noindex`), en la rama `docs/eraee-fase1` del repositorio
   de la ayuda. Falta enlazar el icono de ayuda de cada pantalla.

Además, para enseñarlo a un reacondicionador:

- ✅ **Ofertas de donación por invitación** (véase «Ofertas de donación»).
- ✅ **Datos de demo** (véase «Datos de demo»).

## Datos de demo

`load_eraee_demo_data` completa los datos de `load_demo_data` con la historia
entera. El entrypoint de Docker lo ejecuta cuando `DEVICEHUB_DEMO` y
`DEVICEHUB_ERAEE` son `true`, como en demo.ereuse.org, que se reinicia cada
día. Crea:

- La organización como gestor en Barcelona (NIF, NIMA e inscripción
  ficticios) y `circuit-manager@example.org` autorizado a declarar.
- Los códigos e-RAEE y el peso por defecto de Laptop, Desktop y Server.
- Cuatro ofertas, una por estado: invitada, pendiente (con respuestas de
  residuo), rechazada y aceptada.
- La oferta aceptada como lote «Donación Empresa Ejemplo»: 10 portátiles y 3
  sobremesas, el donante ya ha confirmado y el movimiento guardado. Está
  listo para descargar la hoja.
- El lote `donante-orgB` con 3 equipos y un donante que ha indicado una
  diferencia (ofreció 4) y aún no ha aceptado.
- El lote de salida «Venta Botiga Exemple»: 6 de los portátiles donados,
  hacia una tienda de segunda mano.

Los equipos se crean como en la importación desde hoja de cálculo
(`WebSnapshot`), porque conservan el tipo de producto. Los snapshots
sintéticos de `add_demo_devices` dan el modelo como tipo (`get_chassis` de
las evidencias antiguas) y e-RAEE no encontraría sus códigos. Se puede
ejecutar más de una vez.

## Fase 2: envío por servicio web

Envía a e-RAEE lo que la fase 1 prepara. Necesita que estén hechos los pasos
4 y 5 de la fase 1: `report.py` valida y agrupa, y `LotWasteMovement` guarda
los datos del movimiento. El diseño funcional está en «Flujo B2B»; aquí van
las piezas y el orden.

### Piezas

1. **Declaraciones como objetos.** Un modelo `EraeeDeclaration` por lote y
   movimiento guarda el tipo de operación, el estado (borrador → aprobada →
   enviando → aceptada o rechazada → anulada), el contenido fijado al
   aprobar, la respuesta y los códigos de error de e-RAEE, quién la aprobó y
   cuándo se envió. Es a la vez la bandeja y el registro de auditoría.
2. **Etiquetas por dispositivo.** Cada etiqueta que e-RAEE devuelve al
   declarar una entrada se guarda junto al dispositivo y la declaración. Es
   lo que permite automatizar la salida por referencia.
3. **Libreta de gestores y transportistas** de cada organización (NIF,
   NIMA, inscripción, dirección), para no teclear el destino en cada salida.
4. **Cliente del servicio web.** Hoy no hay ninguna librería SOAP en
   `requirements.txt`, solo `requests`. Hay dos opciones:
   - `zeep`: lee el WSDL y valida los mensajes, pero añade dependencias
     (`lxml`);
   - `requests` con el XML montado a mano: sigue lo que hace
     `credentials/services.py`, pero la validación contra el XSD sería cosa
     nuestra.

   Propuesta: `zeep`, porque el servicio tiene más de diez operaciones con
   muchos campos.
5. **Credenciales cifradas**, en la pantalla «Inscripción e-RAEE», con un
   botón «Probar conexión». Django no cifra campos por sí solo: hará falta
   `cryptography` (Fernet) con la clave en una variable de entorno.
6. **Pestaña e-RAEE del lote.** Muestra la vista previa con la validación y
   los botones «Enviar ahora», «Aprobar para el envío programado» y
   «Anular».
7. **Envío programado.** El comando `send_eraee_declarations` se lanza con
   cron o con un servicio en `docker-compose.yml`.

### Entregas

Cada entrega se puede enseñar por separado a las entidades.

| Entrega | Qué incluye | Por qué en este orden |
|---|---|---|
| 2a | Entradas (`sendWasteEntries`) con «Enviar ahora», etiquetas guardadas y anulación (`unsuscribeEntryCode`) | Sin entrada no hay salida, y es el caso más simple |
| 2b | Salidas de producto preparado para reutilizar (`sendWasteOutputs` con código de producto) y `treatReferenceCodes` | Es lo propio de un centro PxR, y solo necesita los códigos que ya tienen los tipos |
| 2c | Bandeja, aprobación y envío programado | Llega cuando ya hay envíos manuales funcionando |
| 2d | RAEE enteros a gestor (`sendWasteOutputsByReference`) y libreta de gestores | Necesita las etiquetas de 2a |
| 2e | Fracciones de desmontaje por peso (`sendWasteOutputs` con LER de componente) | Requiere poder añadir al lote partidas sin número de serie, algo que hoy no existe |

Las preguntas al donante, que eran parte de este flujo, se adelantan a la
fase 1 (paso 3). Los documentos de identificación (DI) en e-SIR o en el SDR
de la ARC quedan para la fase 3.

### Qué hace falta de fuera

- **Una entidad piloto** con acceso a servicios web pedido a e-RAEE. Sin
  eso no se puede probar nada real.
- **El entorno de pruebas del MITECO** (véase «Entorno de pruebas del
  MITECO»). Sin él, solo se puede probar contra un servicio simulado
  construido a partir del WSDL, o con envíos reales anulados después, que no
  es buena idea.
- **Las respuestas del soporte de e-RAEE** (véase «Preguntas para el
  soporte de e-RAEE»). La de los equipos que entran como producto y acaban
  siendo residuo afecta a 2d.
- **De las entidades:** qué parte de su salida va como producto
  reutilizado, como RAEE entero y como fracciones. Decide si 2b va antes que
  2d, como se propone.

## Preguntas para las entidades (fase 0)

Lo que ya sabemos (2026-12-03):

- **La mayor parte entra como residuo**, aunque sea reutilizable. El lote será
  «residuo» por defecto.
- **No llega con etiqueta ni código de lote de e-RAEE.** La fase 2 empieza por
  `sendWasteEntries` (alta de entrada completa), no por
  `sendWasteEntriesByBatchCode`.
- **No suelen pesar: estiman.** El peso por tipo es el caso normal.
- **NIMA e inscripción en el RPGR:** si la entidad no los tiene a mano, se
  pueden consultar en su perfil de e-RAEE.

Pendiente de preguntar:

- ¿Están dadas de alta en e-RAEE y quién registra hoy las entradas y salidas?
  ¿Cuántas por semana?
- En Catalunya, ¿los DI de las salidas a reciclaje los hacen ellas en el SDR o
  el transportista o gestor de destino?
- Tras ver las pantallas: ¿los códigos que proponemos para sus tipos de
  producto (p. ej. portátil → LER-RAEE 20013662, producto reutilizado 02106)
  coinciden con lo que declaran hoy?
- ¿Qué parte de su salida va como RAEE entero, como fracciones de desmontaje
  y como producto reutilizado? Decide qué tipo de salida construir primero.

## Preguntas para el soporte de e-RAEE

- **Equipos que entran como producto y acaban siendo residuo.** Si un equipo
  donado para reutilizar resulta no reparable, el productor del residuo es el
  propio reacondicionador. ¿Cómo se registra su entrada para poder darle
  salida después? ¿Con tipo de entregador `09` (poseedor) u otro? Por cómo
  funcionan las entidades, será un caso frecuente.
- **Probar la conexión.** ¿Qué operación sirve para comprobar el acceso sin
  dar de alta nada?
- **Acceso al entorno de pruebas** (véase la sección siguiente).

## Entorno de pruebas del MITECO

El manual de integración (rev. 64) documenta un entorno de preproducción
(«PRE. Pruebas Ministerio») para los servicios web:

- WSDL: `https://preservicio.mapa.gob.es/raee-service/soap-raee/soapRaee.wsdl`
- Punto de acceso: `https://preservicio.mapa.gob.es/raee-service/soap-raee`

El 2026-12-03 ese nombre **no resolvía en DNS público** (el de producción,
`servicio.mapa.gob.es`, sí). Puede estar restringido a IP autorizadas o haber
cambiado. Hay que preguntarlo al soporte de e-RAEE (soporte.raee@tragsa.es,
913 538 395) al pedir el acceso a servicios web. Para la fase 2 hace falta,
en cualquier caso, que una entidad dada de alta solicite ese acceso (usuario:
su NIF; contraseña específica de servicios web).
