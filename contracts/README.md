# EP contract discovery

The  [Swagger UI](https://ep.bao.ac.cn/ep/openapi/swagger) and its relative [openapi.json](https://ep.bao.ac.cn/ep/openapi/openapi.json) both returned HTTP 200 on unauthenticated GET. The earlier 404 applied to the misspelled openai path. The byte-preserved [snapshot](ep-openapi.json) identifies TDIC API 0.1.0, OpenAPI 3.1.0, SHA-256 `06d9d7ed43f6666aa673599d74ac26c2cce50fbf7dc6b9a93d4593ab9096ee8b`.

### Candidate operations and fields

The documented GET `/ep/data_center/api/wxt_source_candidates_by_time` (operation `notebook_wxt_so_by_time`) requires WXT_ACCESS or TA_TOOLS and API eligibility for token access. Supply explicit start/end timestamps for a strict open interval of at most three days. Optional cone coordinates and radius use degrees. The unpaginated array contains latest available telemetry detection versions per observation/detector in the interval, for WXT/SY01. HTTP 200 may also carry an authentication error object. A 403 may return HTML.

In NotebookQuickToolSO, id identifies an individual detection, source_id its current source association, and obs_id preserves leading zeros. RA/Dec are rounded degrees and pos_err is rounded arcseconds with unspecified confidence. obs_time is observation start without offset. exp_time is exposure in seconds. Flux is a nullable formatted string with unresolved units, band, absorption and statistic. Classification and tags describe review context. Preserve the processing version and original representations.

The legacy GET operations under /ep/api/datacenter named wxt_source_candidate_list and transient_candidate_list do not apply public-release filtering. The latter selects detections by upstream triage rules. Neither supplies a public alert catalogue. No candidate data requests were made. A permitted WXT detection lookup by ID, public release policy, sample and scientific definitions remain open.

## Maintainer handoff and acceptance checklist

- Confirm the authorized candidate interface, public redistribution terms and a permitted redacted processed-candidate sample.
- Validate documented behavior against an authorized sample. Confirm which records may be exposed publicly.
- Map each field to a source locator. Confirm identifier stability, coordinate frame and epoch, error shape and confidence, statistical/systematic components, event time scale, duration and processed light-curve availability.
- Confirm flux units, energy band, peak/average/integrated statistic, absorption, spectral model, uncertainty convention, upper-limit and missing-value encoding.
- Have the maintainer review field meanings and resolve conflicts. Save the authorized contract and redacted samples separately from synthetic fixtures before starting M1.

The field descriptions above record what the serializer documents. The maintainer has since confirmed the native coordinate, time and flux conventions and approved provisional WXT defaults. Use the [M0 data contract](../docs/EP_DATA_CONTRACT.md) when interpreting those values.
