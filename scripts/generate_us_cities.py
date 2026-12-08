#!/usr/bin/env python3
"""Generate the iOS place index from an official national Census Gazetteer ZIP."""
import argparse
import csv
import io
import json
from pathlib import Path
import urllib.request
import zipfile

YEAR = 2026
ARCHIVE = f"{YEAR}_Gaz_place_national.zip"
URL = f"https://www2.census.gov/geo/docs/maps-data/data/gazetteer/{YEAR}_Gazetteer/{ARCHIVE}"
OUTPUT = Path(__file__).resolve().parents[1] / "ios/SetSync/SetSync/Resources/us_cities.json"
STATES = set("""
AK AL AR AZ CA CO CT DC DE FL GA HI IA ID IL IN KS KY LA MA MD ME MI MN MO MS
MT NC ND NE NH NJ NM NV NY OH OK OR PA RI SC SD TN TX UT VA VT WA WI WV WY
""".split())

# Only remove suffixes that match the record's Census legal/statistical area type.
SUFFIXES = {
    "21": " borough", "25": " city", "37": " municipality", "43": " town",
    "47": " village", "53": " city and borough", "57": " CDP", "CN": " corporation",
}


def generate(archive):
    places = []
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        with source.open(ARCHIVE.replace(".zip", ".txt")) as stream:
            for row in csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig"), delimiter="|"):
                state = row["USPS"].strip()
                if state not in STATES:
                    continue
                city = row["NAME"].strip().removesuffix(SUFFIXES.get(row["LSAD"], ""))
                geoid = row["GEOID"].strip()
                if not city or len(geoid) != 7 or not geoid.isascii() or not geoid.isdecimal():
                    raise ValueError(f"Invalid Census place: {row}")
                places.append({"id": geoid, "city": city, "state": state})
    if {place["state"] for place in places} != STATES or len({place["id"] for place in places}) != len(places):
        raise ValueError("Expected unique Census GEOIDs covering all 50 states and DC")
    return sorted(places, key=lambda place: place["id"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use a previously downloaded official ZIP")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.archive:
        archive = args.archive.read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=60) as response:
            archive = response.read()
    places = generate(archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(places, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(places):,} places, {args.output.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
