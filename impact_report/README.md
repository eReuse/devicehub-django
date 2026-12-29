# Impact report

Writes a static page (`index.html`) and its data (`report.json`) with the
aggregated activity and impact of one institution. It only reads the database,
and the output has no identifiers, serial numbers, lots, e-mails or user names.

The page has all the languages of the interface, and opens in the one of the
reader if possible. With the default states no other option is needed:

```sh
./manage.py impact_report example-org --period 2026 --out ./report-2026
```

An institution with its own states says what they mean:

```sh
./manage.py impact_report AUCOOP --period 2026 --lang ca --out ./report-2026 \
    --state received=entrada --state review=per-revisar \
    --state blocked=pendent-donant --state recycling=per-desmantellar \
    --state refurbished=per-donació
```

- `--period`: `2026`, `2026-S1`, `2026-S2` or `2026-11`.
- `--lang`: language shown first when the one of the reader is not available.
- `--logo FILE`: logo of the institution (SVG, PNG, JPEG or WebP, up to 300 kB),
  shown on a white background next to the one of eReuse.org.
- `--state ROLE=STATE`: the state by name or by its order number. Names are
  safer: the number depends on the institution and changes when the states are
  reordered. Several states can have the same role.

| Role | Default states | Until December 2026 |
|---|---|---|
| `received` | RECEIVED | INBOX |
| `review` | INSPECTED, FOR REPAIR, REPAIRED, FOR UPGRADE, UPGRADED, SOFTWARE INSTALLED, TESTED | VISUAL INSPECTION, REPAIR, INSTALL, TEST |
| `blocked` | | |
| `refurbished` | FOR DELIVERY | PACKAGING |
| `delivered` | DELIVERED | DONATION |
| `recycling` | FOR RECYCLING | DISMANTLE |
| `recycled` | RECYCLED | |

- `--type CATEGORY=TYPE`: category of a custom product type, for example
  `--type smartphone=Mòbil`. `Desktop`, `Laptop`, `Smartphone` and `Tablet` are
  known already.
- `--factors FILE`: use another copy of `factors.json`.

## Report of a donation or a donor

```sh
./manage.py impact_report example-org --list-lots
./manage.py impact_report example-org --lot 12 --out ./donation-12
./manage.py impact_report example-org --donor it@hospital.example --period 2026 \
    --donor-name "Hospital" --out ./hospital-2026
```

- `--lot ID`: one donation. The id is unique; it is also in the address of the
  lot page. Repeated, it joins several lots: use it for a donor without e-mail.
- `--donor EMAIL`: all the lots with that donor. Repeat it if the same
  organisation has several addresses. The e-mail is never in the report.
- `--period`: only the lots registered (created) in it.
- `--donor-name`: name to show. Without it, the lot property `donor_name` (tab
  *Properties* of the lot) is used and, for a single lot, the name of the lot.

These reports follow the devices of the lots until today, also after the end of
the period. A device in several lots counts once in the total. They show the
names of the lots and can be about very few devices, so they are meant for the
donor and not for publication without its agreement.

## In DeviceHub

The tab *Impact report* of a lot is for administrators and for the circuit
manager of the lot. It has the report of the donation and, for administrators,
the ones of its donor: all its donations, and by year. Each one can be opened,
or downloaded as one HTML file to send by e-mail.

### Addresses without an account

They are not active by default. To share reports also by their address:

    DEVICEHUB_IMPACT_PUBLIC_LINKS=true
    DEVICEHUB_IMPACT_LINK_DAYS=365

Whoever has the address can see the report without an account, with data of the
last 15 minutes at most. It cannot be guessed, and search engines are asked not
to index it. It stops working:

- after `DEVICEHUB_IMPACT_LINK_DAYS` days. A lower value also cancels the
  addresses that are older than that;
- when the lot is deleted;
- for the report of a donor, when the donor is removed from that lot or its
  e-mail changes.

`DEVICEHUB_IMPACT_PUBLIC_LINKS=false` stops all of them at once, but the ones
that have not expired work again if it is activated later. Changing the
`SECRET_KEY` of the server cancels them for ever, and closes all the sessions.
One address cannot be cancelled alone.

Before activating them in a public server:

- Use `DEVICEHUB_DEBUG=false`, a long random `SECRET_KEY` and https. The
  addresses always start with `https://` unless `DEVICEHUB_DEBUG=true`.
- Check that the names of the lots have no personal data, as they are shown.
- Limit in the web server the requests to `/impact/shared/`. The first visit
  reads the whole inventory of the institution; the next ones are cached.
- The logo is loaded from its own address, which can see who opens the report.

### Settings

An institution with its own states has to say what they mean in `.env`; the
command uses it too, and `--state` has priority. It is for the whole server:

    DEVICEHUB_IMPACT_STATES="refurbished=per-donació,recycling=per-desmantellar"

The logo is the one of the institution in DeviceHub, loaded from its address.

## How devices are counted

- *Received*: first evidence in the period.
- *Refurbished for reuse*: enters `refurbished` or `delivered`. *Delivered*:
  enters `delivered`. *Destined for recycling*: enters `recycling` or
  `recycled`. *Handed over to a recycler*: enters `recycled`. In all of them,
  the first time counts, if it happened in the period and the device is still
  in one of those states at the end of it.
- A device that was *delivered* has been reused, also if it comes back or is
  recycled later. It then counts both as refurbished and as destined for
  recycling, and the page says how many were reused before.
- The impact uses the devices *refurbished for reuse*: a device that is ready
  will be reused, so it counts from that moment and not again on delivery.
- The dates come from the state changes in `DeviceLog`. If they are missing, the
  date of the current state is used.
- A device counts once per indicator, also over several periods. A second reuse
  of the same device is therefore not counted. A device that fails after the
  end of a month is in the report of that month but not in the yearly one.

If a state was renamed, old log entries keep the old name. Unless that is one of
the defaults, the change then counts from the date of the current state.

## Impact

With `s` the share of people who would otherwise have received a new device:

    avoided = devices × (s × avoided_kg − (1 − s) × access_kg)

The method is the one of Roura et al. (2026), <https://doi.org/10.1016/j.clpl.2025.100123>:
`avoided_kg` is scenario 3 − scenario 2 and `access_kg` is scenario 2 −
scenario 1. Mixing both with `s` is an addition of this report.

The values are those of the algorithm `ereuse2026-v0` of DeviceHub (in
development, not in `main` yet) for a device received in 2026 with the standard
period of reuse, so that both give the same emissions avoided for the same
devices. They use open data (ADEME Base Carbone) and are lower than the medians
of Table 1 of the paper, which use Ecoinvent: 161 and not 226 kg for a desktop,
151 and not 173 kg for a laptop. With the data of manufacturers (Boavizta,
percentiles 10 to 90) they would be 192–420 and 139–324 kg.

The hours are always the standard ones. The hours measured in a second evidence
are not used: they would change `access_kg`, but not `avoided_kg`. When
`ereuse2026` is in `main`, this report should call it instead of `factors.json`.
See `sources` in `factors.json`.

## Open Repair

`ords` in `report.json` gives the category of the Open Repair Data Standard for
each category of the report, so that totals can be compared by type with
<https://openrepair.org> data. The report itself is not in that format, which
has one record for each repair attempt. *Other products* have no equivalent.

## Indicators

They follow the reports of eReuse.org for its donors:

- *Reuse rate*: refurbished / (refurbished + destined for recycling without
  having been reused).
- *Work*: hours for each reused or recycled device in `factors.json`.
- *Hours of use*: expected for the whole new use, from `factors.json`, not
  measured: 3600 h in 3 years for desktops and 2880 h in 2 years for laptops.
- *People or organisations that have received devices*: only for donations, and
  only the beneficiaries marked as delivered in DeviceHub.

## Look

The page follows <https://ereuse.org> and has its logo (`logo.html`), used here
with the agreement of eReuse.org. The logo is not covered by the licence of the
code: an independent project that reuses the code should put its own.
