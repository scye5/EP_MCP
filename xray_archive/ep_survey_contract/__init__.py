"""Shared standard-library VizieR survey queries and validated result mapping."""

import math
from xml.etree import ElementTree as ET

VIZIER = "https://vizier.cfa.harvard.edu/viz-bin/votable"
CATALOGS = {
    "rosat": (
        "J/A+A/588/A103/cat2rxs",
        ["2RXS", "RAJ2000", "DEJ2000", "CRate", "e_CRate", "Fluxp"],
    ),
    "pointed": (
        "IX/30/2rxp",
        [
            "2RXP",
            "RAJ2000",
            "DEJ2000",
            "Crate",
            "e_Crate",
            "ObsID",
            "Seq",
            "ExpTime",
            "LhMdet",
            "DetML",
            "SrcFlags",
            "SeqFlags",
        ],
    ),
    "erosita": (
        "J/A+A/682/A34/erass1-m",
        ["IAUName", "RA_ICRS", "DE_ICRS", "MLFlux1", "s_MLFlux1"],
    ),
}


class SurveyServiceError(ValueError):
    """VizieR reported a query error."""


def catalogue_params(
    survey: str, ra: float, dec: float, radius: float, limit: int
) -> dict[str, str | float | int]:
    table, columns = CATALOGS[survey]
    metadata = {
        "rosat": ["ExiML", "Seq", "ExpTime", "Gammap", "e_Gammap"],
        "erosita": ["DetLike0", "DetUId", "SkyTile"],
        "pointed": [],
    }[survey]
    return {
        "-source": table,
        "-c": f"{ra} {dec:+}",
        "-c.rs": radius,
        "-out": ",".join(columns + metadata),
        "-out.add": "_r",
        "-sort": "_r",
        "-out.max": limit + 1,
    }


def survey_rows(data: bytes, survey: str) -> tuple[list[dict[str, str | None]], bool]:
    """Validate the requested table, column units and VizieR's null conventions."""
    table_name, columns = CATALOGS[survey]
    root = ET.fromstring(
        data, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    )
    overflow = False
    for info in root.findall(".//{*}INFO"):
        value = info.get("value", "")
        if info.get("name", "").lower() == "error" or value.upper() == "ERROR":
            diagnostics = " ".join(str(x.get("value", "")) + " " + (x.text or "")
                                   for x in root.findall(".//{*}INFO")).lower()
            if "database is not currently reachable" in diagnostics or "postgres connect error" in diagnostics:
                raise SurveyServiceError("VizieR catalogue database unavailable")
            raise SurveyServiceError("VizieR service error")
        overflow |= value.upper() == "OVERFLOW"
    table = root.find(f".//{{*}}TABLE[@name='{table_name}']")
    if table is None:
        raise ValueError("missing requested VizieR table")
    fields = {f.get("name", ""): f for f in table.findall("{*}FIELD")}
    if (
        len(fields) != len(table.findall("{*}FIELD"))
        or not {"_r", *columns} <= fields.keys()
    ):
        raise ValueError("unexpected VizieR columns")
    units = {
        columns[1]: "deg",
        columns[2]: "deg",
        "CRate": "ct/s",
        "e_CRate": "ct/s",
        "Crate": "ct/s",
        "e_Crate": "ct/s",
        "ExpTime": "s",
        "Fluxp": "mW.m**-2",
        "MLFlux1": "mW.m**-2",
        "s_MLFlux1": "mW.m**-2",
    }
    for key, unit in units.items():
        if key in fields and fields[key].get("unit") != unit:
            raise ValueError(f"unexpected {key} unit")
    for key in ("Gammap", "e_Gammap"):
        if key in fields and fields[key].get("unit") not in (None, "", "1"):
            raise ValueError(f"unexpected {key} unit")
    for key in columns[1:3]:
        coordinate_system = next(
            (
                node
                for node in root.iterfind(".//{*}COOSYS")
                if node.get("ID") == fields[key].get("ref")
            ),
            None,
        )
        expected = "eq_FK5" if survey != "erosita" else "ICRS"
        if coordinate_system is None or coordinate_system.get("system") != expected:
            raise ValueError(f"unexpected coordinate frame for {key}")
        if survey != "erosita" and coordinate_system.get("equinox") != "J2000":
            raise ValueError("unexpected 2RXS equinox")
    # ASU returns _r in the radius unit when FIELD has no explicit unit.
    separation_factor = {None: 1.0, "arcsec": 1.0, "arcmin": 60.0, "deg": 3600.0}.get(
        fields["_r"].get("unit")
    )
    if separation_factor is None:
        raise ValueError("unexpected separation unit")
    body = table.find("{*}DATA/{*}TABLEDATA")
    if body is None and table.find("{*}DATA") is not None:
        raise ValueError("unsupported VOTable serialization")
    if body is None and not any(
        "EMPTY result, no DATA part" in (comment.text or "")
        for comment in table
        if comment.tag is ET.Comment  # type: ignore[comparison-overlap]  # ElementTree uses a callable tag for comments.
    ):
        raise ValueError("missing catalogue data or empty-result marker")
    nulls = {key: f.find("{*}VALUES") for key, f in fields.items()}
    rows = []
    for tr in [] if body is None else body.findall("{*}TR"):
        row: dict[str, str | None] = {}
        for key, cell in zip(fields, tr.findall("{*}TD"), strict=True):
            text = (cell.text or "").strip()
            null = nulls[key]
            row[key] = (
                None
                if not text or (null is not None and text == null.get("null"))
                else text
            )
        for key in {"_r", *units, "LhMdet", "ExiML", "Gammap", "e_Gammap"} & row.keys():
            raw = row[key]
            if raw is not None and not math.isfinite(float(raw)):
                raise ValueError(f"non-finite {key}")
        if any(row[key] is None for key in ["_r", *columns[:3]]):
            raise ValueError("missing source identifier or position")
        separation = float(row["_r"] or "") * separation_factor
        row["_r"] = str(separation)
        if not (
            0 <= float(row[columns[1]] or "") < 360
            and -90 <= float(row[columns[2]] or "") <= 90
            and 0 <= separation <= 648000
        ):
            raise ValueError("invalid catalogue position or separation")
        rows.append(row)
    count = root.find(".//{*}INFO[@name='matches']")
    if count is not None and int(count.get("value", "")) > len(rows):
        overflow = True
    return rows, overflow


ERODAT = "https://erosita.mpe.mpg.de/erodat/"
DR1_BANDS = {
    "021": (0.2, 0.6),
    "022": (0.6, 2.3),
    "023": (2.3, 5.0),
    "024": (0.2, 2.3),
    "02e": (0.2, 5.0),
}
