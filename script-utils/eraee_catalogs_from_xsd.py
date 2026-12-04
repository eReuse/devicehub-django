#!/usr/bin/env python3
"""Extract the e-RAEE catalogs from the XSD schemas published by MITECO.

The e-RAEE SOAP service publishes its schemas next to the WSDL:

    https://servicio.mapa.gob.es/raee-service/soap-raee/soapRaee.wsdl
    https://servicio.mapa.gob.es/raee-service/soap-raee/common.xsd
    https://servicio.mapa.gob.es/raee-service/soap-raee/wasteSupport.xsd

Every catalog the service accepts (provinces, municipalities, LER-RAEE codes,
reused products...) is an ``xs:enumeration`` there, which is a better source
than the annexes of the integration manual (the municipalities are only in
the XSD). Download the two .xsd files and run:

    python3 script-utils/eraee_catalogs_from_xsd.py <dir-with-xsd> eraee/catalogs

It writes one CSV per catalog (code,label,parent_code,use) that
``manage.py load_eraee_catalogs`` loads. Standard library only.
"""

import csv
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

XS = '{http://www.w3.org/2001/XMLSchema}'

# catalog name in DeviceHub -> (xsd file, simpleType name)
CATALOGS = {
    'ccaa': ('common.xsd', 'CAType'),
    'province': ('common.xsd', 'provinceType'),
    'municipality': ('common.xsd', 'municipalityType'),
    'registration_type': ('wasteSupport.xsd', 'authorizationCodeType'),
    'center_type': ('common.xsd', 'senderRAEEType'),
    'operation': ('wasteSupport.xsd', 'operationProcessCodeType'),
    'ler_raee': ('wasteSupport.xsd', 'extendedLERType'),
    'device_type': ('common.xsd', 'deviceRAEEType'),
    'treatment_group': ('common.xsd', 'treatmentGroupRAEEType'),
    'reuse_product': ('common.xsd', 'productRAEEType'),
    'depositor_type': ('common.xsd', 'depositaryRAEEType'),
    'brand': ('common.xsd', 'brand'),
}


def enumerations(root, type_name):
    for st in root.iter(XS + 'simpleType'):
        if st.get('name') != type_name:
            continue
        for e in st.findall(f'{XS}restriction/{XS}enumeration'):
            doc = e.find(f'{XS}annotation/{XS}documentation')
            label = ' '.join((doc.text or '').split()) if doc is not None else ''
            yield e.get('value'), label
        return
    raise SystemExit(f'type {type_name} not found')


def use_of(catalog, code, label):
    """Household (D) or professional (P) use, where the catalog implies one."""
    if catalog == 'ler_raee':
        # LER chapter 20 is municipal (household) waste, chapter 16 is not.
        return {'20': 'D', '16': 'P'}.get(code[:2], '')
    if catalog == 'reuse_product':
        if re.search(r'\(dom[eé]stico\)', label, re.I):
            return 'D'
        if re.search(r'\(profesional\)', label, re.I):
            return 'P'
    return ''


def parent_of(catalog, code):
    # INE municipality codes start with the province code.
    return code[:2] if catalog == 'municipality' else ''


def main(src, dst):
    src, dst = Path(src), Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    roots = {}
    for catalog, (xsd, type_name) in CATALOGS.items():
        if xsd not in roots:
            roots[xsd] = ET.parse(src / xsd).getroot()
        rows = sorted(
            {code: label for code, label in enumerations(roots[xsd], type_name)}.items()
        )
        with open(dst / f'{catalog}.csv', 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['code', 'label', 'parent_code', 'use'])
            for code, label in rows:
                w.writerow([code, label, parent_of(catalog, code), use_of(catalog, code, label)])
        print(f'{catalog:18} {len(rows):5}  {xsd}:{type_name}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
