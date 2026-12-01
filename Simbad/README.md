# SIMBAD TAP verification

On 2026-11-30 UTC, two anonymous GET requests to the IDIA mirror returned HTTP 200 with `application/json;charset=UTF-8`. The files in `fixtures/` preserve the response bodies verbatim. The collection date identifies the capture, and the database release is unknown. Both Harvard hostnames timed out after 20 seconds from the test environment. CDS lists IDIA and Harvard as alternative services. The TAP service index links to the synchronous query resource, table descriptions and capability declaration. [CDS service notice](https://simbad.cds.unistra.fr/) · [SIMBAD TAP service index](https://simbad.cfa.harvard.edu/simbad/sim-tap/)

Requests used `https://simbad.idia.ac.za/simbad/sim-tap/sync` with `REQUEST=doQuery`, `LANG=ADQL`, `FORMAT=json`, `MAXREC=1` and the following URL-encoded `QUERY` value.

```sql
SELECT TOP 1 b.main_id, b.ra, b.dec, b.otype, b.coo_bibcode FROM basic AS b JOIN ident AS i ON b.oid=i.oidref WHERE i.id='HD 283750'
```

| Fixture | Exact identifier in WHERE clause | Result |
| --- | --- | --- |
| [hd283750.json](fixtures/hd283750.json) | HD 283750 | One catalogue row with SIMBAD type BY* and a coordinate reference bibcode |
| [empty.json](fixtures/empty.json) | EP-MCP fixture nonexistent identifier | Successful response with the same column metadata and an empty data array |

The populated response labels both coordinates in degrees, in ICRS at epoch J2000. The bibcode belongs to the coordinates. The row cap allows a lookup to confirm a hit but cannot establish uniqueness. The empty result means only that the exact identifier lookup returned zero rows. Cone searches, photometry, overflow and error responses described in the inventory were outside this live check.

## Bounded cone search

On 2026-11-30 UTC the same IDIA sync endpoint returned HTTP 200 with `application/json;charset=UTF-8` for the following anonymous GET query. Request parameters were `REQUEST=doQuery`, `LANG=ADQL`, `FORMAT=json` and `MAXREC=10`. The client limited the response to 100,000 bytes and 45 seconds. An earlier request with `ORDER BY oid` timed out after 30 seconds.

```sql
SELECT TOP 10 oid, main_id, ra, dec, otype, coo_bibcode FROM basic
WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 69.226, 27.135, 0.0833)) = 1
```

The [raw response](fixtures/cone_hd283750.json) contains six distinct object IDs, below the ten-row cap. An independent great-circle calculation from the returned coordinates placed all six between 1.3450 and 3.7626 arcmin of the center, within the 4.998 arcmin radius. HD 283750 and HD 283750b share catalogue coordinates but have separate IDs. The inventory reported eight rows on the CfA mirror on 2026-11-22. The cause of the difference is unverified.

## Adapter request replay — 2026-12-01 UTC

The opt-in integration test sent three anonymous GET requests to IDIA through SimbadProvider with limit 10, timeout 30 seconds and zero retries. The adapter requested TOP 11 and MAXREC 11 to detect overflow. The [request manifest](fixtures/2026-12-01/requests.json) records each encoded URL, capture time and SHA-256. Response files in the same directory contain the exact bytes received. The archive release is unknown.

| Query | Captured outcome |
|---|---|
| Exact HD 283750 identifier | One row, OID 717335, spectral type K2.5Ve |
| Five-arcsecond ICRS cone at the returned position | Two distinct OIDs, 717335 and 3714219, sharing the central coordinates |
| Exact invented identifier | Valid metadata and zero rows, coverage unknown |

The offline replay compares the endpoint and every decoded TAP parameter, including the complete ADQL, before returning each fixture at the HTTP boundary. The earlier five- and six-column discovery captures remain useful as negative controls for the current ten- and eleven-column requests. Tests also cover malformed metadata, inconsistent frame, missing coordinates and aliases, out-of-cone rows, transport failures and byte limits.
