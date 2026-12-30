"""Every country code (iso3) in every raw database, all rows and years: which codes each database has, which they share and which
only some have -> eda/eda_country_iso_code.csv. IBTrACS has no country code. Run after run1: python eda/eda_country_iso_code.py"""

import sys
from pathlib import Path

import pandas as pd
import pycountry
from pyogrio import read_dataframe

BASE = Path(__file__).parent.parent
sys.path.insert(0, str(BASE / "dataset_exp"))
from run2_clean_link import SPECS  # noqa: E402
from run1_download_datasets import EMDAT_RAW_FILE, RAW  # noqa: E402

iso_column = {name: next(raw for raw, new in spec["columns"].items() if new == "iso3") for name, spec in SPECS.items() if "iso3" in spec["columns"].values()}
raw = {
    "HDI": pd.read_csv(RAW["HDI"], encoding="latin-1", usecols=[iso_column["HDI"]]),
    "WDI": pd.read_csv(RAW["WDI"], usecols=[iso_column["WDI"]]),
    "WGI": pd.read_csv(RAW["WGI"], usecols=[iso_column["WGI"]]),
    "EM-DAT": pd.read_excel(EMDAT_RAW_FILE, engine="openpyxl", usecols=[iso_column["EM-DAT"]]),
    "Geo-Disasters": read_dataframe(next(RAW["Geo-Disasters"].glob("*.gpkg")), columns=[iso_column["Geo-Disasters"]], read_geometry=False),
    "Wikidata": pd.read_csv(RAW["Wikidata"], usecols=["iso3"]),
}
codes = {name: set(df.iloc[:, 0].dropna().astype(str).str.strip().str.upper()) - {""} for name, df in raw.items()}
names = list(codes)
table = pd.DataFrame({"iso3": sorted(set().union(*codes.values()))})
table["iso3166_name"] = table["iso3"].map(lambda c: getattr(pycountry.countries.get(alpha_3=c), "name", None))
for name in names:
    table[name] = table["iso3"].isin(codes[name])
table["n_databases"] = table[names].sum(axis=1)
table["missing_from"] = table[names].apply(lambda row: "|".join(n for n in names if not row[n]) or None, axis=1)
assert table["n_databases"].ge(1).all()
table.to_csv(Path(__file__).parent / "eda_country_iso_code.csv", index=False)

print(f"{len(table)} codes in {len(names)} databases -> eda/eda_country_iso_code.csv")
print(pd.Series({n: len(c) for n, c in codes.items()}, name="codes").to_string())
print("\nShared codes, each pair:")
print(pd.DataFrame([[len(codes[a] & codes[b]) for b in names] for a in names], index=names, columns=names).to_string())
print(f"\nIn every database: {(table['n_databases'] == len(names)).sum()}")
print("\nNot in every database (code, ISO 3166 name, missing from):")
print(table.loc[table["n_databases"] < len(names), ["iso3", "iso3166_name", "n_databases", "missing_from"]].to_string(index=False))
