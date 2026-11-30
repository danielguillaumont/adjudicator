"""Write the IDs-only catalogs: CIS Microsoft 365, ISO/IEC 27001:2022 Annex A, SOC 2.

These frameworks are licensed, so Adjudicator ships only their reference IDs
and short neutral titles written for this project. No text from the
standards is included (text_included: false). Owners can attach their own
licensed text locally with `adj catalog import-text`.

    python scripts/catalogs/write_id_only_catalogs.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "catalogs"
CIS_IDS = Path(__file__).with_name("cis-m365-ids.json")
CIS_SECTIONS = {
    "1": "Microsoft 365 admin center",
    "2": "Microsoft Defender",
    "3": "Microsoft Purview",
    "4": "Microsoft Intune",
    "5": "Microsoft Entra",
    "6": "Exchange Online",
    "7": "SharePoint and OneDrive",
    "8": "Microsoft Teams",
    "9": "Microsoft Fabric",
}

Group = dict[str, list[tuple[str, str]]]

ISO: Group = {
    "Organizational controls": [
        ("5.1", "Security policies"),
        ("5.2", "Security roles"),
        ("5.3", "Separating duties"),
        ("5.4", "Management duties"),
        ("5.5", "Authority contacts"),
        ("5.6", "Interest group contacts"),
        ("5.7", "Threat intelligence"),
        ("5.8", "Security in projects"),
        ("5.9", "Asset inventory"),
        ("5.10", "Acceptable use"),
        ("5.11", "Returning assets"),
        ("5.12", "Classifying information"),
        ("5.13", "Labelling information"),
        ("5.14", "Transferring information"),
        ("5.15", "Access control"),
        ("5.16", "Identity lifecycle"),
        ("5.17", "Authentication secrets"),
        ("5.18", "Access rights"),
        ("5.19", "Supplier security"),
        ("5.20", "Security in supplier contracts"),
        ("5.21", "ICT supply chain"),
        ("5.22", "Supplier monitoring"),
        ("5.23", "Cloud service security"),
        ("5.24", "Incident planning"),
        ("5.25", "Assessing security events"),
        ("5.26", "Incident response"),
        ("5.27", "Learning from incidents"),
        ("5.28", "Evidence collection"),
        ("5.29", "Security during disruption"),
        ("5.30", "ICT continuity readiness"),
        ("5.31", "Legal and contractual obligations"),
        ("5.32", "Intellectual property"),
        ("5.33", "Protecting records"),
        ("5.34", "Privacy and personal data"),
        ("5.35", "Independent security review"),
        ("5.36", "Policy compliance"),
        ("5.37", "Documented procedures"),
    ],
    "People controls": [
        ("6.1", "Background checks"),
        ("6.2", "Employment terms"),
        ("6.3", "Security awareness"),
        ("6.4", "Disciplinary process"),
        ("6.5", "Duties after leaving"),
        ("6.6", "Confidentiality agreements"),
        ("6.7", "Remote work"),
        ("6.8", "Reporting security events"),
    ],
    "Physical controls": [
        ("7.1", "Physical perimeters"),
        ("7.2", "Physical entry"),
        ("7.3", "Securing rooms and offices"),
        ("7.4", "Physical monitoring"),
        ("7.5", "Environmental threats"),
        ("7.6", "Work in secure areas"),
        ("7.7", "Clear desk and screen"),
        ("7.8", "Equipment placement"),
        ("7.9", "Off-site assets"),
        ("7.10", "Storage media"),
        ("7.11", "Supporting utilities"),
        ("7.12", "Cabling"),
        ("7.13", "Equipment maintenance"),
        ("7.14", "Disposal and reuse of equipment"),
    ],
    "Technological controls": [
        ("8.1", "Endpoint devices"),
        ("8.2", "Privileged access"),
        ("8.3", "Restricting information access"),
        ("8.4", "Source code access"),
        ("8.5", "Secure sign-in"),
        ("8.6", "Capacity"),
        ("8.7", "Malware protection"),
        ("8.8", "Vulnerability management"),
        ("8.9", "Configuration management"),
        ("8.10", "Deleting information"),
        ("8.11", "Data masking"),
        ("8.12", "Data leakage prevention"),
        ("8.13", "Backups"),
        ("8.14", "Redundancy"),
        ("8.15", "Logging"),
        ("8.16", "Monitoring"),
        ("8.17", "Clock synchronisation"),
        ("8.18", "Privileged utilities"),
        ("8.19", "Installing software on live systems"),
        ("8.20", "Network security"),
        ("8.21", "Network service security"),
        ("8.22", "Network segregation"),
        ("8.23", "Web filtering"),
        ("8.24", "Cryptography"),
        ("8.25", "Secure development lifecycle"),
        ("8.26", "Application security requirements"),
        ("8.27", "Secure architecture"),
        ("8.28", "Secure coding"),
        ("8.29", "Security testing"),
        ("8.30", "Outsourced development"),
        ("8.31", "Separate environments"),
        ("8.32", "Change management"),
        ("8.33", "Test data"),
        ("8.34", "Systems under audit"),
    ],
}

SOC2: Group = {
    "Control environment (CC1)": [
        ("CC1.1", "Integrity and ethics"),
        ("CC1.2", "Board oversight"),
        ("CC1.3", "Structure and authority"),
        ("CC1.4", "Competent people"),
        ("CC1.5", "Accountability"),
    ],
    "Communication and information (CC2)": [
        ("CC2.1", "Quality information"),
        ("CC2.2", "Internal communication"),
        ("CC2.3", "External communication"),
    ],
    "Risk assessment (CC3)": [
        ("CC3.1", "Clear objectives"),
        ("CC3.2", "Identifying risks"),
        ("CC3.3", "Fraud risk"),
        ("CC3.4", "Significant changes"),
    ],
    "Monitoring (CC4)": [
        ("CC4.1", "Ongoing evaluations"),
        ("CC4.2", "Reporting deficiencies"),
    ],
    "Control activities (CC5)": [
        ("CC5.1", "Choosing control activities"),
        ("CC5.2", "Technology controls"),
        ("CC5.3", "Policies and procedures"),
    ],
    "Logical and physical access (CC6)": [
        ("CC6.1", "Logical access security"),
        ("CC6.2", "Granting and removing user access"),
        ("CC6.3", "Role-based access changes"),
        ("CC6.4", "Physical access"),
        ("CC6.5", "Disposing of assets"),
        ("CC6.6", "External threats"),
        ("CC6.7", "Data in transit"),
        ("CC6.8", "Unauthorised software"),
    ],
    "System operations (CC7)": [
        ("CC7.1", "Detecting configuration changes"),
        ("CC7.2", "Monitoring for anomalies"),
        ("CC7.3", "Evaluating security events"),
        ("CC7.4", "Incident response"),
        ("CC7.5", "Incident recovery"),
    ],
    "Change management (CC8)": [
        ("CC8.1", "Managing changes"),
    ],
    "Risk mitigation (CC9)": [
        ("CC9.1", "Business disruption risk"),
        ("CC9.2", "Vendor risk"),
    ],
    "Availability (A1)": [
        ("A1.1", "Capacity planning"),
        ("A1.2", "Environmental protection and backups"),
        ("A1.3", "Recovery testing"),
    ],
    "Confidentiality (C1)": [
        ("C1.1", "Identifying confidential information"),
        ("C1.2", "Disposing of confidential information"),
    ],
    "Processing integrity (PI1)": [
        ("PI1.1", "Processing definitions"),
        ("PI1.2", "Input controls"),
        ("PI1.3", "Processing controls"),
        ("PI1.4", "Output controls"),
        ("PI1.5", "Stored data controls"),
    ],
    "Privacy (P1 to P8)": [
        ("P1.1", "Privacy notice"),
        ("P2.1", "Choice and consent"),
        ("P3.1", "Collection limits"),
        ("P3.2", "Explicit consent"),
        ("P4.1", "Use limits"),
        ("P4.2", "Retention"),
        ("P4.3", "Disposal"),
        ("P5.1", "Subject access"),
        ("P5.2", "Correction"),
        ("P6.1", "Disclosure to third parties"),
        ("P6.2", "Disclosure records"),
        ("P6.3", "Unauthorised disclosure records"),
        ("P6.4", "Third-party commitments"),
        ("P6.5", "Third-party breach notice"),
        ("P6.6", "Breach notification"),
        ("P6.7", "Disclosure accounting"),
        ("P7.1", "Data quality"),
        ("P8.1", "Privacy complaints"),
    ],
}

NOTE = [
    "IDs and short neutral titles only, written for Adjudicator. No text from the",
    "standard is included. Attach your own licensed copy locally with",
    "`adj catalog import-text` (never committed, never exported unless you opt in).",
    "Generated by scripts/catalogs/write_id_only_catalogs.py; do not edit by hand.",
]


def q(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def cis_groups() -> tuple[str, Group]:
    data = json.loads(CIS_IDS.read_text(encoding="utf-8"))
    groups: Group = {}
    for ref, title in data["controls"]:
        section = ref.split(".")[0]
        groups.setdefault(f"{section}. {CIS_SECTIONS[section]}", []).append((ref, title))
    return str(data["version"]), groups


def write(
    path: Path,
    header: list[str],
    meta: dict[str, str],
    groups: Group,
    extra: tuple[str, ...] = (),
) -> int:
    out = [f"# {line}" for line in header]
    out.append("schema: adjudicator.catalog/v1")
    out.extend(f"{key}: {q(value)}" for key, value in meta.items())
    out.append("text_included: false")
    out.extend(extra)
    out.append("controls:")
    count = 0
    for family, controls in groups.items():
        for ref, title in controls:
            out.append(f"  - ref: {q(ref)}")
            out.append(f"    family: {q(family)}")
            out.append(f"    title: {q(title)}")
            count += 1
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    return count


def main() -> int:
    OUT.mkdir(exist_ok=True)
    iso = write(
        OUT / "iso-27001-2022.yaml",
        ["ISO/IEC 27001:2022 Annex A control IDs.", *NOTE],
        {
            "key": "iso-27001-2022",
            "name": "ISO/IEC 27001:2022 Annex A",
            "version": "2022",
            "licence": "Copyright ISO/IEC. IDs and neutral titles only; text not included.",
            "source": "https://www.iso.org/standard/27001",
        },
        ISO,
    )
    soc2 = write(
        OUT / "soc2-tsc-2017.yaml",
        ["AICPA 2017 Trust Services Criteria (2022 points of focus) IDs.", *NOTE],
        {
            "key": "soc2-tsc-2017",
            "name": "SOC 2 Trust Services Criteria",
            "version": "2017 (2022 points of focus)",
            "licence": "Copyright AICPA. IDs and neutral titles only; text not included.",
            "source": "https://www.aicpa-cima.com/topic/audit-assurance/audit-and-assurance-greater-than-soc-2",
        },
        SOC2,
    )
    cis_version, cis = cis_groups()
    cis_count = write(
        OUT / "cis-m365.yaml",
        [
            "CIS Microsoft 365 Foundations Benchmark recommendation IDs, limited to the",
            "recommendations Maester (MIT) has tests for; see scripts/catalogs/cis-m365-ids.json.",
            *NOTE,
        ],
        {
            "key": "cis-m365",
            "name": "CIS Microsoft 365 Foundations Benchmark",
            "version": cis_version,
            "licence": (
                "Copyright Center for Internet Security. "
                "IDs and neutral titles only; text not included."
            ),
            "source": "https://www.cisecurity.org/benchmark/microsoft_365",
        },
        cis,
        extra=(f"auto_map_prefix: {q('maester:CIS.M365.')}",),
    )
    print(f"Wrote {cis_count} CIS, {iso} ISO/IEC 27001 controls and {soc2} SOC 2 criteria.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
