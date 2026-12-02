# GCN historical retrieval audit

On 2026-12-02 we tested the union of the modern notice directory and Classic archive tables. Each index GET requested bytes 0–65535, with an eight-second deadline and a 65536-byte ceiling. Individual linked text files had the same limits. NASA often returned HTTP 200 and ignored Range. A 65536-byte prefix is conservatively marked partial. Only complete record samples with identifiable payloads establish exact-record retrieval. No date-window search, pagination or exhaustive topic history was established.

The table lists the distinct type labels actually recovered in each sample. Every unlisted subtype or revision, including LVK retraction, has unverified coverage. The SNEWS and Super-K examples were tests. A missing record or truncated index yields unknown coverage.

| Archive | Index bytes read | Sample outcome |
|---|---:|---|
| [Konus](https://gcn.gsfc.nasa.gov/konus_grbs.html) | 65,536 (partial) | Processed Konus light curve only ([sample](https://gcn.gsfc.nasa.gov/notices_k/gen/konus_20261129.76388)) |
| [BeppoSAX](https://gcn.gsfc.nasa.gov/sax_grbs.html) | 22,099 | Historical observation rows only |
| [INTEGRAL GRB](https://gcn.gsfc.nasa.gov/integral_grbs.html) | 65,536 (partial) | INTEGRAL Weak ([sample](https://gcn.gsfc.nasa.gov/other/11076.integral)) |
| [NEAR](https://gcn.gsfc.nasa.gov/near_grbs.html) | 7,075 | Processed light curve only ([sample](https://gcn.gsfc.nasa.gov/notices_n/010208_51496.365_n.txt)) |
| [INTEGRAL SPI-ACS](https://gcn.gsfc.nasa.gov/integral_spiacs.html) | 65,536 (partial) | INTEGRAL SPI ACS Trigger ([sample](https://gcn.gsfc.nasa.gov/other/11073.integral_spiacs)) |
| [ALEXIS](https://gcn.gsfc.nasa.gov/alexis_trans.html) | 36,264 | Inline initial and final localization rows only |
| [Swift GRB](https://gcn.gsfc.nasa.gov/swift_grbs.html) | 65,536 (partial) | Swift-BAT GRB Lightcurve, Swift-BAT GRB Position, Swift-BAT Scaled Map, Swift-FOM Will_Observe, Swift-S/C Will_Slew, Swift-UVOT Image, Swift-UVOT Nack-Position, Swift-UVOT Source List, Swift-XRT Image, Swift-XRT Lightcurve, Swift-XRT Position, Swift-XRT Position UPDATE, Swift-XRT Single-Pixel-Event-Report, Swift-XRT Spectrum ([sample](https://gcn.gsfc.nasa.gov/other/1519536.swift)) |
| [HETE](https://gcn.gsfc.nasa.gov/hete_grbs.html) | 65,536 (partial) | HETE S/C_Alert ([sample](https://gcn.gsfc.nasa.gov/other/4064.hete)) |
| [Swift ground analysis](https://gcn.gsfc.nasa.gov/swift_gnd_ana.html) | 65,536 (partial) | Swift-BAT GRB Lightcurve, Swift-BAT GRB Position, Swift-BAT Scaled Map, Swift-FOM Will_Observe, Swift-S/C Will_Slew, Swift-UVOT Image, Swift-UVOT Source List, Swift-XRT Lightcurve, Swift-XRT Nack-Position, Swift-XRT Spectrum ([sample](https://gcn.gsfc.nasa.gov/other/1209644.swift)) |
| [MILAGRO](https://gcn.gsfc.nasa.gov/milagro_trans.html) | 65,536 (partial) | Short ([sample](https://gcn.gsfc.nasa.gov/other/151.milagro)) |
| [Swift BAT sub-subthreshold](https://gcn.gsfc.nasa.gov/swift_sub_sub_archive.html) | 65,536 (partial) | Daily file exceeded cap. No complete daily result ([sample](https://gcn.gsfc.nasa.gov/sub_sub_archive/sub_sub_260916.txt)) |
| [RXTE](https://gcn.gsfc.nasa.gov/rxte_grbs.html) | 57,819 | RXTE-PCA ([sample](https://gcn.gsfc.nasa.gov/other/8086.rxte)) |
| [Swift BAT monitor](https://gcn.gsfc.nasa.gov/bat_mon_alerts.html) | 65,536 (partial) | Swift-BAT Monitor Alert ([sample](https://gcn.gsfc.nasa.gov/alerts_s/GX_1%2B4)) |
| [Suzaku WAM](https://gcn.gsfc.nasa.gov/suzaku_wam.html) | 65,536 (partial) | Suzaku lightcurve notice identified by TITLE ([sample](https://gcn.gsfc.nasa.gov/other/1716533935.suzaku)) |
| [SuperAGILE](https://gcn.gsfc.nasa.gov/agile_grbs.html) | 8,092 | SuperAGILE GRB Ground Position ([sample](https://gcn.gsfc.nasa.gov/other/100.agile)) |
| [AGILE MCAL](https://gcn.gsfc.nasa.gov/agile_mcal.html) | 35,583 | AGILE MCAL TRIGGER ([sample](https://gcn.gsfc.nasa.gov/other/627274999.agile)) |
| [Fermi GRB](https://gcn.gsfc.nasa.gov/fermi_grbs.html) | 65,536 (partial) | Fermi-GBM Alert, Fermi-GBM Final Position, Fermi-GBM Flight Position, Fermi-GBM Ground Position ([sample](https://gcn.gsfc.nasa.gov/other/817786812.fermi)) |
| [Fermi GBM subthreshold](https://gcn.gsfc.nasa.gov/fermi_gbm_subthresh_archive.html) | 65,536 (partial) | Fermi-GBM SubThreshold ([sample](https://gcn.gsfc.nasa.gov/notices_gbm_sub/804952743.fermi)) |
| [Fermi LAT monitor/transient](https://gcn.gsfc.nasa.gov/fermi_lat_mon_trans.html) | 65,536 (partial) | Fermi-LAT Monitor ([sample](https://gcn.gsfc.nasa.gov/other/1745247231_fermi.txt)) |
| [MAXI](https://gcn.gsfc.nasa.gov/maxi_grbs.html) | 65,536 (partial) | MAXI Known Source Position ([sample](https://gcn.gsfc.nasa.gov/other/1363487956.maxi)) |
| [MOA](https://gcn.gsfc.nasa.gov/moa_events.html) | 65,536 (partial) | MOA Lensing Event ([sample](https://gcn.gsfc.nasa.gov/other/moa/202100211_moa.txt)) |
| [SNEWS](https://gcn.gsfc.nasa.gov/snews_trans.html) | 65,536 (partial) | TEST COINCIDENCE ([sample](https://gcn.gsfc.nasa.gov/other/1000575.snews)) |
| [Super-K SN](https://gcn.gsfc.nasa.gov/sk_sn_events.html) | 39,736 | SK_SN  TEST ([sample](https://gcn.gsfc.nasa.gov/other/10093.sk_sn)) |
| [CALET](https://gcn.gsfc.nasa.gov/calet_triggers.html) | 65,536 (partial) | CALET GBM Flight Lightcurve ([sample](https://gcn.gsfc.nasa.gov/other/1480106521.calet)) |
| [IceCube tracks](https://gcn.gsfc.nasa.gov/amon_icecube_gold_bronze_events.html) | 65,536 (partial) | ICECUBE Astrotrack Bronze ([sample](https://gcn.gsfc.nasa.gov/notices_amon_g_b/143213_36103697.amon)), ICECUBE Astrotrack Gold ([sample](https://gcn.gsfc.nasa.gov/notices_amon_g_b/143479_9218586.amon)) |
| [IceCube EHE](https://gcn.gsfc.nasa.gov/amon_ehe_events.html) | 9,584 | AMON ICECUBE EHE ([sample](https://gcn.gsfc.nasa.gov/notices_amon/42419327_132508.amon)) |
| [HAWC](https://gcn.gsfc.nasa.gov/amon_hawc_events.html) | 20,362 | HAWC Burst Monitor ([sample](https://gcn.gsfc.nasa.gov/notices_amon_hawc/10011394_3758.amon)) |
| [IceCube HESE](https://gcn.gsfc.nasa.gov/amon_hese_events.html) | 15,892 | AMON ICECUBE HESE ([sample](https://gcn.gsfc.nasa.gov/notices_amon/41485283_132628.amon)) |
| [IceCube–HAWC](https://gcn.gsfc.nasa.gov/amon_nu_em_coinc_events.html) | 20,660 | AMON Neutrino-EM Coincidence ([sample](https://gcn.gsfc.nasa.gov/notices_amon_nu_em/0_195643.amon)) |
| [IceCube cascades](https://gcn.gsfc.nasa.gov/amon_icecube_cascade_events.html) | 42,019 | ICECUBE Cascade ([sample](https://gcn.gsfc.nasa.gov/notices_amon_icecube_cascade/141344_29341777.amon)) |
| [LVK](https://gcn.gsfc.nasa.gov/lvc_events.html) | 65,536 (partial) | LVC Initial Skymap, LVC Preliminary, LVC Update Skymap ([sample](https://gcn.gsfc.nasa.gov/notices_l/S251117dq.lvc)) |
| [GECAM](https://gcn.gsfc.nasa.gov/gecam_events.html) | 65,536 (partial) | GECAM_FLT ([sample](https://gcn.gsfc.nasa.gov/other/410.gecam)) |
| [Counterpart](https://gcn.gsfc.nasa.gov/counterpart_tbl.html) | 65,536 (partial) | Other ([sample](https://gcn.gsfc.nasa.gov/other/21890.counterpart)) |
| [Coincidence](https://gcn.gsfc.nasa.gov/coincidence_events.html) | 65,536 (partial) | Coincidence notices inline in truncated index |
| [IPN light curves](https://gcn.gsfc.nasa.gov/ipn/gcn_ipn_raw.html) | 65,536 (partial) | Processed Konus light curve only ([sample](https://gcn.gsfc.nasa.gov/notices_k/gen/konus_20261113.71156)) |
| [IPN positions](https://gcn.gsfc.nasa.gov/ipn/gcn_ipn_pos.html) | 29,131 | Tabulated positions only |
| [IPN segments](https://gcn.gsfc.nasa.gov/ipn/gcn_ipn.html) | 2,559 | Updated (based on the BATSE-LOCBURST location) ([sample](https://gcn.gsfc.nasa.gov/ipn/8111.ipn)) |
| [CGRO BATSE](https://gcn.gsfc.nasa.gov/batse_grbs.html) | 65,536 (partial) | MAXBC, Original ([sample](https://gcn.gsfc.nasa.gov/notices/8121.all)) |
| [CGRO COMPTEL](https://gcn.gsfc.nasa.gov/comptel_grbs.html) | 65,536 (partial) | Final, GRO-COMPTEL Initial, GRO-COMPTEL Update, Original ([sample](https://gcn.gsfc.nasa.gov/notices/8115.all)) |
| [CGRO status](https://gcn.gsfc.nasa.gov/gro/gcn_gro.html) | 2,340 | CGRO spacecraft status report only ([sample](https://gcn.gsfc.nasa.gov/gro/gro.206)) |
| [SVOM](https://fsc.svom.org/home) | 1,402 | JavaScript application shell only. No event verified |

## EP and modern GCN coverage

Bounded JSON retrieval recovered circular 38889, version 2, event EP250109a. Its body reports the WXT trigger and a later FXT observation. Its submission and edit timestamps are distinct from both observation times. This verifies retrieval by circular ID. Trigger-time search and event alias coverage remain unverified. [Circular JSON](https://gcn.nasa.gov/circulars/38889.json)

No general HTTP historical replay contract for modern Kafka JSON topics was verified from the NASA archive documentation. In particular, EP/WXT notice retrieval remains unverified even though the example circular is available. Viewer documents Classic coverage. SIMBAD-NED has no archive table in the Classic directory. SVOM’s external portal returned an application shell. Treat these as coverage gaps in historical vetting. [NASA notice directory](https://gcn.nasa.gov/notices) · [Classic archive directory](https://gcn.gsfc.nasa.gov/archives.html) · [NASA archive documentation](https://gcn.nasa.gov/docs/notices/archive)

## Bounded Circulars discovery

The opt-in probe followed the archive’s “Next page” link once per search with one result per page. The EP250109a keyword search returned 38920 then 38915. The 2025-01-09 to 2025-01-11 submission-date search returned 38913 then 38912. Both second pages advertised a third page, so both samples are truncated. Each continuation retained the search filters and page size. The probe checked the event subjects and the UTC submission dates against individual JSON records. These samples do not establish date boundary inclusivity or completeness of event associations. [NASA Circulars archive search documentation](https://gcn.nasa.gov/docs/circulars/archive)

Reproduce with `EP_GCN_LIVE=1 uv run pytest -qs tests/integration/test_gcn_discovery_live.py`. Each case allows two search pages and two record reads, capped at 150,000 decoded bytes per response.
