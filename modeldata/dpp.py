"""What the passport of a unit takes from ModelData: standard UNTP fields, so any viewer can read them.

* performanceClaim: declarations with a regulatory basis, each with the regulation or standard, the
  criterion, the value and a link to the public record as evidence: EPREL (EU energy label of phones and
  tablets: energy class, repairability, battery endurance, free fall, years of OS updates) and ENERGY STAR
  (typical energy consumption of computers). They are the manufacturer's declarations: the refurbisher
  reproduces them from an official source and does not vouch for them.
* relatedDocument: the EPREL record, repair and spare parts pages, the ENERGY STAR record and the
  endoflife.date page.
* characteristics.securityUpdatesUntil: end of security updates from endoflife.date (community data).
"""
import uuid

from modeldata.models import ModelData

NS = uuid.UUID("6f0c3c1e-2f7e-4b7e-9d2a-0e0e0e000001")  # same namespace as the ICT profile prototype
TOPIC = "https://vocabulary.uncefact.org/untp/ConformityTopic#"  # provisional codes
EVIDENCE_LINK = "https://test.uncefact.org/vocabulary/linkTypes/evidence"

EU_ENERGY_LABEL = {"type": ["Regulation"], "id": "http://data.europa.eu/eli/reg_del/2023/1669/oj",
                   "name": "Commission Delegated Regulation (EU) 2023/1669 (energy labelling of smartphones and tablets)"}
EU_ECODESIGN = {"type": ["Regulation"], "id": "http://data.europa.eu/eli/reg/2023/1670/oj",
                "name": "Commission Regulation (EU) 2023/1670 (ecodesign of smartphones and tablets)"}
ENERGY_STAR_9 = {"type": ["Standard"], "id": "https://www.energystar.gov/products/spec/computers_specification_version_9_0_pd",
                 "name": "ENERGY STAR Computers Version 9.0"}


def _claim(name, topic, reference, criterion, date, performance, evidence):
    c = {"type": ["Claim"], "id": f"urn:uuid:{uuid.uuid5(NS, name + '|' + evidence[0]['linkURL'])}", "name": name,
         "referenceCriteria": [criterion], "claimedPerformance": [performance], "evidence": evidence,
         "conformityTopic": [{"type": ["ConformityTopic"], "id": TOPIC + topic[0], "name": topic[1]}]}
    if date:
        c["claimDate"] = date
    c["referenceStandard" if reference["type"] == ["Standard"] else "referenceRegulation"] = [reference]
    return c


def _metric(code, name):
    return {"type": ["PerformanceMetric"], "id": f"urn:ereuse:metric:{code}", "name": name}


def _ymd(v):
    """EPREL dates come as [year, month, day]."""
    if isinstance(v, list) and len(v) >= 3 and all(isinstance(x, int) for x in v[:3]):
        return f"{v[0]:04d}-{v[1]:02d}-{v[2]:02d}"
    return None


def eprel_url(ep):
    return f"https://eprel.ec.europa.eu/screen/product/{ep.get('productGroup')}/{ep.get('eprelRegistrationNumber')}"


def eprel_claims(ep):
    n = ep.get("eprelRegistrationNumber")
    if not n:
        return []
    ev = [{"linkURL": eprel_url(ep), "linkName": f"EPREL {n}", "linkType": EVIDENCE_LINK}]
    date = _ymd(ep.get("publishedOnDate")) or _ymd(ep.get("firstPublicationDate"))
    crit = lambda annex, name: {"type": ["Criterion"], "id": f"{EU_ENERGY_LABEL['id']}#{annex}", "name": name}  # noqa: E731
    topic_energy, topic_repair = ("environment.energy", "Energy efficiency"), ("circularity.repairability", "Repairability")
    topic_durability = ("circularity.durability", "Durability")
    out = []
    if ep.get("energyClass"):
        out.append(_claim("EU energy efficiency class", topic_energy, EU_ENERGY_LABEL,
                          crit("anx_II", "Energy efficiency classes"), date,
                          {"metric": _metric("eu-energy-class", "EU energy efficiency class"),
                           "score": {"code": ep["energyClass"]}}, ev))
    if ep.get("repairabilityClass"):
        perf = {"metric": _metric("eu-repairability-index", "EU repairability index"),
                "score": {"code": ep["repairabilityClass"]}}
        try:
            perf["measure"] = {"value": float(ep["repairabilityIndex"]), "unit": "C62"}
        except (KeyError, TypeError, ValueError):
            pass
        out.append(_claim("EU repairability class", topic_repair, EU_ENERGY_LABEL,
                          crit("anx_IV", "Repairability index"), date, perf, ev))
    if isinstance(ep.get("batteryEnduranceInCycles"), int):
        # EPREL gives hundreds of cycles
        out.append(_claim("Battery endurance in cycles (EU label)", topic_durability, EU_ENERGY_LABEL,
                          crit("anx_II", "Battery endurance in cycles"), date,
                          {"metric": _metric("battery-endurance-cycles", "Battery endurance in cycles (to 80 %)"),
                           "measure": {"value": ep["batteryEnduranceInCycles"] * 100, "unit": "C62"}}, ev))
    if ep.get("repeatedFreeFallReliabilityClass"):
        out.append(_claim("Repeated free fall reliability class (EU label)", topic_durability, EU_ENERGY_LABEL,
                          crit("anx_II", "Repeated free fall reliability"), date,
                          {"metric": _metric("repeated-free-fall-class", "Repeated free fall reliability class"),
                           "score": {"code": ep["repeatedFreeFallReliabilityClass"]}}, ev))
    if isinstance(ep.get("minYearsSoftwareUpdates"), int):
        out.append(_claim("Minimum years of operating system updates", ("circularity.softwareSupport", "Software support"),
                          EU_ECODESIGN, {"type": ["Criterion"], "id": f"{EU_ECODESIGN['id']}#anx_II",
                                         "name": "Operating system updates (Annex II)"}, date,
                          {"metric": _metric("os-update-years", "Minimum years of OS updates after end of placement on the market"),
                           "measure": {"value": ep["minYearsSoftwareUpdates"], "unit": "ANN"}}, ev))
    return out


def energystar_claims(es):
    if es.get("tecKwh") is None or not es.get("url"):
        return []
    perf = {"metric": _metric("energystar-tec", "Typical Energy Consumption (TEC)"),
            "measure": {"value": es["tecKwh"], "unit": "KWH"}}
    return [_claim("Typical annual energy consumption (ENERGY STAR)", ("environment.energy", "Energy efficiency"),
                   ENERGY_STAR_9, {"type": ["Criterion"], "id": ENERGY_STAR_9["id"] + "#tec",
                                   "name": "Typical Energy Consumption (TEC) not above the maximum (ETEC_MAX)"
                                           + (f": {es['tecMaxKwh']:g} kWh" if es.get("tecMaxKwh") else "")},
                   es.get("certifiedDate"), perf, [{"linkURL": es["url"], "linkName": f"ENERGY STAR {es['id']}",
                                                     "linkType": EVIDENCE_LINK}])]


def documents(data):
    docs = []
    ep, es, eol = data.get("eprel") or {}, data.get("energystar") or {}, data.get("endoflife") or {}
    if ep.get("eprelRegistrationNumber"):
        docs.append({"linkURL": eprel_url(ep), "linkName": "EU energy label (EPREL)"})
    for key, name in (("webLinkRepairInstructions", "Repair instructions (manufacturer)"),
                      ("webLinkInfoSparePartsAvailability", "Spare parts (manufacturer)")):
        url = str(ep.get(key) or "").strip()
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url  # EPREL accepts URLs without scheme ('g.co/pixelrepair')
        if url:
            docs.append({"linkURL": url, "linkName": name})
    if es.get("url"):
        docs.append({"linkURL": es["url"], "linkName": "ENERGY STAR certification"})
    if eol.get("product"):
        docs.append({"linkURL": f"https://endoflife.date/{eol['product']}", "linkName": "Support periods (endoflife.date)"})
    return docs


def enrich(subject, manufacturer, model):
    """Add to a unit's passport what is known about its model. Returns the sources used."""
    data = ModelData.for_model(manufacturer or "", model or "")
    if not data:
        return []
    claims = eprel_claims(data.get("eprel") or {}) + energystar_claims(data.get("energystar") or {})
    if claims:
        subject["performanceClaim"] = (subject.get("performanceClaim") or []) + claims
    docs = documents(data)
    if docs:
        known = {d.get("linkURL") for d in subject.get("relatedDocument") or []}
        subject["relatedDocument"] = (subject.get("relatedDocument") or []) + [d for d in docs if d["linkURL"] not in known]
    security_end = (data.get("endoflife") or {}).get("securityEnd")
    if security_end:
        subject.setdefault("characteristics", {})["securityUpdatesUntil"] = security_end
    return sorted(data)
