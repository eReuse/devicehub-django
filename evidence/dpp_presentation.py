"""Human-readable presentation of a Digital Product Passport credential (UNTP 0.7.0).

Builds a plain-data view model for ``evidence/templates/dpp_credential.html`` so that the template only
loops over sections and rows. It understands the eReuse ICT characteristics profile
(https://docs.ereuse.org/dpp/ict/0.1) and falls back to a generic, readable rendering for any other
``characteristics`` content (including the flat keys of the current UNTP 0.7.0 builder): nested objects
become nested rows, never Python ``repr`` strings.
"""
import re

from django.utils.translation import gettext_lazy as _
from django.utils import translation
from django.utils.translation import ngettext, pgettext_lazy

ICT_PROFILE_PREFIX = "https://docs.ereuse.org/dpp/ict/"
UNKNOWN_FACILITY = "urn:ereuse:facility:unknown"

# UN/CEFACT Recommendation 20 unit codes used in claims
UNITS = {"C62": "", "ANN": _("years"), "MON": _("months"), "HUR": _("hours"), "KWH": "kWh", "WTT": "W", "P1": "%"}

LIFECYCLE_STATES = {
    "S0": _("Manufactured"), "S1": _("Placed on the market"), "S2": _("Acquired, not in use"), "S3": _("In use"),
    "S4": _("In maintenance or repair"), "S5": _("In preparation for reuse"), "S6": _("Available for reuse"),
    "S7": _("Awaiting collection"), "S8": _("In end-of-life treatment"),
}
LIFECYCLE_EVENTS = {
    "E01": _("Manufactured"), "E02": _("Placed on the market"), "E03": _("Acquired"), "E04": _("Put into use"),
    "E05": _("Software updated"), "E06": _("Maintenance or repair started"), "E07": _("Maintenance or repair completed"),
    "E08": _("Hardware configuration changed"), "E09": _("Ownership or custody transferred"), "E10": _("Taken back"),
    "E11": _("Data sanitized"), "E12": _("Refurbished"), "E13": _("Remanufactured"), "E14": _("End of use declared"),
    "E15": _("Collected as e-waste"), "E16": _("Selected for preparing for reuse"),
    "E17": _("Disassembled and depolluted"), "E18": _("Recycled or disposed"),
}
EVIDENCE = {"observed": _("Observed"), "declared": _("Declared"), "community": _("Community"), "derived": _("Derived")}
# what each kind of evidence says about the value (tooltip of the source badge)
EVIDENCE_HELP = {
    "observed": _("Value observed on the device by a refurbisher."),
    "declared": _("Value declared by the manufacturer or taken from an official register."),
    "community": _("Value from community-maintained sources."),
    "derived": _("Value calculated from other data."),
}
ROLES = {
    "manufacturer": _("Manufacturer"), "importer": _("Importer"), "distributor": _("Distributor"), "seller": _("Seller"),
    "consumer": _("Consumer"), "owner": _("Owner"), "user": _("User"), "serviceProvider": _("Service provider"),
    "repairer": _("Repairer"), "refurbisher": _("Refurbisher"), "remanufacturer": _("Remanufacturer or refurbisher"),
    "sanitizationServiceProvider": _("Data sanitization provider"), "collectionPoint": _("Collection point"),
    "wasteOperator": _("Waste operator"), "takeBackScheme": _("Take-back scheme"), "community": _("Community"),
    "other": _("Other"), "producer": _("Producer"), "recycler": _("Recycler"), "processor": pgettext_lazy("party role", "Processor"),
}
ASSURANCE = {"selfDeclaration": _("self-declaration"), "thirdParty": _("third party"),
             "accreditedAuditor": _("accredited auditor"), "unspecified": _("unspecified")}
DEVICE_CLASS = {"laptop": _("Laptop"), "desktop": _("Desktop computer"), "all-in-one": _("All-in-one computer"),
                "server": _("Server"), "smartphone": _("Smartphone"), "tablet": _("Tablet"), "monitor": _("Monitor"),
                "other": _("Other")}
SANITIZATION_METHOD = {"clear": _("clear"), "purge": _("purge"), "destruct": _("destruct"),
                       "overwrite": _("overwrite"), "blockErase": _("block erase"), "cryptoErase": _("cryptographic erase"),
                       "degauss": _("degauss"), "other": _("other"), "full": _("full verification"),
                       "quickSampling": _("sampling verification"), "none": _("no verification")}
PART_ORIGIN = {"new": _("new"), "used": _("used"), "compatible": _("compatible"), "unknown": _("unknown origin")}
LINK_TYPES = {"dpp": _("Product passport"), "dfr": _("Facility record"), "evidence": _("Evidence")}
# UNTP has no refurbisher or repairer role: whoever refurbishes or repairs is a remanufacturer
REFURBISHER_ROLES = ("remanufacturer", "refurbisher", "repairer")
# What each field means and where its value usually comes from (tooltip on the field name), by English label
HELP = {
    "Refurbished by": _("Organisation that prepared this unit for reuse. Links to its Digital Facility Record when there is one."),
    "Refurbished on": _("Date the refurbishment was completed."),
    "Functional test": _("Result of the functional tests run by the refurbisher and, if any, the tests that failed."),
    "Battery health": _("Battery capacity left compared with when it was new."),
    "Storage condition": _("Health of the storage drive: SMART self-assessment and power-on hours."),
    "Data erasure": _("How the previous user's data was removed: date, method (clear, purge or destruct, as in ITU-T L.1081) and media erased."),
    "Parts replaced": _("Components replaced during refurbishment and where the new ones come from."),
    "Cosmetic grade": _("Appearance of the unit as graded by the refurbisher (A is the best)."),
    "Refurbisher warranty": _("Commercial warranty offered by the refurbisher for this unit."),
    "Warranty terms": _("Conditions of that warranty."),
    "Notes": _("Remarks written by the refurbisher."),
    "Operating system": _("Operating system and version installed."),
    "Security patch level": _("Date of the latest Android security patch installed."),
    "Vendor security patch level": _("Date of the latest security patch for the manufacturer's own components."),
    "Manufacturer software support": _("Minimum period of operating system updates declared by the manufacturer, as required by Regulation (EU) 2023/1670 for phones and tablets."),
    "Security updates until (community data)": _("Date when security updates for this model end, according to community data."),
    "Shipped with": _("Operating system version the model was launched with."),
    "Latest official version observed": _("Newest official operating system version that refurbishers have seen on this model."),
    "Latest security patch observed": _("Newest security patch that refurbishers have seen on this model."),
    "Eligible for Windows 11": _("Whether the hardware meets Microsoft's requirements for Windows 11."),
    "Bootloader can be unlocked": _("Whether another operating system can be installed, which can extend the useful life of the device."),
    "Alternative operating systems": _("Community operating systems known to run on this model."),
    "Processor": _("Processor model."),
    "System on chip": _("Main chip that integrates processor, graphics and modem."),
    "Memory (RAM)": _("Working memory installed."),
    "Storage": _("Capacity and technology of the storage drives."),
    "Battery rated capacity": _("Capacity of the battery when new."),
    "User-replaceable battery": _("Whether users can replace the battery themselves with commonly available tools (Regulation (EU) 2023/1542, Art. 11)."),
    "Charging connector": _("Charging port (common charger rules, Directive (EU) 2022/2380)."),
    "Charger power required": _("Power the device needs from a charger."),
    "EU repairability class": _("Repairability class (A to E) shown on the EU energy label."),
    "EU repairability index": _("Repairability score (out of 5) that gives that class."),
    "Repair instructions": _("Guide to repair this model."),
    "Spare parts": _("Where to get spare parts for this model."),
    "Repairability index parameters": _("Score of each parameter of the repairability index (fasteners, tools, spare parts…)."),
    "Battery endurance": _("Full charge cycles the battery withstands before falling to 80 % of its capacity."),
    "Repeated free fall class": _("Resistance to accidental drops (class A to E)."),
    "Falls without defect": _("Drops survived without defects in the standard test."),
    "Dust and water protection": _("IP rating against dust and water."),
    "Scratch resistance": _("Resistance of the screen to scratches (Mohs hardness level)."),
    "EU energy class": _("Energy efficiency class on the EU energy label."),
    "Battery life per charge": _("Hours of use with one full charge."),
    "ENERGY STAR typical energy consumption": _("Yearly energy use in the ENERGY STAR test."),
    "ENERGY STAR limit": _("Maximum yearly energy use allowed to get the ENERGY STAR label."),
    "On the EU market": _("Period in which the model was placed on the EU market."),
    "Release date": _("Date the model was first released."),
    "Manufacturer warranty when new": _("Warranty the manufacturer gave with the new product."),
    "Take-back and collection": _("Where to return the device when you no longer use it."),
    "How to erase your data": _("Instructions to remove your personal data before handing the device on."),
    "Built-in data erasure": _("Erasure function included in the device, such as a factory reset of an encrypted device."),
    "WEEE category": _("Category under the Waste Electrical and Electronic Equipment Directive 2012/19/EU."),
    "Manufacturer": _("Company that made the device."),
    "Brand": _("Brand under which the model is sold."),
    "Model": _("Commercial name of the model."),
    "Model number": _("Model or variant identifier given by the manufacturer."),
    "GTIN": _("GS1 trade item number (barcode) of the model."),
    "EPREL registration number": _("Entry of the model in the European Product Registry for Energy Labelling."),
    "ENERGY STAR ID": _("Identifier of the model in the ENERGY STAR product finder."),
    "Device codename": _("Internal codename used by Android and by community projects."),
    "Units observed": _("Units of this model inspected by refurbishers."),
    "Organisations": _("Refurbishing organisations that contributed those observations."),
    "Configurations observed": _("Hardware configurations (memory, storage…) seen on units of this model."),
    "Aggregates": _("Statistics computed from those observations."),
    "Granularity": _("Whether this passport describes a model, a batch or a single item."),
    "Serial number": _("Manufacturer's serial number of this unit. Only in the restricted version."),
    "Serial number (last characters)": _("Last characters of the serial number, to check that it is the same unit without publishing the full number."),
    "Device type": _("Kind of device (smartphone, laptop…)."),
    "Batch number": _("Production batch."),
}
YES_NO = {True: _("Yes"), False: _("No"), "yes": _("Yes"), "no": _("No"), "unknown": _("Unknown")}

# Legacy flat characteristics of the current UNTP 0.7.0 builder
LEGACY_LABELS = {"operatorNotes": _("Operator notes"), "itemCondition": _("Condition"), "warrantyPromise": _("Warranty"),
                 "cpu_model": _("Processor"), "ram_total": _("Memory (RAM)"), "ram_type": _("Memory type"),
                 "drive": _("Storage"), "chassis": _("Type"), "manufacturer": _("Manufacturer"), "model": _("Model"),
                 "securityUpdatesUntil": _("Security updates until (community data)")}
LEGACY_GRADES = {"GradeA": _("Grade A (Like New)"), "GradeB": _("Grade B (Good)"), "GradeC": _("Grade C (Fair)"),
                 "GradeD": _("Grade D (Poor)")}


# ---------------------------------------------------------------------------
# small formatting helpers

def humanize(key):
    """camelCase or snake_case key → 'Camel case'."""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(key)).replace("_", " ").strip()
    return s[:1].upper() + s[1:].lower() if s else s


def _get(d, path):
    for p in path.split("/"):
        if not isinstance(d, dict) or p not in d:
            return None
        d = d[p]
    return d


def _empty(v):
    return v is None or v == "" or v == [] or v == {}


def _num(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, int) and abs(v) >= 10000:
        return f"{v:,}".replace(",", " ")
    return str(v)


def link(url, text=None):
    return {"url": url, "text": text or url}


def generic_value(v):
    """Any JSON value → text, link, or list of nested rows (never a Python repr)."""
    if isinstance(v, bool):
        return YES_NO[v]
    if isinstance(v, (int, float)):
        return _num(v)
    if isinstance(v, str):
        return link(v) if re.match(r"^https?://", v) else v
    if isinstance(v, list):
        if all(not isinstance(x, (dict, list)) for x in v):
            return ", ".join(x if isinstance(x, str) else str(generic_value(x)) for x in v)
        return {"rows": [r for x in v for r in (generic_rows(x) if isinstance(x, dict) else [row("", generic_value(x))])]}
    if isinstance(v, dict):
        return {"rows": generic_rows(v)}
    return str(v)


def row(label, value, path=None, source=None):
    return {"label": label, "value": value, "path": path, "source": source}


def generic_rows(d, prefix="", skip=()):
    return [row(humanize(k), generic_value(v), f"{prefix}/{k}") for k, v in d.items()
            if k not in skip and not str(k).startswith("@") and not _empty(v)]


# ---------------------------------------------------------------------------
# ICT profile

def _support(sw):
    out = []
    ds = sw.get("declaredSupport") or {}
    if ds.get("minYearsUpdates") is not None:
        txt = _("at least %(years)s years of updates") % {"years": ds["minYearsUpdates"]}
        if ds.get("committedEndDate"):
            txt = _("%(text)s (until %(date)s)") % {"text": txt, "date": ds["committedEndDate"]}
        out.append(row(_("Manufacturer software support"), txt, "/software/declaredSupport"))
    cs = sw.get("communitySupport") or {}
    if cs.get("securityEndDate"):
        v = link(cs["url"], cs["securityEndDate"]) if cs.get("url") else cs["securityEndDate"]
        out.append(row(_("Security updates until (community data)"), v, "/software/communitySupport"))
    return out


def _storage(items):
    parts = []
    for s in items or []:
        t = " ".join(x for x in (f"{_num(s['capacityGB'])} GB" if s.get("capacityGB") is not None else "",
                                 s.get("technology") or "", s.get("model") or "") if x)
        if t:
            parts.append(t)
    return ", ".join(parts)


def _sanitization(ds):
    if not ds:
        return None
    if not ds.get("performed"):
        return _("Not performed")
    bits = [_("Done on %(date)s") % {"date": ds["date"]} if ds.get("date") else _("Done")]
    for k in ("methodType", "methodUsed"):
        if ds.get(k):
            bits.append(SANITIZATION_METHOD.get(ds[k], ds[k]))
    if ds.get("verificationMethod"):
        bits.append(str(SANITIZATION_METHOD.get(ds["verificationMethod"], ds["verificationMethod"])))
    if ds.get("tool"):
        bits.append(ds["tool"])
    if ds.get("mediaCount"):
        n = ds["mediaCount"]
        bits.append(ngettext("%(n)s storage medium", "%(n)s storage media", n) % {"n": n})
    if ds.get("standardApplied"):
        bits.append(ds["standardApplied"])
    return " · ".join(str(b) for b in bits)


def _with_unit(v, unit):
    return None if v is None else f"{_num(v)} {unit}".strip()


def ict_sections(c, refurbisher=None):
    """Sections for the ICT profile, in reading order. Each row keeps its JSON Pointer for provenance.
    ``refurbisher`` is the value of the "Refurbished by" row (name, linked to its facility record if known)."""
    ident, hw, sw = c.get("identification") or {}, c.get("hardware") or {}, c.get("software") or {}
    rep, dur, en = c.get("repairability") or {}, c.get("durability") or {}, c.get("energy") or {}
    mk, eou, rf = c.get("market") or {}, c.get("endOfUse") or {}, c.get("refurbishment") or {}
    sections = []

    def add(title, icon, rows, extra_from=None, known=()):
        rows = [r for r in rows if not _empty(r["value"])]
        if extra_from:
            block, prefix = extra_from
            rows += generic_rows(block, prefix, skip=known)
        if rows:
            sections.append({"title": title, "icon": icon, "rows": rows})

    rs = rf.get("storageCondition") or {}
    storage_cond = None
    if rs:
        storage_cond = ", ".join(str(x) for x in (
            YES_NO.get(rs.get("healthy")) and (_("healthy") if rs.get("healthy") else _("faults detected")),
            rs.get("powerOnHours") is not None and _("%(h)s power-on hours") % {"h": _num(rs["powerOnHours"])}) if x)
    ft = rf.get("functionalTest") or {}
    test = None
    if ft:
        test = ft.get("verdict") or ""
        if ft.get("failed"):
            test = (_("%(verdict)s (failed: %(tests)s)") % {"verdict": test, "tests": ", ".join(ft["failed"])}).strip()
    add(_("Refurbishment"), "bi-tools", [
        row(_("Refurbished by"), refurbisher if rf else None),
        row(_("Refurbished on"), rf.get("date"), "/refurbishment/date"),
        row(_("Functional test"), test, "/refurbishment/functionalTest"),
        row(_("Battery health"), _with_unit(rf.get("batteryHealthPct"), "%"), "/refurbishment/batteryHealthPct"),
        row(_("Storage condition"), storage_cond, "/refurbishment/storageCondition"),
        row(_("Data erasure"), _sanitization(rf.get("dataSanitization")), "/refurbishment/dataSanitization"),
        row(_("Parts replaced"), ", ".join(f"{p['part']} ({PART_ORIGIN.get(p.get('origin'), p.get('origin') or '')})".replace(" ()", "")
                                           for p in rf.get("partsReplaced") or []), "/refurbishment/partsReplaced"),
        row(_("Cosmetic grade"), rf.get("cosmeticGrade"), "/refurbishment/cosmeticGrade"),
        row(_("Refurbisher warranty"), _("%(n)s months") % {"n": rf["warrantyMonths"]} if rf.get("warrantyMonths") else None,
            "/refurbishment/warrantyMonths"),
        row(_("Warranty terms"), link(rf["warrantyTerms"]) if rf.get("warrantyTerms") else None, "/refurbishment/warrantyTerms"),
        row(_("Notes"), rf.get("operatorNotes"), "/refurbishment/operatorNotes"),
    ], (rf, "/refurbishment"), {"date", "functionalTest", "batteryHealthPct", "storageCondition", "dataSanitization",
                                "partsReplaced", "cosmeticGrade", "warrantyMonths", "warrantyTerms", "operatorNotes",
                                "itemNumberHint"})

    os_name = " ".join(x for x in ((sw.get("osFamily") or "").capitalize().replace("Ios", "iOS").replace("Chromeos", "ChromeOS")
                                   .replace("Macos", "macOS"), sw.get("osVersion") or "") if x)
    add(_("Software"), "bi-cpu", [
        row(_("Operating system"), os_name, "/software/osVersion"),
        row(_("Security patch level"), sw.get("securityPatchLevel"), "/software/securityPatchLevel"),
        row(_("Vendor security patch level"), sw.get("vendorSecurityPatchLevel"), "/software/vendorSecurityPatchLevel"),
        *_support(sw),
        row(_("Shipped with"), sw.get("launchOsVersion"), "/software/launchOsVersion"),
        row(_("Latest official version observed"), sw.get("maxOfficialOsObserved"), "/software/maxOfficialOsObserved"),
        row(_("Latest security patch observed"), sw.get("latestSecurityPatchObserved"), "/software/latestSecurityPatchObserved"),
        row(_("Eligible for Windows 11"), YES_NO.get(sw.get("windows11Eligible")), "/software/windows11Eligible"),
        row(_("Bootloader can be unlocked"), YES_NO.get(sw.get("bootloaderUnlockable")), "/software/bootloaderUnlockable"),
        row(_("Alternative operating systems"),
            [link(a["url"], f"{a['name']}" + (f" ({a['status']})" if a.get("status") and a["status"] != "unknown" else ""))
             if a.get("url") else a["name"] for a in sw.get("alternativeOS") or []], "/software/alternativeOS"),
    ], (sw, "/software"), {"osFamily", "osVersion", "securityPatchLevel", "vendorSecurityPatchLevel", "declaredSupport",
                           "communitySupport", "launchOsVersion", "maxOfficialOsObserved", "latestSecurityPatchObserved",
                           "windows11Eligible", "bootloaderUnlockable", "alternativeOS"})

    bat, chg = hw.get("battery") or {}, hw.get("charger") or {}
    ram = hw.get("ramMB")
    add(_("Hardware"), "bi-motherboard", [
        row(_("Processor"), (hw.get("cpu") or {}).get("model"), "/hardware/cpu"),
        row(_("System on chip"), hw.get("soc"), "/hardware/soc"),
        row(_("Memory (RAM)"), (f"{ram / 1024:.0f} GB" if ram and ram >= 1024 else _with_unit(ram, "MB")), "/hardware/ramMB"),
        row(_("Storage"), _storage(hw.get("storage")), "/hardware/storage"),
        row(_("Battery rated capacity"), " / ".join(x for x in (_with_unit(bat.get("ratedCapacityMAh"), "mAh"),
                                                                 _with_unit(bat.get("ratedCapacityWh"), "Wh")) if x),
            "/hardware/battery"),
        row(_("User-replaceable battery"), YES_NO.get(bat.get("userReplaceable")), "/hardware/battery"),
        row(_("Charging connector"), chg.get("receptacle", "").replace("_", "-") or None, "/hardware/charger"),
        row(_("Charger power required"), _with_unit(chg.get("requiredOutputPowerW"), "W"), "/hardware/charger"),
    ], (hw, "/hardware"), {"cpu", "soc", "ramMB", "storage", "battery", "charger", "configurationsObserved"})

    add(_("Repairability and durability"), "bi-wrench-adjustable", [
        row(_("EU repairability class"), rep.get("euRepairabilityClass"), "/repairability"),
        row(_("EU repairability index"), f"{rep['euRepairabilityIndex']} / 5" if rep.get("euRepairabilityIndex") is not None else None,
            "/repairability"),
        row(_("Repair instructions"), link(rep["repairInstructionsUrl"]) if rep.get("repairInstructionsUrl") else None, "/repairability"),
        row(_("Spare parts"), link(rep["sparePartsInfoUrl"]) if rep.get("sparePartsInfoUrl") else None, "/repairability"),
        row(_("Repairability index parameters"), generic_value(rep.get("scores")) if rep.get("scores") else None, "/repairability"),
        row(_("Battery endurance"), _("%(n)s full cycles (to 80 %% capacity)") % {"n": _num(dur["batteryEnduranceCycles"])}
            if dur.get("batteryEnduranceCycles") else None, "/durability"),
        row(_("Repeated free fall class"), dur.get("repeatedFreeFallClass"), "/durability"),
        row(_("Falls without defect"), dur.get("fallsWithoutDefect"), "/durability"),
        row(_("Dust and water protection"), dur.get("ingressProtection"), "/durability"),
        row(_("Scratch resistance"), dur.get("screenScratchResistance"), "/durability"),
    ])

    es = en.get("energyStar") or {}
    add(_("Energy"), "bi-lightning-charge", [
        row(_("EU energy class"), en.get("euEnergyClass"), "/energy"),
        row(_("Battery life per charge"), _with_unit(en.get("batteryEndurancePerCycleHours"), "h"), "/energy"),
        row(_("ENERGY STAR typical energy consumption"), _with_unit(es.get("tecKWh"), _("kWh/year")) if es else None,
            "/energy/energyStar"),
        row(_("ENERGY STAR limit"), _with_unit(es.get("tecMaxKWh"), _("kWh/year")) if es else None, "/energy/energyStar"),
    ])

    period = " – ".join(x for x in (mk.get("placementStart"), mk.get("placementEnd")) if x)
    add(_("Market"), "bi-calendar3", [
        row(_("On the EU market"), period, "/market"),
        row(_("Release date"), mk.get("releaseDate"), "/market/releaseDate"),
        row(_("Manufacturer warranty when new"), _("%(n)s years") % {"n": mk["warrantyYearsNew"]} if mk.get("warrantyYearsNew") else None,
            "/market"),
    ])

    add(_("End of use"), "bi-recycle", [
        row(_("Take-back and collection"), link(eou["takeBackInfoUrl"]) if eou.get("takeBackInfoUrl") else None, "/endOfUse"),
        row(_("How to erase your data"), link(eou["dataSanitizationInstructionsUrl"]) if eou.get("dataSanitizationInstructionsUrl") else None,
            "/endOfUse"),
        row(_("Built-in data erasure"), SANITIZATION_METHOD.get(eou.get("builtInSanitization"), eou.get("builtInSanitization")),
            "/endOfUse"),
        row(_("WEEE category"), eou.get("weeeCategory"), "/endOfUse"),
    ])

    add(_("Identification"), "bi-upc-scan", [
        row(_("Manufacturer"), ident.get("manufacturer"), "/identification"),
        row(_("Brand"), ident.get("brand"), "/identification"),
        row(_("Model"), ident.get("modelName"), "/identification"),
        row(_("Model number"), ident.get("modelNumber"), "/identification"),
        row(_("GTIN"), ", ".join(ident.get("gtin") or []), "/identification/gtin"),
        row(_("EPREL registration number"), ident.get("eprelRegistrationNumber"), "/identification/eprelRegistrationNumber"),
        row(_("ENERGY STAR ID"), ident.get("energyStarId"), "/identification"),
        row(_("Device codename"), ident.get("androidCodename"), "/identification"),
    ], (ident, "/identification"), {"manufacturer", "brand", "modelName", "modelNumber", "gtin", "eprelRegistrationNumber",
                                    "energyStarId", "androidCodename", "modelFamily"})

    ev = c.get("refurbisherEvidence") or {}
    if ev:
        add(_("Observed by refurbishers"), "bi-people", [
            row(_("Units observed"), ev.get("units"), "/refurbisherEvidence"),
            row(_("Organisations"), ev.get("organisations"), "/refurbisherEvidence"),
            row(_("Configurations observed"), generic_value(hw.get("configurationsObserved")) if hw.get("configurationsObserved") else None,
                "/hardware/configurationsObserved"),
            row(_("Aggregates"), generic_value(ev.get("aggregates")) if ev.get("aggregates") else None, "/refurbisherEvidence"),
        ])
    return sections


def provenance_index(c):
    """JSON Pointer → source badge; a row takes the most specific pointer that is a prefix of its path."""
    out = {}
    for p in c.get("provenance") or []:
        if not isinstance(p, dict) or not p.get("path"):
            continue
        tip = [str(EVIDENCE_HELP[p["evidence"]])] if p.get("evidence") in EVIDENCE_HELP else []
        if p.get("source"):
            tip.append(str(_("Source: %(source)s") % {"source": p["source"]}) + ".")
        role = ROLES.get(p.get("contributorRole"), p.get("contributorRole"))
        if role:
            who = str(_("Contributed by: %(role)s") % {"role": role})
            if ASSURANCE.get(p.get("assuranceLevel")):
                who += f" ({ASSURANCE[p['assuranceLevel']]})"
            if p.get("date"):
                who += ", " + str(_("as of %(date)s") % {"date": p["date"]})
            tip.append(who + ".")
        tip = " ".join(tip)
        out[p["path"]] = {"label": EVIDENCE.get(p.get("evidence"), p.get("evidence")), "kind": p.get("evidence"), "title": tip}
    return out


def _attach_sources(sections, prov):
    def best(path):
        if not path:
            return None
        cands = [k for k in prov if path == k or path.startswith(k + "/") or k.startswith(path + "/")]
        exact = [k for k in cands if path == k or path.startswith(k + "/")]
        k = max(exact, key=len) if exact else (min(cands, key=len) if cands else None)
        return prov.get(k)
    for s in sections:
        for r in s["rows"]:
            r["source"] = best(r["path"])


def summary(c):
    lc, rf = c.get("lifecycle") or {}, c.get("refurbishment") or {}
    sw, rep, en = c.get("software") or {}, c.get("repairability") or {}, c.get("energy") or {}
    items = []
    if lc.get("state"):
        items.append({"label": _("Status"), "value": LIFECYCLE_STATES.get(lc["state"], lc["state"]),
                      "note": _("as of %(date)s") % {"date": lc["stateAsOf"]} if lc.get("stateAsOf") else "", "icon": "bi-flag"})
    if rf.get("cosmeticGrade"):
        items.append({"label": _("Cosmetic grade"), "value": rf["cosmeticGrade"], "icon": "bi-stars"})
    if rf.get("batteryHealthPct") is not None:
        items.append({"label": _("Battery health"), "value": f"{_num(rf['batteryHealthPct'])} %", "icon": "bi-battery-half"})
    if rf.get("warrantyMonths"):
        items.append({"label": _("Warranty"), "value": _("%(n)s months") % {"n": rf["warrantyMonths"]}, "icon": "bi-shield-check"})
    ds = rf.get("dataSanitization") or {}
    if ds:
        items.append({"label": _("Data erasure"), "value": _("Done") if ds.get("performed") else _("Not performed"),
                      "note": SANITIZATION_METHOD.get(ds.get("methodType"), ds.get("methodType") or ""), "icon": "bi-eraser"})
    end = (sw.get("declaredSupport") or {}).get("committedEndDate") or (sw.get("communitySupport") or {}).get("securityEndDate")
    if end:
        items.append({"label": _("Software updates until"), "value": end, "icon": "bi-arrow-repeat"})
    if rep.get("euRepairabilityClass"):
        items.append({"label": _("EU repairability class"), "value": rep["euRepairabilityClass"], "icon": "bi-wrench-adjustable"})
    if en.get("euEnergyClass"):
        items.append({"label": _("EU energy class"), "value": en["euEnergyClass"], "icon": "bi-lightning-charge"})
    return items


def lifecycle_events(c):
    out = []
    for e in (c.get("lifecycle") or {}).get("events") or []:
        out.append({"code": e.get("event"), "label": LIFECYCLE_EVENTS.get(e.get("event"), e.get("event")), "date": e.get("date"),
                    "by": ROLES.get(e.get("contributorRole"), e.get("contributorRole")), "record": e.get("record")})
    return sorted(out, key=lambda x: x["date"] or "")


# ---------------------------------------------------------------------------
# legacy characteristics (flat keys of the current builder)

def legacy_rows(c):
    rows = []
    for k, v in c.items():
        if k in ("serial", "itemNumberHint") or _empty(v) or v in (0, "0", "-", "N/A", "None"):
            continue
        if k == "warrantyPromise" and isinstance(v, dict):
            val = _("%(n)s months") % {"n": v["durationMonths"]} if v.get("durationMonths") else _("Included")
            if v.get("termsOfService"):
                val = [val, link(v["termsOfService"], _("Terms"))]
        elif k == "ram_total" and isinstance(v, (int, float)):
            val = f"{v / 1024:.0f} GB" if v >= 1024 else f"{_num(v)} MB"
        elif k == "itemCondition":
            val = LEGACY_GRADES.get(v, v)
        else:
            val = generic_value(v)
        rows.append(row(LEGACY_LABELS.get(k, humanize(k)), val, f"/{k}"))
    return rows


# ---------------------------------------------------------------------------
# claims, documents, parties

def _perf_text(p):
    parts = []
    sc = (p.get("score") or {}).get("code")
    ms = p.get("measure") or {}
    if sc:
        parts.append(str(sc))
    if ms.get("value") is not None:
        unit = UNITS.get(ms.get("unit"), ms.get("unit") or "")
        parts.append(f"{_num(ms['value'])} {unit}".strip())
    return " · ".join(parts)


def claims(product):
    out = []
    for c in product.get("performanceClaim") or []:
        refs = [link(r["id"], r.get("name") or r["id"]) for r in (c.get("referenceRegulation") or []) + (c.get("referenceStandard") or [])
                if r.get("id")]
        out.append({
            "name": c.get("name"), "date": c.get("claimDate"), "description": c.get("description"),
            "values": [{"metric": (p.get("metric") or {}).get("name"), "value": _perf_text(p)} for p in c.get("claimedPerformance") or []],
            "references": refs,
            "criteria": [link(r["id"], r.get("name") or r["id"]) for r in c.get("referenceCriteria") or [] if r.get("id")],
            "evidence": [link(e["linkURL"], e.get("linkName")) for e in c.get("evidence") or [] if e.get("linkURL")],
            "topics": [t.get("name") for t in c.get("conformityTopic") or [] if t.get("name")],
        })
    return out


# credentials/untp_0_7_0.PREVIOUS_PASSPORT_NAME: the link of a new passport to the one it supersedes
PREVIOUS_PASSPORT_NAME = "Previous passport"


def previous_passport(product):
    """{url, date} of the passport this one supersedes, from its 'Previous passport (YYYY-MM-DD)' link."""
    for d in product.get("relatedDocument") or []:
        name = d.get("linkName") or ""
        if d.get("linkURL") and name.startswith(PREVIOUS_PASSPORT_NAME):
            m = re.search(r"\((\d{4}-\d{2}-\d{2})\)", name)
            return {"url": d["linkURL"], "date": m.group(1) if m else None}
    return None


def documents(product):
    out = []
    previous = previous_passport(product)
    for d in product.get("relatedDocument") or []:
        if not d.get("linkURL"):
            continue
        kind = (d.get("linkType") or "").rstrip("/").rsplit("/", 1)[-1]
        if previous and d["linkURL"] == previous["url"]:
            text = (_("Previous passport (%(date)s)") % {"date": previous["date"]}) if previous["date"] \
                else _("Previous passport")
            out.append({"url": d["linkURL"], "text": text, "type": _("Superseded passport"), "primary": False})
            continue
        out.append({"url": d["linkURL"], "text": d.get("linkName") or d["linkURL"], "type": LINK_TYPES.get(kind, ""),
                    "primary": kind == "dpp"})
    return sorted(out, key=lambda x: not x["primary"])


def _is_url(v):
    return str(v or "").startswith(("https://", "http://"))


def facility_record_url(product, facility_records=None):
    """Where to read the Digital Facility Record of the facility that produced or refurbished the item:
    a related document of link type dfr; else the facility id when it is a URL (DeviceHub uses the public
    page of its latest DFR as the facility id); else ``facility_records`` (facility id -> URL), which the view
    fills with the issuing institution's own DFR. These links are not part of the signed credential unless
    they come from the credential itself."""
    for d in product.get("relatedDocument") or []:
        if (d.get("linkType") or "").rstrip("/").rsplit("/", 1)[-1] == "dfr" and d.get("linkURL"):
            return d["linkURL"]
    fid = (product.get("producedAtFacility") or {}).get("id")
    if fid == UNKNOWN_FACILITY:
        return None
    if _is_url(fid):
        return fid
    return (facility_records or {}).get(fid)


def parties(product, record_url=None):
    fid = (product.get("producedAtFacility") or {}).get("id")
    out = []
    for r in product.get("relatedParty") or []:
        party = r.get("party") or {}
        url = party.get("id") if _is_url(party.get("id")) else None
        if not url and record_url and (party.get("id") == fid or r.get("role") in REFURBISHER_ROLES):
            url = record_url
        out.append({"name": party.get("name") or party.get("id"),
                    "role": ROLES.get(r.get("role"), humanize(r.get("role") or "")), "url": url})
    return out


def refurbisher_value(product, record_url=None):
    """Name of the refurbishing entity: the remanufacturer party, else the facility; linked to the DFR."""
    party = next(((r.get("party") or {}) for r in product.get("relatedParty") or []
                  if r.get("role") in REFURBISHER_ROLES), {})
    facility = product.get("producedAtFacility") or {}
    if facility.get("id") == UNKNOWN_FACILITY:
        facility = {}
    name = party.get("name") or facility.get("name") or party.get("id")
    if not name:
        return None
    return link(record_url, name) if record_url else name


# ---------------------------------------------------------------------------

def as_value(v):
    """Normalise a value for the template: text, link, list or nested rows."""
    if isinstance(v, dict) and "rows" in v:
        return {"kind": "rows", "rows": [dict(r, value=as_value(r["value"])) for r in v["rows"]]}
    if isinstance(v, dict) and "url" in v:
        return {"kind": "link", "url": v["url"], "text": v.get("text") or v["url"]}
    if isinstance(v, (list, tuple)):
        return {"kind": "list", "items": [as_value(x) for x in v]}
    return {"kind": "text", "text": v}


def _tooltip(r):
    """Tooltip of a field name: only what the field means. What the value is and where it comes from goes in
    the tooltip of the source badge next to the value."""
    with translation.override(None):
        key = str(r["label"])
    return str(HELP[key]) if key in HELP else None


def _normalise_rows(rows):
    return [dict(r, value=as_value(r["value"]), help=_tooltip(r)) for r in rows]


CPC_SCHEME = "https://unstats.un.org/unsd/classifications/Econ/cpc/"
# Short names for the UN CPC classes used by DeviceHub; the official name goes to the tooltip.
CPC_SHORT = {"452": _("Computers and parts"), "4722": _("Phones and similar devices")}


def categories(product):
    """productCategory as short labels; the official name (and scheme) is kept as the tooltip."""
    out = []
    for cat in product.get("productCategory") or []:
        if not isinstance(cat, dict):
            continue
        code, name = str(cat.get("code") or ""), cat.get("name") or ""
        short = CPC_SHORT.get(code) if cat.get("schemeId", CPC_SCHEME) == CPC_SCHEME else None
        scheme = cat.get("schemeName") or ""
        out.append({"label": short or name or code, "code": code,
                    "title": " · ".join(x for x in (scheme, f"{code}: {name}" if name else code) if x)})
    return out


def build_presentation(credential, facility_records=None):
    """View model of a DPP credential. ``facility_records`` maps facility ids to the URL of their Digital
    Facility Record, for facilities whose id is not itself a URL."""
    product = credential.get("credentialSubject") or {}
    if isinstance(product, list):
        product = product[0] if product else {}
    c = product.get("characteristics") or {}
    is_ict = str(c.get("profile", "")).startswith(ICT_PROFILE_PREFIX)
    refurbished = is_ict and bool(c.get("refurbishment") or c.get("lifecycle"))

    facility = product.get("producedAtFacility") or {}
    country = product.get("countryOfProduction") or {}
    record_url = facility_record_url(product, facility_records)
    origin = {
        "facility_label": _("Refurbished at") if refurbished else _("Produced at"),
        "facility": None if facility.get("id") == UNKNOWN_FACILITY else facility,
        "facility_url": record_url,
        "country_label": _("Country of refurbishment") if refurbished else _("Country of production"),
        "country": None if country.get("countryCode") in (None, "XX") else (country.get("countryName") or country.get("countryCode")),
        "date": product.get("productionDate"),
    }

    identifiers = [row(_("Granularity"), {"model": _("Model"), "batch": _("Batch"), "item": _("Item")}.get(
        product.get("idGranularity"), product.get("idGranularity")))]
    if product.get("modelNumber"):
        identifiers.append(row(_("Model number"), product["modelNumber"]))
    if product.get("batchNumber"):
        identifiers.append(row(_("Batch number"), product["batchNumber"]))
    # ICT profile: refurbishment.itemNumberHint; current builder: characteristics.itemNumberHint
    hint = (c.get("refurbishment") or {}).get("itemNumberHint") or c.get("itemNumberHint")
    if product.get("itemNumber"):
        identifiers.append(row(_("Serial number"), product["itemNumber"]))
    elif hint:
        identifiers.append(row(_("Serial number (last characters)"), hint, "/itemNumberHint"))
    if is_ict and c.get("deviceClass"):
        identifiers.append(row(_("Device type"), DEVICE_CLASS.get(c["deviceClass"], c["deviceClass"])))

    if is_ict:
        sections = ict_sections(c, refurbisher_value(product, record_url) if refurbished else None)
        _attach_sources(sections, provenance_index(c))
    else:
        rows = legacy_rows(c)
        sections = [{"title": _("Device characteristics"), "icon": "bi-pc-display-horizontal", "rows": rows}] if rows else []

    sources = []
    if is_ict:
        for p in c.get("provenance") or []:
            if isinstance(p, dict) and p.get("path"):
                sources.append({"path": p["path"], "evidence": EVIDENCE.get(p.get("evidence"), p.get("evidence")),
                                "source": p.get("source"), "role": ROLES.get(p.get("contributorRole"), p.get("contributorRole")),
                                "assurance": ASSURANCE.get(p.get("assuranceLevel"), p.get("assuranceLevel")), "date": p.get("date")})

    for s in sections:
        s["rows"] = _normalise_rows(s["rows"])
    identifiers = _normalise_rows(identifiers)

    return {
        "is_ict": is_ict, "refurbished": refurbished,
        "profile": c.get("profile") if is_ict else None,
        "access_level": c.get("accessLevel") if is_ict else None,
        "summary": summary(c) if is_ict else [],
        "identifiers": identifiers, "categories": categories(product),
        "origin": origin, "parties": parties(product, record_url),
        "documents": documents(product), "previous_passport": previous_passport(product),
        "sections": sections, "claims": claims(product),
        "events": lifecycle_events(c) if is_ict else [], "sources": sources,
    }


# ---------------------------------------------------------------------------
# content negotiation and QR code for the public credential page

def belongs_to_issuer(user, owner_id):
    """True for a signed-in user of the institution whose DeviceHub issued the credential. Only they get the
    link back to the device and its serial number, which are not part of the (public) credential."""
    return bool(owner_id) and bool(getattr(user, "is_authenticated", False)) \
        and getattr(user, "institution_id", None) == owner_id


JSON_MEDIA_TYPES = ("application/vc", "application/vc+ld+json", "application/ld+json", "application/json")


def negotiated_json_type(accept):
    """Media type to answer with JSON when the Accept header prefers a JSON type over HTML, else None.
    Browsers send text/html first; JSON-LD processors send application/ld+json (optionally with a profile)."""
    best, best_q, html_q = None, -1.0, 0.0
    for i, part in enumerate((accept or "").split(",")):
        fields = [f.strip() for f in part.split(";")]
        media = fields[0].lower()
        q = 1.0
        for f in fields[1:]:
            if f.startswith("q="):
                try:
                    q = float(f[2:])
                except ValueError:
                    q = 0.0
        if media in ("text/html", "application/xhtml+xml"):
            html_q = max(html_q, q)
        elif media in JSON_MEDIA_TYPES and q > best_q:
            best, best_q = media, q
    return best if best and best_q > html_q else None


def qr_svg(url):
    """Inline SVG QR code for ``url`` (qrcode is already a DeviceHub dependency); None if unavailable."""
    if not url:
        return None
    try:
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
        svg = img.to_string(encoding="unicode")
    except Exception:
        return None
    return re.sub(r"^<\?xml[^>]*>\s*", "", svg)
