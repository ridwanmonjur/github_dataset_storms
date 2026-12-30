# Our links against the precedents' published rows

Each script compares our rows with a precedent's published output, row by row, over the years both cover, and writes every compared
row with its result and, for each difference, its measured cause. The precedents' files are read from their repositories, cloned in
`../../manuscript_dataset_storms/docs/papers/code/`. Run after run3:

```
uv run python match/match_eberenz_tracks.py
uv run python match/match_jager_cascades.py
```

Every departure from the precedents, why ours holds, and this evidence together: `departures_and_agreement.md`.

## Best tracks against Eberenz et al. (2021): `match_eberenz_tracks.csv`

Their file: `202002_TC_event_assignment.csv` (https://github.com/sameberenz/climada_papers_tropical_cyclone_impact_functions @
`4eaf9c6`, `202005_tropical_cyclone_calibration/data/`): one IBTrACS track per EM-DAT tropical cyclone and country, 1980-2017, with
its `allocation_level`. Levels 1-5 are CLIMADA's high-certainty rule, the one we follow; 6-15 their low-certainty levels; 0 their
manual assignments (`checked_manually`). Compared: 1990-2017.

| Their rule | Same track | Different track | Only theirs | Same track where both assign |
|---|---|---|---|---|
| **levels 1-5 (our rule)** | 348 | 7 | 161 | **98.0%** |
| low certainty (6-15) | 131 | 23 | 180 | 85.1% |
| manual (0) | 27 | 13 | 233 | 67.5% |
| none of theirs (only ours) | | | 56 rows | |

**Why 161 of their level 1-5 tracks are not ours** (column `cause`):

| Cause | Rows | Meaning |
|---|---|---|
| `no_coordinate_in_our_data` | 63 | Geo-Disasters has no units and EM-DAT no point for this storm in this country, so there is nothing to test the wind against |
| `their_track_passes_outside_our_area_wind_below_17_5` | 46 | their track passes near but outside our area, and its wind field stays under 17.5 m/s inside it; they test the whole country |
| `our_every_possible_start_day_rule` | 17 | EM-DAT gives only the month; the track must start 0-50 days before every possible day, they used one date |
| `their_track_crosses_our_area_wind_below_17_5` | 15 | the track crosses our area, but CLIMADA's wind there stays under 17.5 m/s (a weak stage); they found 17.5 m/s elsewhere in the country |
| `their_track_over_300_km_from_our_area` | 12 | the track never comes within 300 km of the provinces EM-DAT names |
| `another_track_also_reaches_our_area` | 12 | a second track also reaches our area in the window, so ours is ambiguous |
| `not_an_emdat_storm_row_now` | 2 | the row is no longer a storm in the current EM-DAT |
| `both_reach_our_area_ours_unique_first` | 1 | both tracks reach our area; ours was the only candidate at an earlier level |

Their tracks we miss pass a median 19 km from our area (a quarter cross it).

## Cascades against Jäger et al. (2025): `match_jager_cascades.csv`

Their file: `record_pairs_0.5_91.csv` (https://github.com/wiebkejager/emdat-multi-hazards-and-impacts @ `87be9d7`, `data/`): every
same-country pair of EM-DAT records whose areas overlap by at least 50% with starts at most 91 days apart, 2000-2018, from GDIS areas
(Rosvold and Buhaug 2021) and a 2023 EM-DAT export. Compared: pairs with a storm (their `Disaster Type` Storm), both records
2000-2018, without direction.

| Pairs | Same pair | Only theirs | Only ours |
|---|---|---|---|
| all | 662 | 204 | 1,106 |
| both records geocoded in both datasets | 662 | 113 | 219 |

On records both datasets geocode, we find **85.4%** of their storm pairs and **75.1%** of ours are theirs. Where a pair is in both, the
lag is the same in **99.4%** and the overlap differs by a median of **0.1 points**.

**Causes** (column `cause`):

| Cause | Pairs | Meaning |
|---|---|---|
| `a_record_without_their_area` | 887 (only ours) | GDIS does not geocode one of the records; Geo-Disasters does |
| `overlap_under_50_in_their_areas` | 219 (only ours) | both geocoded by both, but GDIS's areas overlap by less than 50% |
| `a_record_without_our_area` | 91 (only theirs) | Geo-Disasters does not geocode one of the records |
| `overlap_under_50_in_our_areas` | 111 (only theirs) | both geocoded by both, but Geo-Disasters' areas overlap by less than 50% (median 6.9%, a quarter 0%, three quarters under 33%; 85% in GDIS) |
| `their_rounding_to_2_decimals` | 2 (only theirs) | our overlap is 49.5% or more, which their code rounds to 50% |

No pair differs by date, type or storm: every difference is the two geocodings (GDIS on GADM units, Geo-Disasters on GAUL units)
placing the same record in different provinces, plus 2 pairs of rounding.

## Not compared here

- **FLODIS** (Mester et al. 2023) matched IDMC rows to floods only, so it has no storm rows; its comparison belongs to
  `github_dataset_floods` once that pipeline has data (FLODIS publishes `FLODIS_displacement.csv` and `FLODIS_mortality_damage.csv`).
- **MERGE** (Guha-Sapir et al. 2026) joins IDMC to EM-DAT by GLIDE; its data is published with the paper, not in its repository.
- **GDIS** areas themselves (to compare shapes record by record) need NASA SEDAC (Earthdata login).
