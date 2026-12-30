# Country codes across the databases

`eda_country_iso_code.py` reads the country code (`iso3`) of every row of every raw database (all years, nothing cleaned) and writes
`eda_country_iso_code.csv`: one row per code, its ISO 3166 name (`pycountry`; empty when the code is not an ISO 3166 country code), one
true/false column per database, `n_databases` and `missing_from`. IBTrACS has no country code and is left out.

Run after run1: `uv run python eda/eda_country_iso_code.py`

## Counts

| Database | Codes |
|---|---|
| HDI | 206 |
| WDI | 265 |
| WGI | 216 |
| EM-DAT | 231 |
| Geo-Disasters | 206 |
| IDMC | 214 |
| IFRC | 165 |
| Wikidata | 271 |

**338 codes in all, 158 in every database.** Codes shared by each pair:

|  | HDI | WDI | WGI | EM-DAT | Geo-Disasters | IDMC | IFRC | Wikidata |
|---|---|---|---|---|---|---|---|---|
| HDI | 206 | 195 | 195 | 191 | 184 | 185 | 162 | 195 |
| WDI | 195 | 265 | 207 | 206 | 196 | 202 | 163 | 215 |
| WGI | 195 | 207 | 216 | 208 | 200 | 203 | 164 | 215 |
| EM-DAT | 191 | 206 | 208 | 231 | 206 | 206 | 164 | 226 |
| Geo-Disasters | 184 | 196 | 200 | 206 | 206 | 201 | 160 | 206 |
| IDMC | 185 | 202 | 203 | 206 | 201 | 214 | 161 | 212 |
| IFRC | 162 | 163 | 164 | 164 | 160 | 161 | 165 | 164 |
| Wikidata | 195 | 215 | 215 | 226 | 206 | 212 | 164 | 271 |

## Why 338 and 158 differ

338 counts every code any database uses; 158 counts the codes all eight share. Of the 180 codes not in all eight:

| Group | Codes | |
|---|---|---|
| Not ISO 3166 country codes | 89 | aggregates, regions, former countries, local codes (below) |
| ISO countries missing only from IFRC | 24 | countries with no IFRC appeal, mostly high income: ARE, AUS, AUT, BEL, BTN, CAN, DEU, DNK, ESP, FIN, FRA, GBR, HKG, IRL, JPN, KOR, LUX, NLD, NOR, NZL, OMN, SAU, SWE, USA |
| ISO codes with other gaps | 67 | small or uninhabited territories that some sources skip (below) |

Without IFRC, 182 codes are in all seven other databases; 191 are in HDI, EM-DAT and WDI together, the three joined most often.

## The 89 codes that are not ISO 3166 country codes

### World Bank aggregates (49, WDI only)

Regions, income groups and lending groups the World Bank reports beside countries:

- Regions: AFE Africa Eastern and Southern, AFW Africa Western and Central, ARB Arab World, CEB Central Europe and the Baltics, EAS East
  Asia & Pacific, EAP East Asia & Pacific (excluding high income), ECS Europe & Central Asia, ECA Europe & Central Asia (excluding high
  income), EMU Euro area, EUU European Union, LCN Latin America & Caribbean, LAC Latin America & Caribbean (excluding high income), MEA
  Middle East & North Africa, MNA Middle East & North Africa (excluding high income), NAC North America, SAS South Asia, SSF Sub-Saharan
  Africa, SSA Sub-Saharan Africa (excluding high income), WLD World
- Income groups: HIC High income, UMC Upper middle income, MIC Middle income, LMC Lower middle income, LMY Low & middle income, LIC Low
  income
- Lending groups and their regional versions: IBD IBRD only, IBT IDA & IBRD total, IDA IDA total, IDB IDA blend, IDX IDA only, TEA, TEC,
  TLA, TMN, TSA, TSS (East Asia & Pacific, Europe & Central Asia, Latin America & Caribbean, Middle East & North Africa, South Asia,
  Sub-Saharan Africa: IDA & IBRD countries)
- Other groups: CSS Caribbean small states, OSS Other small states, PSS Pacific island small states, SST Small states, LDC Least developed
  countries, HPC Heavily indebted poor countries, FCV Fragile and conflict affected situations, OED OECD members, EAR / LTE / PRE / PST
  early-, late-, pre- and post-demographic dividend
- CHI Channel Islands (Jersey and Guernsey together)

### HDI groups (11, HDI only)

UNDP's rows for development groups and regions: ZZA.VHHD Very high human development, ZZB.HHD High, ZZC.MHD Medium, ZZD.LHD Low, ZZE.AS
Arab States, ZZF.EAP East Asia and the Pacific, ZZG.ECA Europe and Central Asia, ZZH.LAC Latin America and the Caribbean, ZZI.SA South Asia,
ZZJ.SSA Sub-Saharan Africa, ZZK.WORLD World.

### Former countries and withdrawn codes (ISO 3166-3)

| Code | Name | In |
|---|---|---|
| SUN | Soviet Union (EM-DAT rows 1902-1991) | EM-DAT, Wikidata |
| YUG | Yugoslavia (1943-1990) | EM-DAT, Wikidata |
| SCG | Serbia and Montenegro (1992-2006) | EM-DAT, Wikidata |
| CSK | Czechoslovakia (1930-1991) | EM-DAT, Wikidata |
| DDR | German Democratic Republic (1950-1989) | EM-DAT, Wikidata |
| ANT | Netherlands Antilles (EM-DAT 1954-2001) | WGI, EM-DAT, Wikidata |
| YMD | People's Democratic Republic of Yemen (1972-1989) | EM-DAT |
| AFI, ATB, ATN, BYS, CTE, DHY, FXX, GEL, HVO, JTN, MID, NHB, PCI | French Afars and Issas, British Antarctic Territory, Dronning Maud Land, Byelorussian SSR, Canton and Enderbury Islands, Dahomey, Metropolitan France, Gilbert and Ellice Islands, Upper Volta, Johnston Island, Midway Islands, New Hebrides, Pacific Islands trust territory | Wikidata |

### EM-DAT's own codes (4)

| Code | Name | Years |
|---|---|---|
| AZO | Azores Islands (Portugal) | 1946-2025 |
| SPI | Canary Islands (Spain) | 1957-2025 |
| DFR | Germany Federal Republic (West Germany) | 1920-1990 |
| YMN | Yemen Arab Republic (North Yemen) | 1941-1989 |

### Codes for places without an ISO code

| Code | Name | In |
|---|---|---|
| XKX | Kosovo (World Bank's code) | WDI, WGI, IDMC, IFRC |
| XKS | Kosovo (Wikidata, Q1246) | Wikidata |
| AB9 | Abyei, the area disputed by Sudan and South Sudan | IDMC |
| ASC | Ascension Island (Wikidata Q31890709) | Wikidata |
| CRQ | Wikidata Q3405693 | Wikidata |

EM-DAT has no Kosovo rows (only SRB Serbia and SCG Serbia Montenegro), so Kosovo's IDMC / IFRC rows have no EM-DAT country to match.

## ISO codes with other gaps (67)

- **In Wikidata only (17):** uninhabited or tiny territories: ALA Åland, ATA Antarctica, BES Bonaire / Sint Eustatius / Saba, BVT Bouvet
  Island, CCK Cocos (Keeling) Islands, CXR Christmas Island, ESH Western Sahara, FLK Falkland Islands, GGY Guernsey, HMD Heard and McDonald
  Islands, IOT British Indian Ocean Territory, NFK Norfolk Island, PCN Pitcairn, SGS South Georgia, SPM Saint Pierre and Miquelon, UMI US
  Minor Outlying Islands, VAT Vatican.
- **In 2 to 7 databases (50):** mostly territories (ABW Aruba, GUM Guam, BMU Bermuda, PRI Puerto Rico, VIR US Virgin Islands, MAC Macao,
  NCL New Caledonia, GLP Guadeloupe, MTQ Martinique, GUF French Guiana, TWN Taiwan…) that the HDI and IFRC leave out, and small
  states some sources skip (AND Andorra, MCO Monaco, LIE Liechtenstein, NRU Nauru, COK Cook Islands, NIU Niue). Two countries are in
  seven: EST Estonia (not in IDMC) and GNQ Equatorial Guinea (not in Geo-Disasters). Each code's gaps are in `missing_from`.

## What this means for the pipeline

- **Codes that are not countries reached the cleaned indicator tables (fixed).** `EXCLUDE_CODES` had FCS where WDI now uses **FCV**,
  and no HDI groups, so `wdi.csv` had FCV and `hdi.csv` the eleven ZZ… groups, a row for every year. Both are now in `EXCLUDE_CODES`
  (hdi.csv 8,058 -> 7,684 rows, wdi.csv 7,752 -> 7,718; every other row unchanged).
- **Former countries:** EM-DAT's SUN, YUG, CSK, DDR, DFR, YMD, YMN rows end by 1991, before or at the database's start (1990), so only
  their 1990-1991 rows matter. SCG (1992-2006) and ANT (to 2001) fall inside 1990-2023; `ISO_TO_EMDAT` maps Geo-Disasters' SRB / MNE to
  SCG, but HDI, WDI and WGI have no SCG rows and only WGI has ANT, so those events get no development values (and SCG no governance value).
- **AZO and SPI** are EM-DAT's codes for the Azores and the Canary Islands; `ISO_TO_EMDAT` maps Geo-Disasters' PRT / ESP units to them,
  and the indicators have no rows for them.
- **Kosovo** is XKX in the World Bank, IDMC and IFRC, XKS in Wikidata and absent from EM-DAT.
- **IFRC's 165 codes** are a coverage limit (no appeals), not a code mismatch.
