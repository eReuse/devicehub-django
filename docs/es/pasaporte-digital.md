# Pasaporte digital de producto (DPP)

El pasaporte digital de producto (DPP) de una unidad es una credencial verificable con el formato UNTP 0.7.0. La emite la instancia de DeviceHub de quien acaba de reacondicionar esa unidad y la firma IdHub. Recoge lo que se sabe de la unidad (configuración, estado, grado, garantía) y lo que dicen fuentes públicas de su modelo (etiqueta energética de la UE, soporte de software, consumo).

**El pasaporte es un documento público.** Cualquiera que tenga el enlace o escanee su código QR puede leerlo, y el DID del equipo apunta a él.

## Configuración

Hace falta una instancia de IdHub que firme las credenciales.

1. En **Admin → Panel → Digital Product Passports → Edit**, pestaña **Identity (DID) & Connection**:
   - activar los pasaportes;
   - la URL de la API de IdHub, por ejemplo `https://idhub.example.org/api/v1/`;
   - el token de la API;
   - el DID con el que firma la institución.
2. En **Protocol Schemas**, el esquema de cada tipo de credencial. Para el pasaporte es `DigitalProductPassport.json`. Los esquemas tienen que existir en IdHub.
3. **Recomendado:** emitir el **registro de instalación (DFR)** en la pestaña **Facility Record (DFR)**. Los pasaportes enlazan con él como lugar de reacondicionamiento. Sin DFR, el pasaporte lleva solo el nombre de la institución.

**Requisito de IdHub:** con la versión de IdHub de `main` de octubre de 2026 (c906604), la emisión por la API responde 400 aunque IdHub haya firmado la credencial. Hace falta la corrección que devuelve la credencial como objeto JSON.

## Emitir un pasaporte

1. Abrir la ficha del equipo, pestaña **Credenciales digitales**.
2. Pulsar **Emitir DPP**.
3. Rellenar los datos opcionales: grado estético, meses de garantía, enlace a las condiciones de la garantía, guía de reparación y notas del operador.
4. Pulsar **Confirmar y emitir pasaporte**.

DeviceHub prepara el pasaporte, IdHub lo valida contra el esquema y lo firma, y DeviceHub lo guarda. Después crea el DID del equipo, si no lo tenía, y le añade un servicio `ProductPassport` que apunta a la página del pasaporte.

### Pasaporte nuevo de la misma unidad

Un pasaporte firmado no se puede modificar. Si cambia algo de la unidad (una reparación, otra garantía, un nuevo reacondicionamiento), se emite uno nuevo, que **sustituye** al anterior:

- **El nuevo enlaza con el anterior:** lleva en `relatedDocument` un enlace «Previous passport (fecha)» al último pasaporte que la institución había emitido para esa unidad. Como el enlace va firmado, la cadena de pasaportes se puede recorrer y verificar hacia atrás. En la página aparece como «Sustituye al pasaporte emitido el …».
- **El anterior avisa de que está sustituido:** su página muestra «El … se emitió un pasaporte más reciente de esta unidad, que sustituye a este», con el enlace al último. DeviceHub lo calcula de sus registros, así que no hace falta tocar la credencial firmada.
- **El DID del equipo apunta solo al último.**

La credencial antigua no lleva ninguna marca de sustitución que un verificador ajeno a DeviceHub pueda comprobar por sí solo: IdHub todavía no añade estado (`credentialStatus`) a las credenciales UNTP.

## Qué contiene

| Parte | Qué lleva | De dónde sale |
|---|---|---|
| Identificación | DID del equipo, granularidad (unidad), categoría | DeviceHub |
| Características | fabricante, modelo, procesador, memoria, almacenamiento… | Evidencias (Workbench o alta manual) |
| Número de serie | **solo los últimos caracteres** (`itemNumberHint`), por ejemplo `••••3456` | Evidencias |
| Estado | grado estético, garantía, notas | Formulario de emisión |
| Declaraciones (`performanceClaim`) | clase energética, clase e índice de reparabilidad, ciclos de batería, resistencia a caídas, años de actualizaciones del sistema; consumo típico anual | EPREL y ENERGY STAR, si hay datos del modelo |
| Soporte | fin de las actualizaciones de seguridad (`securityUpdatesUntil`) | endoflife.date, si hay datos del modelo |
| Documentos (`relatedDocument`) | guía de reparación, ficha EPREL, recambios, certificación ENERGY STAR, periodos de soporte | Formulario y datos del modelo |
| Lugar | instalación del reacondicionador, enlazada a su DFR | DFR de la institución |
| Firma | emisor (DID de la institución) y prueba criptográfica | IdHub |

Las declaraciones de EPREL y ENERGY STAR son del fabricante. El pasaporte las reproduce de esas fuentes oficiales y enlaza la ficha correspondiente como evidencia.

## Qué se publica y qué no

El pasaporte no lleva ningún identificador completo de la unidad: ni número de serie, ni IMEI, ni MAC. En los equipos dados de alta a mano, las columnas con identificadores (serie, IMEI, MAC, UUID, ICCID…) no pasan al pasaporte.

**Pista del número de serie:** el pasaporte lleva los últimos caracteres del número de serie. Sirven para que quien tiene el equipo compruebe que el pasaporte es suyo, y para distinguir la unidad de otras del mismo modelo. Las reglas son:
- como mucho 4 caracteres visibles y al menos 6 ocultos, así que un número de 7 caracteres solo muestra 1, y uno de 6 o menos no tiene pista;
- la máscara (`••••`) tiene siempre la misma longitud, para no revelar cuántos caracteres tiene el número;
- no hay pista de algo que parezca una MAC o un IMEI, ni de textos de relleno como «To be filled by O.E.M.»;
- todas las salidas usan la misma regla (`credentials/identifiers.py`), para que no se puedan juntar trozos distintos del número.

**Número completo:** los usuarios con sesión de la institución que emitió el pasaporte ven en su página el número completo, con la marca «Solo lo ve tu organización», y un enlace **Volver al dispositivo**. Ese número se lee de DeviceHub, no de la credencial. Esta versión de la página se sirve como privada (`Cache-Control: private, no-store`) para que ninguna caché compartida la guarde. Los usuarios de otras instituciones de la misma instancia ven la versión pública.

**Pasaportes anteriores:** los emitidos antes de este cambio llevan el número de serie completo (`itemNumber`). Están firmados y no se pueden modificar.

## La página del pasaporte

La página es `/evidence/credential/<uuid>/`.

- **Idioma:** se muestra en el idioma preferido del navegador entre castellano, inglés y catalán. Se puede cambiar en el pie.
- **Ayudas:** al pasar el ratón por el nombre de un campo se ve qué significa. La etiqueta de la derecha del valor dice de dónde viene: observado en la unidad, declarado por el fabricante, de la comunidad o calculado.
- **Botones:**
  - **Fuente** descarga la credencial firmada en JSON;
  - **Validar** enlaza con el verificador del IdHub configurado (`<URL de la API>/verify`);
  - **Imprimir** da una versión para papel, sin el número completo.
- **Código QR:** lleva a la misma página.
- **Credencial en JSON-LD:** un programa que pida `Accept: application/ld+json` a la misma URL recibe la credencial firmada.

## Datos del modelo

Los datos públicos de cada modelo se guardan en una tabla local de DeviceHub. Al emitir un pasaporte solo se lee esa tabla: nunca se consulta un servicio externo durante la emisión, y si no hay datos del modelo el pasaporte se emite igual.

La tabla se llena con el comando `refresh_model_data`:

```bash
docker compose exec devicehub-django python manage.py refresh_model_data
```

- **Qué hace:** recorre los modelos del inventario y consulta solo lo que falta, lo que tiene más de 30 días o lo que falló la vez anterior.
- **Al terminar:** lista los modelos de los que ninguna fuente tiene datos.
- **Opciones:**
  - `--owner ID`: limitarse al inventario de una institución;
  - `--max-age DÍAS`: cambiar los 30 días;
  - `--model FABRICANTE MODELO`: un solo modelo.
- **Cuándo ejecutarlo:** con cron, por ejemplo una vez por semana, y a mano cuando entre un modelo nuevo.

| Fuente | Qué aporta | Cobertura | Cómo se busca |
|---|---|---|---|
| [EPREL](https://eprel.ec.europa.eu) (UE) | Etiqueta energética: clase energética, reparabilidad, batería, caídas, años de actualizaciones, enlaces de reparación y recambios | Móviles y tabletas comercializados en la UE desde junio de 2025 | Por número de registro (ver abajo) |
| [endoflife.date](https://endoflife.date) (comunidad) | Fin de las actualizaciones de seguridad, fecha de lanzamiento | Bastantes móviles (Samsung, Google, Fairphone, Apple, Motorola, Nokia, OnePlus) | Automática, por marca y modelo |
| [ENERGY STAR](https://www.energystar.gov) (EE. UU.) | Consumo típico anual (TEC) y límite | Ordenadores certificados con la especificación 9.0, casi todos de 2023 en adelante. No incluye móviles | Automática, con coincidencia estricta: si dos certificaciones comparten nombre, no se asigna ninguna |

**Asociar un modelo a EPREL.** Sin clave de API, EPREL no permite buscar por modelo, solo por número de registro. El número está en la etiqueta energética del equipo o de la caja: el código QR de la etiqueta lleva a `https://eprel.ec.europa.eu/qr/<número>`. Basta hacerlo una vez por modelo:

```bash
python manage.py refresh_model_data --model Fairphone FP5 --eprel https://eprel.ec.europa.eu/qr/2378858
```

**Qué se envía fuera:** solo nombres de marca y números de registro EPREL, con un identificador de cliente genérico. Nunca datos de la unidad ni de la institución. El servidor necesita salida a internet hacia `eprel.ec.europa.eu`, `endoflife.date` y `data.energystar.gov`.

**Equipos antiguos:** muchos de los equipos que se reacondicionan hoy (ordenadores de 2014 a 2020, móviles anteriores a 2025) no están en EPREL ni en ENERGY STAR. Su pasaporte lleva solo lo que DeviceHub sabe de la unidad.
