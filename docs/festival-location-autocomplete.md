# Festival location autocomplete

The app bundles 32,071 incorporated places and census-designated places from the [2026 Census Gazetteer Files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html). The [national Places archive](https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2026_Gazetteer/2026_Gaz_place_national.zip) has SHA-256 `af678e2d990827c89ee39b98c82de6e90b693c7361ff0e559ae3076670dd2863`.

Run `python3 scripts/generate_us_cities.py` from the repository. To regenerate from a local copy, save the ZIP as `/tmp/2026_Gaz_place_national.zip` and run `python3 scripts/generate_us_cities.py --archive /tmp/2026_Gaz_place_national.zip`. The script reads the pipe-delimited national file, keeps places in the 50 states and DC, uses the original GEOID and USPS code, and removes common terminal suffixes when the Census legal/statistical area code matches. It sorts by GEOID and writes compact UTF-8 JSON to `ios/SetSync/SetSync/Resources/us_cities.json`. Xcode's synchronized application group bundles this resource automatically.

The picker limits results to seven. It prioritizes city and state matches, then exact city names, prefixes, partial city matches, and state matches. A recognized state abbreviation on its own scopes the results to that state. Stored selections use `City, ST`. Search works from the bundled file.

Festival location is still a string. The iOS forms require a place selection for creation or a location change. The creator-only festival PATCH leaves the location intact when it is omitted. Legacy locations continue to display as saved, and map management can run independently of location editing.

## Manual simulator checks

1. In Add a festival, type `Det`, choose Detroit, MI, complete the form, and upload an optional map. Confirm the saved location and map. Try saving another festival with typed text and no selection.
2. Open Manage festival as its creator. Change the city, save, and reopen. Open a legacy festival and manage its map while leaving the legacy location as saved.
3. Load the creation form in demo mode, disconnect networking, and verify city and state suggestions still appear.
