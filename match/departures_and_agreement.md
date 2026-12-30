# Every departure from the precedents, why ours holds, and how far our rows agree with theirs

The pipeline follows a published study for every link and measure (line-by-line evidence: `../dataset_exp/run3_link_records.md`,
`../dataset_exp/run4_extract_measures.md`). This file lists every place it departs from the precedents' code, why, and what the
departure does to the rows, measured against the precedents' own published output where they released it (`README.md` in this folder).

## Agreement in one table

| Link | Precedent's published rows | Agreement where both datasets can make the link | Where they differ |
|---|---|---|---|
| Best tracks | Eberenz et al. 2021, `202002_TC_event_assignment.csv`, levels 1-5, 1990-2017 | **98.0%** the same track (348 of 355) | 161 of their tracks not ours: 63 storms with no place to test in our data, 73 whose wind does not reach 17.5 m/s over the storm's own provinces (departure 7), 17 month-only dates (departure 4), 12 ambiguous in our area |
| Cascades | Jäger et al. 2025, `record_pairs_0.5_91.csv`, pairs with a storm, 2000-2018 | **85.4%** of theirs found, **75.1%** of ours theirs; lag identical in **99.4%**, overlap within a median **0.1 points** | every difference is the two area datasets (GDIS against Geo-Disasters) placing a record in different provinces, plus 2 pairs of rounding (departure 9) |

Where both datasets have the same inputs, the rules give the same rows: the remaining differences are inputs (which provinces a record
is geocoded to, which storms have a place at all) or the departures below, each a stricter test.

## Departures in run3 (links)

| # | Link | Precedent's code | Ours | Why ours holds | Measured effect |
|---|---|---|---|---|---|
| 1 | tracks | one start date per record (Jäger J1 l. 174 reads a missing day as the 1st; CLIMADA one date) | every possible start day of the month | EM-DAT leaves 95 storm start days blank; a link is kept only when it holds for every possible day (CLAUDE.md "No imputed dates") | tracks: 17 of Eberenz's level 1-5 assignments not made, all storms dated only to the month |
| 2 | event area | Teber et al. grade each unit (T3 l. 6-11) | an area takes its weakest unit's grade | an area is only as reliable as its least certain unit (stated in the paper) | grading only; no row changes |
| 3 | tracks | tropical cyclones only (C1 l. 233) | also storm surge and general storms | EM-DAT files many cyclone landfalls under them (stated in the paper) | adds rows for subtypes Eberenz et al. did not match; their tropical-cyclone rows are compared above |
| 4 | tracks | a track hits a country when its wind reaches 17.5 m/s at any centroid of the country (C1 `hit_country_per_hazard`) | at a centroid inside the storm's Geo-Disasters area in that country | the track assigned is then one that struck the provinces EM-DAT reports, not elsewhere in a large country | 73 of Eberenz's level 1-5 tracks not assigned; their tracks pass a median 19 km from our area; where both assign, 98% the same track |
| 5 | cascades | intersect in WGS84, measure in Web Mercator (J2a l. 43-44) | project both areas to Web Mercator, then intersect | both are Jäger et al.'s projection; the order changes only areas with long edges | same pairs: overlap within a median 0.1 points |
| 6 | cascades | each share rounded to 2 decimals before the 50% test (J2a l. 47-52) | not rounded | the threshold is 50%; rounding admits 49.5% | 2 of their pairs not ours (our overlap 49.5-49.9%) |
| 7 | cascades | tsunami as its own hazard `ts` (J1 l. 74) | a tsunami names an Earthquake partner | EM-DAT files tsunamis under the disaster type Earthquake | grading only (`named_by_emdat`); no pair changes |

## Departures in run4 (measures)

| # | Measure | Precedent | Ours | Why ours holds |
|---|---|---|---|---|
| 8 | WMAXSHEAR | thundeR: √(2·CAPE) × 0-6 km bulk shear (`MU_WMAXSHEAR`, `BS06`) | √(2·CAPE) × shear from 10 m to 500 hPa (about 5.5 km) | Earth Engine's ERA5 has pressure levels, not heights; 500 hPa is the nearest level (stated in the paper) |
| 9 | storm surge | GTSM gives daily maxima per station, no station rule (Muis et al. 2020) | stations within the area's equal-area radius plus 50 km | GTSM stations lie on the coast, the area inland; the margin reaches the coast the storm struck (stated in the paper) |
| 10 | every gridded value | MERGE: every touched cell in full (`all_touched=True`) | a partly covered cell weighted by its covered fraction | an area-weighted mean is exact for the area; MERGE's rule over-weights edge cells (stated in the paper) |
| 11 | population | FLODIS: zonal sum of GPW, every touched cell in full (`all_touched = True`) | partly covered cells by their covered fraction | the same reason as 13: no population outside the area is counted |
| 12 | ERA5 variables | MERGE: rain, 2 m temperature (min, max) | adds the pressure minimum and the 10 m wind maximum | a storm's intensity is its lowest pressure and strongest wind (CLAUDE.md; supplement S1 lists each column) |
| 13 | area | (none) the precedents' records all have shapes | a circle shrinking until half is WorldCover land, for the two storms with only a point and units across the date line | without it those rows have no area (stated in the paper) |
| 14 | waves | (none) | the area widened by 50 km | ERA5's wave model covers the open sea only (supplement S1) |

## Not yet compared

- **FLODIS** matched floods only; its rows belong to `github_dataset_floods`.
- **MERGE**'s rows (GLIDE joins of IDMC to EM-DAT) are published with its paper, not its repository.
- **GDIS** shapes, to compare record by record with Geo-Disasters, need NASA SEDAC.
