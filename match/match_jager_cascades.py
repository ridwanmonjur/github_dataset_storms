"""Our cascades against Jäger et al. (2025)'s published record pairs (50% overlap, 91 days), row by row (notes in match/README.md).
Run after run3: python match/match_jager_cascades.py"""

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).parent.parent
JAGER_DATA = BASE_DIR.parent / "manuscript_dataset_storms" / "docs" / "papers" / "code" / "emdat-multi-hazards-and-impacts" / "data"
OUTPUT = Path(__file__).parent / "match_jager_cascades.csv"


def compare__emdat_geodisasters__jager_cascades() -> pd.DataFrame:
    """Each same-country pair with a storm, in Jäger et al.'s years: in both, only theirs or only ours."""
    their_pairs = pd.read_csv(JAGER_DATA / "record_pairs_0.5_91.csv", sep=";")
    their_records = pd.read_csv(JAGER_DATA / "emdat_2000_2018.csv", usecols=["Dis No", "Disaster Type"])
    their_storms = set(their_records.loc[their_records["Disaster Type"] == "Storm", "Dis No"])
    # Their records are EM-DAT ids with the country: 2000-0003-BGD
    their_pairs = their_pairs[their_pairs["Record1"].isin(their_storms) | their_pairs["Record2"].isin(their_storms)]
    theirs = pd.DataFrame({"first_disasterno": their_pairs["Record1"].str[:9], "second_disasterno": their_pairs["Record2"].str[:9],
                           "iso3": their_pairs["Record1"].str[-3:], "their_overlap_pct": (100 * their_pairs["Percent"]).round(1),
                           "their_days": their_pairs["Timelag"]})
    ours = pd.read_csv(BASE_DIR / "datasets" / "linked" / "cascades.csv", dtype={"from_disasterno": str, "to_disasterno": str})
    ours = pd.DataFrame({"first_disasterno": ours["from_disasterno"], "second_disasterno": ours["to_disasterno"], "iso3": ours["iso3"],
                         "our_overlap_pct": ours["overlap_pct"], "our_days": ours["days"].abs()})
    # Pairs without direction (theirs are unordered, ours run from the earlier record), in the years both cover
    for table in (theirs, ours):
        ordered = table[["first_disasterno", "second_disasterno"]].apply(sorted, axis=1, result_type="expand")
        table["first_disasterno"], table["second_disasterno"] = ordered[0], ordered[1]
    ours = ours.drop_duplicates(["first_disasterno", "second_disasterno", "iso3"])
    years_both = range(2000, 2019)
    in_years = lambda table: table["first_disasterno"].str[:4].astype(int).isin(years_both) & table["second_disasterno"].str[:4].astype(int).isin(years_both)
    theirs, ours = theirs[in_years(theirs)], ours[in_years(ours)]
    comparison = theirs.merge(ours, on=["first_disasterno", "second_disasterno", "iso3"], how="outer", indicator=True)
    comparison["result"] = comparison["_merge"].map({"both": "same_pair", "left_only": "only_theirs", "right_only": "only_ours"})
    # Why a pair is only theirs: whether both records have a Geo-Disasters area of ours in that country
    our_areas = set(map(tuple, gpd.read_file(BASE_DIR / "datasets" / "clean" / "geodisasters_areas.gpkg", columns=["disasterno", "iso3"],
                                             ignore_geometry=True)[["disasterno", "iso3"]].to_numpy()))
    comparison["both_in_our_areas"] = [(first, iso3) in our_areas and (second, iso3) in our_areas
                                       for first, second, iso3 in zip(comparison["first_disasterno"], comparison["second_disasterno"], comparison["iso3"])]
    their_records_with_area = set(pd.read_csv(JAGER_DATA / "emdat_2000_2018.csv", usecols=["Dis No", "geom"]).dropna(subset=["geom"])["Dis No"])
    comparison["both_in_their_areas"] = [f"{first}-{iso3}" in their_records_with_area and f"{second}-{iso3}" in their_records_with_area
                                         for first, second, iso3 in zip(comparison["first_disasterno"], comparison["second_disasterno"], comparison["iso3"])]
    # A pair only theirs, both records in our areas: its overlap in our areas, Jäger et al.'s way (intersection over the smaller area)
    projected_areas = gpd.read_file(BASE_DIR / "datasets" / "clean" / "geodisasters_areas.gpkg").set_index(["disasterno", "iso3"]).geometry.to_crs(3857).make_valid()
    comparison["our_overlap_pct_of_their_pair"] = [
        round(100 * projected_areas[(first, iso3)].intersection(projected_areas[(second, iso3)]).area
              / min(projected_areas[(first, iso3)].area, projected_areas[(second, iso3)].area), 1)
        if result == "only_theirs" and in_ours else None
        for first, second, iso3, result, in_ours in zip(comparison["first_disasterno"], comparison["second_disasterno"], comparison["iso3"],
                                                         comparison["result"], comparison["both_in_our_areas"])]
    comparison["cause"] = np.select(
        [comparison["result"] == "same_pair",
         (comparison["result"] == "only_theirs") & ~comparison["both_in_our_areas"],
         (comparison["result"] == "only_theirs") & (comparison["our_overlap_pct_of_their_pair"] >= 49.5),
         comparison["result"] == "only_theirs",
         (comparison["result"] == "only_ours") & ~comparison["both_in_their_areas"]],
        ["", "a_record_without_our_area", "their_rounding_to_2_decimals", "overlap_under_50_in_our_areas", "a_record_without_their_area"],
        "overlap_under_50_in_their_areas")
    comparison = comparison.drop(columns="_merge").sort_values(["result", "cause", "first_disasterno", "second_disasterno"])
    comparison.to_csv(OUTPUT, index=False)
    print(f"[JAGER] 2000-2018, pairs with a storm: theirs {len(theirs):,}, ours {len(ours):,}; {comparison['result'].value_counts().to_dict()}")
    both_geocoded = comparison[comparison["both_in_our_areas"] & comparison["both_in_their_areas"]]
    counts = both_geocoded["result"].value_counts()
    print(f"[JAGER] on records both geocode: {counts.to_dict()}; theirs found {counts['same_pair'] / (counts['same_pair'] + counts.get('only_theirs', 0)):.1%}, "
          f"ours in theirs {counts['same_pair'] / (counts['same_pair'] + counts.get('only_ours', 0)):.1%}")
    print(f"[JAGER] causes: {comparison.loc[comparison['cause'] != '', 'cause'].value_counts().to_dict()}")
    only_theirs = comparison[comparison["cause"] == "overlap_under_50_in_our_areas"]
    print(f"[JAGER] only theirs for overlap: median overlap ours {pd.to_numeric(only_theirs['our_overlap_pct_of_their_pair']).median()}%, theirs {only_theirs['their_overlap_pct'].median()}%")
    same = comparison[comparison["result"] == "same_pair"]
    print(f"[JAGER] same pairs: lag equal in {(same['their_days'] == same['our_days']).mean():.1%}, "
          f"median overlap difference {(same['their_overlap_pct'] - same['our_overlap_pct']).abs().median():.1f} points")
    print(f"-> {OUTPUT}")
    return comparison


if __name__ == "__main__":
    compare__emdat_geodisasters__jager_cascades()
