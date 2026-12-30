# Task progress: matching the precedents, and what to join instead of IDMC / IFRC

Status as of 2026-11-12. Nothing committed.

## Done

- **Comparisons against the precedents' published rows** (`README.md`, `departures_and_agreement.md`, the two `match_*.py`).
  - Best tracks against Eberenz et al. (2021), their levels 1-5: the same track in 98% where both assign; 76% of theirs reproduced
    where we have a coordinate (before the changes below).
  - Cascades against Jäger et al. (2025): 85% of their storm pairs found on records both datasets geocode; lag identical in 99.4%.
- **Following the precedents' code** (run3, `CLAUDE.md`):
  - A missing start day is the 1st of the month (Eberenz's and Jäger's code), marked `_month` / `date_precision = month`; replaces
    the "No imputed dates" rule.
  - Cascades: intersection in WGS84, area in Web Mercator, shares rounded to 2 decimals, a tsunami its own hazard (Jäger's code).
  - Best tracks: CLIMADA's country test on 300 arc-second land centroids within 1,500 km of the coast, 70S-70N, 0-49 days
    (Eberenz's code); storms without a coordinate included; reported IBTrACS values at the point nearest the country (Bakkensen and
    Mendelsohn).
  - IDMC / IFRC: FLODIS's 14-day rule (to be reverted, see below).
- **Fix:** run2 judged Geo-Disasters' country recodes against the cut EM-DAT; they use the whole EM-DAT export again (216 recodes,
  24,648 units, as before the cut).
- **Fix:** CLIMADA's `dist_to_coast` downloads a NASA raster that now refuses the download (HTTP 403). The distance to the coast is
  measured to the outer edge of all countries' land in `countries.gpkg` (Eberenz et al.'s CLIMADA 1.4.1 measured to Natural Earth
  coastlines), in a projection centred on each country, the coastline simplified to 5 km; tested: USA 20 s, RUS 35 s, PHL 0.2 s per
  country, computed once. The 1,500 km limit drops 20% of Russia's and 2% of the USA's land centroids.

## Results of the clean run (18:01-18:14)

- **Cascades, final:** 2,509 influences (454 named by EM-DAT; date precision day 2,337, month 172). Against Jäger et al., 2000-2018,
  pairs with a storm: 664 same pairs; **85.7%** of theirs found on records both datasets geocode, 75.2% of ours theirs; lag identical
  in **99.4%**; median overlap difference **0.0 points**. All 111 missed pairs: Geo-Disasters' areas overlap under 50% (GDIS's do not).
- IDMC / IFRC with FLODIS's 14-day rule: IDMC 1,721 rows -> 605 storms, IFRC 313 -> 254 (one row can now name several storms; to be
  reverted with the IDMC / IFRC decision).
- **Best tracks:** failed again, inside CLIMADA's wind function (`TropCyclone.from_tracks` also calls the NASA download). Fixed by
  giving the centroids a `dist_coast` column from our own coastline, so CLIMADA applies its own `max_dist_inland_km` (1,000 km)
  without downloading; tested on Haiyan (72.5 m/s over the Philippines).

## Results of the tracks run (18:15-19:39)

- **Best tracks, final:** 819 of 2,323 cyclone-type rows assigned (levels 1: 546, 2: 43, 3: 29, 4: 189, 5: 12); gaps
  `no_track_match` 865, `ambiguous_track` 639, `no_event_date` 2, `not_applicable` 1,167.
- **Against Eberenz et al., 1990-2017, their levels 1-5 (516 rows):** 411 same track, 12 different, 93 only theirs; the same track
  in **97.2%** where both assign; **79.7%** of theirs reproduced (76% before). Causes of the 105 not reproduced: wind under 17.5 m/s
  in the country in our wind field 59, another track also hits the country 32, both hit and ours unique first 11, no longer an
  EM-DAT storm row 2, track starting outside 0-49 days 1.
- Their low-certainty rows: 93.0% the same where both assign (80 of 86); their manual rows: 70.3% (26 of 37). 110 rows only ours.

## Running

- Nothing. run2, the links, the cascades, the best tracks and run4's table split are done and final. An earlier rerun overlapped a
  stopped run that kept going (two run3s on the same files); its results were discarded.

## Finding: the IDMC / IFRC join is not defensible as it stands

How we join: run2 keeps storm event rows; run3 joins a row to an EM-DAT storm by a shared GLIDE number (MERGE's way), else to a
storm of the same country starting within 30 days (now every storm within 14 days, else the closest). No area is used.

| | Rows | By GLIDE | By country and date |
|---|---|---|---|
| IDMC | 1,315 -> 534 storms | 216 (16%) | 1,099 (84%) |
| IFRC | 262 -> 219 storms | 0 (our download has no GLIDE column) | 262 (100%) |

- Only the GLIDE matches rest on a precedent (MERGE joins IDMC to EM-DAT by GLIDE).
- The date matches use a whole country as the place; where storms are frequent (PHL, CHN, USA) the closest start date picks one
  almost arbitrarily.
- **FLODIS is not a precedent for them.** Its code matches IDMC to the Dartmouth Flood Observatory's satellite flood shapes with an
  overlap test (`08_FLODIS_IDMC.py`), and EM-DAT separately (`09_FLODIS_EMDAT.py`); it never links IDMC to EM-DAT and never uses
  IFRC. The papers' sentence "Following Mester et al., we matched each IDMC row and IFRC appeal..." must be corrected.
- The 14-day rule copied from FLODIS can link one displacement row to several storms; to be reverted.

## Alternatives, by how defensible they are

Only 27% of our storm rows (957 of 3,492) have a GLIDE number: none before 2000, about half from 2005, 44% of tropical cyclones,
88% of storm surges.

**Tier 1: no matching (most defensible).** Values read for the storm's own place and time, as ERA5 now.

| Joined by | Sources | Adds |
|---|---|---|
| Event area + window | GloFAS discharge, ERA5-Land soil moisture, SPEI, ESA land cover, VIIRS night lights, NDVI | river flooding, antecedent wetness, outages and recovery, vegetation damage |
| Matched track | OISST | ocean heat along the track |
| iso3 + year | UN WPP, V-Dem, FAOSTAT, OECD CRS | vulnerability and response capacity (watch former states and code lookups) |
| Event date | ENSO, IOD, MJO indices | climate state |

**Tier 2: a shared identifier (strong, limited to the 27% with GLIDE).**

| Source | Key | Adds |
|---|---|---|
| IDMC, GLIDE matches only | GLIDE (MERGE) | displacement, 216 rows |
| GDACS | GLIDE | alert level, exposed population per wind band, surge exposure |
| ReliefWeb | GLIDE | official event record, situation reports |
| TCE-DAT (Geiger et al. 2018) | EM-DAT ids and IBTrACS, linked by its authors | population per wind-speed band, tropical cyclones 1950-2015 |

**Tier 3: record matching (as weak as the date matches).** DesInventar (partly GLIDE), Wikimpacts (names), IFRC (no GLIDE in our
download), IDMC's date matches.

## Recommendation

1. Impacts stay EM-DAT's own (deaths, affected, damage); IDMC kept by GLIDE only; IDMC date matches and IFRC dropped.
2. Tier 2 for other datasets on the same event: GDACS, and TCE-DAT for cyclones.
3. Tier 1 for new context, chosen by the papers' questions, each with a published precedent checked first ("Follow precedents").

## Open decisions

- [ ] IDMC / IFRC: A (GLIDE only), A + B (FLODIS done properly: place IDMC rows from province names in their event names, overlap
      with the storm's Geo-Disasters area within 30 days), or A + C (drop them, add Tier 1 sources).
- [ ] Which Tier 1 and Tier 2 sources to add (precedent and coverage checked before any code).
- [ ] Cascades: GDIS to 2018 and Geo-Disasters after, to match Jäger et al. fully (needs GDIS from NASA SEDAC, Earthdata login).
- [ ] Departures not yet in the papers' methods table (`departures_and_agreement.md`), and the FLODIS sentence above.

## To do after the run

- [x] Report the new agreement with Eberenz et al. and Jäger et al. (above).
- [ ] Papers (Data in Brief and Big Earth Data): storm tracks and cascades methods as now run; a technical-validation paragraph
      (each link follows its precedent's code; agreement with their published rows for the same years, in percent; the remaining
      differences come from inputs: GDIS against Geo-Disasters, EM-DAT, IBTrACS and CLIMADA versions); the track-name check
      (95.9% of 728) recomputed; the methods table kept to the departures left (WMAXSHEAR shear, surge stations, area weighting).
      The "Displacement and appeals" paragraph waits for the IDMC / IFRC decision.
- [ ] Update `../dataset_exp/run3_link_records.md` and its side-by-side table, `departures_and_agreement.md`, `README.md` here,
      `../dataset_exp/notes.txt` (several departures removed, run3's line numbers moved).
- [ ] Revert the IDMC / IFRC 14-day rule (or apply the chosen option) and rerun only the linking.

## Questions and answers, 2026-11-18

### Why do the statistics (`../../statistics_dataset_storms/column_tests.py`) not support our measures?

Mostly they do; the test asks a hard question of noisy data, and its results were stale.
1. **Stale results:** `column_tests.csv` dated from 2026-11-08, before run4's rerun (11-09 to 11-12), and the script imported the
   deleted `lib_cleans`. Fixed (below) and rerun.
2. **Vulnerability dominates:** impact = hazard x exposure x vulnerability. HDI, GDP and WGI reach about -0.4 with deaths, the best
   hazard measures (loss index, rain, wind excess) +0.2 to +0.4. Expected, not a failure.
3. **Noisy, filtered outcomes:** EM-DAT impacts are reported, their gaps follow income and year (Jones et al. 2022); only rows above
   0 are tested; damage is nominal US$; injured is the roughest count. For damage, wealth flips sign (rich countries price losses).
4. **The area dilutes the hazard:** Geo-Disasters' provinces / districts are often far larger than the storm's footprint. Track
   distance and CLIMADA wind, which follow the storm, hold up best (partial rho up to +0.39).
5. **ERA5 (about 28 km) cannot see small storms:** CAPE, shear and totals index describe the environment, not the tornado or
   hailstorm. They track damage (tornado damage R2 0.47, totals index +0.58), not deaths.
6. **Low power by design:** about 16,000 tests under Benjamini-Hochberg, 80-150 rows per subtype; the OLS keeps only columns filled
   for 90% of rows (drops every subtype-specific column) and overfits small subtypes (negative R2). Not changed.
7. **Impact prediction is not technical validation:** a data paper validates that a column measures what it says (track names,
   GLIDE against dates, ERA5 wind bias). The column tests belong in Value of the Data or reuse notes.

Supported: tropical cyclones (wind, pressure, loss index, rain, waves, GTSM, track wind, with size held fixed); Storm (General)
(shear, totals index); extra-tropical storms (rain); tornadoes and hail (convection, damage only). Weak: `srtm_elev_mean`
everywhere; wind, pressure and loss index for severe weather; GTSM, waves and LECZ for Storm (General).

**Fixed in `column_tests.py`:** rows from `emdat.csv` (`hazard == 'storm'`, year >= 1990) instead of `lib_cleans`;
`dust_features` added (48 numeric columns, was 43, with gusts and CHIRPS); an assertion that every `not_applicable` value is empty,
so a column is tested only on the subtypes it is read for (already true). **Rerun:** 16,278 tests, 4,329 of 12,729 significant
after Benjamini-Hochberg (all subtypes 1,450 of 2,433; tropical cyclone 1,190 of 1,992; Storm (General) 462 of 1,903; tornado 386
of 1,445; lightning 215 of 1,191; severe weather 195 of 1,278; hail 180 of 909; blizzard 127 of 1,024; extra-tropical 124 of 554).
The per-subtype findings in `../../hypothesis.md` are not yet rechecked against the new CSV.

### How to fix 4 (area dilutes the hazard) and 5 (ERA5 cannot see small storms)? Can we take the peak?

The peak fixes neither. Wind, rain and CAPE are already area maxima; a maximum grows with the number of cells (hence the size
control) and says nothing about whether the peak hit anyone; the peak of CAPE is still the environment.

For 4, weight the hazard by where people are (the loss index, which does this, is the measure that survives best):
1. **Population exposed above thresholds** (Peduzzi et al. 2012, Nature Climate Change): people in cells with peak wind
   >= 17.5 / 25 / 33 m/s or rain >= a threshold. One GEE reduction per threshold on the loss index's grids. First choice.
2. **Population-weighted mean hazard:** the hazard the average resident felt. Cheap.
3. **Tropical cyclones: people under the CLIMADA wind field** at 34 and 64 kt, as Eberenz et al. (2021). The storm's own
   footprint, not the province; 1,874 records.

For 5:
1. **Hours over published thresholds** instead of the peak (WMAXSHEAR over Taszarek et al. 2020's severe threshold). Still the
   environment.
2. **Observed reports:** NOAA Storm Events Database (US, 1990-2023, free: EF scale, path length and width, hail size, wind); ESSL's
   European Severe Weather Database (registration). Most tornado, hail and severe weather records are US. A new linked table.
3. **Wording:** name the convection columns environment measures that track damage, not deaths. Do in any case.

Recommended: 4.1 for every wind and rain subtype and 4.3 for tropical cyclones (one run4 rerun); 5.2 is the only real fix for
small storms. Not started: waiting for the choice.

### 1. What has MERGE done, and why do we not run statistics on MERGE?

MERGE (Guha-Sapir et al. 2026, Sci. Data; a proof of concept; the paper prints Zenodo 16837694 and 16837695):
- 10 sources, 250+ variables, 32,464 events of 32 hazard types, 222 countries, PostgreSQL / PostGIS.
- EM-DAT first; IDMC rows with the same GLIDE update its displacement, the rest become new events (GLIDE on 11.8% of EM-DAT and
  3.3% of IDMC events; a probabilistic fallback planned, not built).
- GADM 4.1 levels 0-2; ERA5, ESA land cover, GFED, GLEAM, MERRA-2 and MODIS reflectance per unit (sum, mean, max, min), all-touched
  clipping (up to +44% area for small units), area weighting for ERA5 only; Global Data Lab SHDI and indicators, WorldPop.
- **Its technical validation is integration only:** ISO / admin match rates (85-98%, >99% valid ISO3), GLIDE dedup, 443
  same-country cross-source pairs, missing-value shares, keys. **No correlation, regression or model of hazard against impact.**

Why not statistics on MERGE:
- Its hazard layers are the same for every hazard (no wind, track, surge or convection), per administrative unit and day, so a test
  there says nothing about our storm measures.
- Its events are EM-DAT's (same impacts, same reporting biases), IDMC only by GLIDE: a test would rerun ours with weaker storm
  variables.
- MERGE ran none either: the precedent for a data paper's technical validation is integration checks, which supports moving our
  column tests out of Technical Validation (point 7 above).
- Useful from MERGE instead: SHDI (already planned) and its GLIDE rule (already ours).

### 2. How good are Montandon's impact data? (DesInventar is weak?)

Storm impact items 1990-2023 in our download (geometry excluded; `pdc-impacts` and `usgs-events` incomplete):

| Source | Items | Countries | Years | Content | Verdict |
|---|---|---|---|---|---|
| EM-DAT | 10,125 | 186 | 1990-2023 | affected, deaths, cost, injured, displaced | Ours, older snapshot (3,398 storms against our 3,492); **damage mislabelled** (category `total_affected`, unit `count`, value in EM-DAT's thousand US$). Use our own export. |
| IDMC GIDD | 50,821 | 169 | 2008-2023 | internal displacements | Good: IDMC's validated annual figures, located (below). USA 30,108 items. |
| IDMC IDU | 37,383 | 137 | 2008-2023 | displacement, evacuations, shelter | Near-real-time updates that GIDD later validates: duplicates GIDD. Leave out. |
| DesInventar | 35,686 | 48 | mostly 1990-2019 (631 items in 2020s) | buildings damaged / destroyed, deaths, affected, local-currency cost | Local and detailed, but 48 countries (IND, COL, NPL, MMR, MEX, GTM lead), national databases of uneven upkeep and hazard naming (storms mostly the generic `nat-met-sto-sto`), cost of unknown currency unit. Only a within-country check. |
| CEMS | 45 | 2 | 2020s | mapped affected people, buildings, roads | Precise, too few. |
| GDACS, IFRC events, GFD, PDC | 0 storm impacts in 1990-2023 | | | | Nothing for this period. |

Montandon's `monty:corr_id` almost never joins sources: of EM-DAT's storms, 370 share it with GLIDE, 27 with DesInventar, 0 with IDMC
or IBTrACS. Montandon does not link the records for us.

### 4. Selection criteria for Montandon's good impacts

Proposed, each checkable on the items:
1. **Source:** curated, with a published method and the period covered: EM-DAT (our own export), IDMC GIDD. Not IDU (duplicates
   GIDD), not DesInventar for the global table (48 countries), not GDACS / PDC (modelled or after 2023).
2. **Item:** storm hazard code (`nat-met-sto-*` or GLIDE TC / ST / SS / TO / VW); `estimate_type = primary`; value > 0 with a known
   unit (EM-DAT cost dropped or re-united); one impact vocabulary (death, injured, affected, displaced_internal, buildings destroyed /
   damaged); start date to the day.
3. **Place:** `location_accuracy` Point or ADM1-3, inside the storm's Geo-Disasters area.
4. **Link:** GLIDE where present; otherwise the item's point inside our event area within the event window (not country + date).
5. **Graded:** each kept row with a confidence (GLIDE, point in area, admin unit in area), as our other links.

### 5. Are Montandon's good impacts geocoded?

- **IDMC GIDD: yes, by IDMC.** Each storm item has a place (e.g. "Djarindjin, Western Australia, Australia") and an accuracy: Point
  31,472, ADM3 9,332, ADM2 7,305, ADM1 5,918; its bbox is the point. This allows a spatial join to our event areas (point in the
  Geo-Disasters area within the window): option B of "Open decisions" without geocoding place names ourselves.
- **DesInventar: yes, to its own admin units** (bbox median 0.39 deg, municipality / district). Our download kept only the bbox, so
  the polygons need a re-download with geometry.
- **EM-DAT in Montandon:** country or admin polygons (bbox median 8 deg); Geo-Disasters is better.
- **CEMS:** mapped polygons, 45 items.

### Open decisions added

- [ ] Exposed population (4.1, 4.3), NOAA Storm Events (5.2), the convection wording (5.3).
- [ ] IDMC: replace the country + date match with IDMC GIDD points from Montandon inside the event area (check GIDD's points against
      IDMC's own HDX download, and write the precedent first).
- [ ] Column tests out of Technical Validation (into Value of the Data or reuse notes).

## Results, 2026-11-18: MERGE against ours, and Montandon's coverage

### MERGE against ours (`../../statistics_dataset_storms/merge_tests.py`)

MERGE v2 (Zenodo 24127714, 2.9 GB zip, 39 GB JSON) downloaded to `../datasets/raw/merge/`. Its EM-DAT events keep only DisNo., so
the rows are our 3,492 storm records (3,486 with a MERGE layer) and MERGE's layers are joined as MERGE links them: country (admin 0) +
date, over run4's event window. 150 MERGE layers with values on 30+ rows (impact layers left out). Spearman and partial Spearman (area
and population held fixed) with ln impact, Benjamini-Hochberg over all 15,553 tests. Machine learning written, then commented out.
Outputs: `merge_tests.csv`, `merge_pairs.csv`, `merge_admin0.csv.gz` (MERGE's admin-0 rows, 4.9 million).

Partial Spearman, by kind of column:

| Columns | Number | Tests | Significant | Median abs rho | Median rows |
|---|---|---|---|---|---|
| Ours: hazard (run4) | 23 | 868 | 33% | 0.13 | 138 |
| Ours: track (IBTrACS, CLIMADA) | 3 | 42 | 83% | 0.23 | 428 |
| Ours: exposure | 4 | 186 | 30% | 0.11 | 152 |
| Ours: country indicators (HDI, WDI, WGI) | 4 | 213 | 62% | 0.28 | 114 |
| MERGE: climate (ERA5, MERRA-2, NDVI, GLEAM, GFED, GDL yearly) | 15 | 328 | 31% | 0.15 | 152 |
| MERGE: land cover | 36 | 1,767 | 37% | 0.15 | 102 |
| MERGE: population (WorldPop, ages) | 53 | 2,624 | 31% | 0.13 | 114 |
| MERGE: vulnerability (GDL SHDI, area data) | 46 | 1,631 | 52% | 0.21 | 120 |

- **Hazard: ours.** MERGE's daily layers exist only for 2010, 2019, 2020, 2022 and 2024 (its proof of concept), so they reach 335 of
  our 3,486 rows; ours cover 1990-2023. MERGE has no wind, pressure, track, surge, waves or convection. With deaths (all subtypes),
  MERGE's daily rain is not significant (rho 0.08); its significant climate links are temperature and radiation, which mark tropical
  against cold places, not storm strength.
- **The same quantity in both** (376 rows): rain agrees at rho 0.78, minimum temperature 0.85; with deaths (partial) rain ours 0.19
  against MERGE 0.14, minimum temperature ours 0.15 against MERGE 0.22.
- **Vulnerability: the same information.** MERGE's SHDI joined by country agrees with our HDI at rho 0.997 (deaths: -0.43 both);
  WorldPop's count with WDI's population at 0.997. GDL's extra indicators (income index, GNI, IWI) carry the same signal (about
  -0.44). MERGE's real advantage is subnational SHDI, which needs admin-1 events (its v2 events have none) and is already planned here.
- **Land cover:** significant links led by lichens and mosses and evergreen shrubland: climate-zone proxies, not storm physics.
- **The best single column per subtype and impact** is often MERGE's, but it is the maximum of 150 columns against 38, and several are
  land-cover or age shares on small subtypes (blizzard injured 0.81): selection, not better measurement.
- **Verdict:** ours for the hazard (storm-specific, every year, with tracks), MERGE equal on vulnerability at country level and broader
  in indicators. Nothing in MERGE is worth adding except subnational SHDI.

### Montandon: geographic coverage against Geo-Disasters

- Our 3,492 storm records: 3,383 (96.9%) are in Montandon's EM-DAT; located by Geo-Disasters 2,846, by Montandon 3,383, by both
  2,839.
- Where both locate: Montandon's bbox equals the bbox of the Geo-Disasters area (median ratio 1.00): both are EM-DAT's admin units.
- The 544 only Montandon locates: median bbox 0.99 of the country's, 63% the whole country (>= 0.95). A country fallback.
- Montandon gives boxes only in our download (geometry excluded). Verdict: Geo-Disasters is as good or better, with polygons.

### Montandon: impact coverage (storm events 1990-2023)

| Source | Events | Countries | Located | Impacts |
|---|---|---|---|---|
| EM-DAT | 3,398 | 186 | admin-unit boxes (median 418,567 km2) | deaths 73%, total affected 70%, damage 52%, injured 34%, displaced 16% |
| IDMC GIDD | 9,683 | 169 | 92.5% points | displacement 100% |
| IDMC IDU | 8,094 | 137 | 100% points | displacement 93%, evacuated 6% (duplicates GIDD) |
| DesInventar | 33,864 | 48 | municipality boxes (median 1,240 km2) | not linkable to its events in our download |
| GLIDE | 1,622 | 146 | points | none |
| IBTrACS | 3,561 | 15 basins / countries | track boxes | none |
| GDACS, PDC, IFRC events, GFD, CEMS | 0-3 storm events in 1990-2023 | | | none |

Montandon's EM-DAT against our export, same records: deaths, injured and damage within 0-4 points for every subtype (older snapshot);
its "affected" is EM-DAT's total affected. Verdict: EM-DAT through Montandon adds nothing; IDMC GIDD is the one good source (points,
validated figures); IDU duplicates it; DesInventar is weak for a global storm table.

### Montandon's sources

15 in our download: CEMS, Charter, DesInventar, EM-DAT, GDACS, GFD, GLIDE, IBTrACS, IDMC GIDD, IDMC IDU, IFRC events, PDC, USGS, and two
test collections (`reference`, `rsh-test2`, empty). NOAA appears only as IBTrACS; NOAA's Storm Events Database (tornado EF scale,
paths, hail size) is not in Montandon.

## Task queue (2026-11-18)

Decided: IDMC by GLIDE, else IDMC GIDD points (Montandon) in the event area, for every country, every figure's coordinate kept
(matched or not); IFRC dropped; exposure thresholds wind 17.5 / 25 / 33 m/s and rain 100 mm. Tracks: three assignments of the same
thing, side by side: (a) ours under Eberenz's rule, (b) Eberenz et al.'s published list, (c) the relaxed rule for the rows where several
tracks qualify, `track_confidence = low`. Licence and coverage of each new source checked before any code.

Sources checked:
- TCE-DAT (Geiger et al. 2017, GFZ 10.5880/pik.2017.005, CC BY 4.0): one row per IBTrACS storm x country, 1950-2015, people and
  assets exposed to >= 34 / 64 / 96 kt (CLIMADA wind field). No EM-DAT id, so it is joined to whichever track (a, b or c) a record
  has: published exposure for task 5, 1990-2015. Downloaded to `../datasets/raw/tcedat/`.
- Eberenz et al. (2021) assignments: `202002_TC_event_assignment.csv` in `../../manuscript_dataset_storms/docs/papers/code/`.
- IDMC: HDX file CC BY-IGO; GIDD through Montandon to be confirmed with IDMC.
- NOAA Storm Events (NCEI, public domain): only tornado, hail, thunderstorm wind and lightning reports carry a point; zone-based
  reports (winter storm, high wind, hurricane) would need NWS zone shapes, left out.
- NOAA ISD (public domain, AWS `noaa-global-hourly-pds`) and HadISD v3.4.3 (Met Office, **UK Non-Commercial Government Licence**:
  its derived columns cannot go into a CC BY deposit as they stand; decide before release).
- IMERG and PERSIANN-CDR kept as separate columns, not stitched.
- Tracks for all storms: IBTrACS holds tropical cyclones only; extra-tropical tracks need an ERA5 cyclone-track catalogue (to
  check); tornado paths come from NOAA (US); hail, lightning, severe weather, derecho and dust have no track anywhere.

### Implemented 2026-11-18 (code written, not yet run end to end)

- run1: TCE-DAT, Eberenz et al.'s assignments (their GitHub, GPL-3), NOAA Storm Events 1990-2023, ISD and HadISD station lists,
  per-station fetchers (`download_isd_station_year`, `download_hadisd_station`, called by run3 for stations in event areas), Montandon
  GIDD check; IFRC removed.
- run2: IDMC = GIDD storm figures, every country, every coordinate kept (start date from the title; GIDD year when none; GLIDE from
  HDX by country and start date); TCE-DAT; NOAA (located reports, damage to US$, (E)F number); IFRC removed.
- run3: areas restored (`area_source`, `area_quality`); IDMC by GLIDE, else point in area within 30 days (closest; a tie
  `ambiguous_storm`), graded by accuracy, `match_status` for every figure; tracks: relaxed rule as level 6 (`track_confidence = low`),
  full-track values, TCE-DAT exposure, `track_matches.csv` (eberenz_rule, relaxed_rule, eberenz2021_published); NOAA reports in the
  area and window -> `noaa.csv`, `noaa_features.csv`; ISD and HadISD stations in the area -> `station_features.csv`.
- run4: exposed people (GPW in ERA5 squares >= 17.5 / 25 / 33 m/s, rain >= 100 mm), GHSL people, IMERG (from June 2000) and
  PERSIANN-CDR rain; every row is read again (the new columns).
- docs: data dictionary (382 rows), schema (idmc keyed by figure, ifrc removed, track_matches, noaa, noaa_features,
  station_features), run5 classes, `main_classes.ttl` (StormReport, TrackAssignment, EventStormReports, EventStationWind).
- `statistics/technical_validation.py`: 6f now IDMC GLIDE figures against the point rule; 6g ERA5 against station wind; 6h tracks
  three ways.
- Run 2026-11-18: run2 9/9 OK (IDMC 43,690 figures, TCE-DAT 2,299, NOAA 812,107 located reports); run3 11:14 died silently in best
  tracks (areas, IDMC, cascades done: 25,169 figures matched to 297 storms); rerun from 19:25.
- Not done: CLIMADA exposure after 2015 (TCE-DAT stops in 2015), extra-tropical tracks, GIDD's unmatched small storms, papers.

**First, broken:** run3's `STEPS` calls `link__emdat_geodisasters_idmc_ifrc__areas_matches()`, deleted in `1057d03`; it also wrote
`area_source` / `area_quality`. Restored as part of task 10.

### Tracks (IBTrACS)
1. [ ] Full-track values for every matched storm, beside the closest-point ones: lifetime peak wind, lowest pressure, highest
       category, duration (data dictionary rows, `_gap` / `_status`).
2. [ ] TCE-DAT (Geiger et al. 2018, ESSD; EM-DAT linked to IBTrACS by its authors, 1950-2015) and Eberenz et al.'s matched list
       (1980-2017, manual rows included): more cyclone tracks without a new rule.
3. [ ] (Not chosen, kept for the record) relax Eberenz's rule for the 589 cyclone rows where several tracks qualify: the biggest
       single gain, a stated departure from the precedent.

### Exposure and event footprint
4. [ ] Exposed population (one run4 rerun, about 3 hours): people in cells with ERA5 peak wind >= 17.5 / 25 / 33 m/s and window rain
       >= 100 mm (Peduzzi et al. 2012).
5. [ ] People under CLIMADA's wind field >= 34 and 64 kt for matched cyclones (the storm's footprint, not the province).
6. [ ] GHSL population (Earth Engine, 1975-2030 epochs) beside GPW, for the 1990s.

### Hazard sources
7. [ ] IMERG rain (0.1 deg, 30-minute, 60S-60N, 2000-; Earth Engine), with PERSIANN-CDR (0.25 deg, daily, 1983-) before 2000.
8. [ ] HadISD station gusts (hourly, global, 1931-): measured peak wind near the event area, for every large-storm subtype.
9. [ ] NOAA Storm Events (+ SPC tornado database; US 1950-): EF scale, path length and width, hail size, gusts; linked to US records
       by report point inside the event area and date.

### Impacts
**Decided 2026-11-18 (later): IDMC removed from the dataset and both papers, IFRC from the papers; impacts are EM-DAT's own.**
Removed: run1 IDMC / GIDD downloads, run2 IDMC cleaning, run3 IDMC matching (`link__emdat_geodisasters__areas()` keeps the areas),
`idmc` in `schema.yaml`, the data dictionary, run5's classes and `main_classes.ttl` (DisplacementRecord), query4 (displacement;
now an EM-DAT query: Haiyan's deaths, affected and damage per country), validation check 6f, displacement in `subtype_relations.py` and the eda scripts. Data files under
`datasets/` (raw/idmc, clean and linked idmc.csv) and `montandon/` left in place.
10. [-] (dropped) IDMC: rows become Montandon's IDMC GIDD located figures (Internal Displacements; date from the title, as Montandon dates
        them 31 December); GLIDE from HDX by country and start date; else the figure's point inside the storm's event area within
        30 days (FLODIS `08_FLODIS_IDMC.py`: 30 days; several within 14 days all kept, else the closest); graded by location accuracy
        (point / ADM3 / ADM2 high, ADM1 lower, country only by GLIDE). IFRC dropped (run2, run3, schema, dictionary, run5, papers).
        Licence: HDX's IDMC file is CC BY-IGO; GIDD through Montandon to be confirmed with IDMC (ch.datainfo@idmc.ch) before release.
11. [ ] (Open) GIDD's unmatched small storms (8,438 event x country in 2008-2023 against EM-DAT's 1,700; median 28 displaced) as a
        separate table with IMERG rain and ERA5 environment at their points; left out unless asked.

### Papers
12. [ ] Column tests kept out of Technical Validation (Value of the Data or reuse notes at most).
13. [ ] Limitations: convection columns are the environment, not the storm; they track damage, not deaths.
14. [ ] Methods and data description for every change above; the IDMC paragraph rewritten (FLODIS is the precedent for the place
        match, not for country + date).
