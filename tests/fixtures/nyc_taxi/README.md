# NYC Taxi fixture provenance

These 35 rows are an exact projection of `file_row_number`,
`tpep_pickup_datetime`, `PULocationID`, and `total_amount` from the official NYC
Taxi and Limousine Commission January 2024 Yellow Taxi Parquet file. The zone
rows are exact projections from the official Taxi Zone Lookup Table.

- Source page: https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page
- Trip file: https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet
- Trip SHA-256: `c4d59da7bbc8abaeeeb1727947ee93d9891a71acb42854bd80db1571b2030510`
- Zone file: https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv
- Zone SHA-256: `1a99e105092230f8620f301edcca7f80d3080642ff404d28ed957d3fa222c8ed`
- Retrieved: 2026-08-09
- Terms: https://opendata.cityofnewyork.us/overview/#termsofuse

The committed fixture contains **35 trip rows and seven lookup rows**. The full
external-cache rehearsal instead contains 2,964,606 trip rows and 265 lookup
rows; those volumes are distinct and must not be combined in benchmark claims.

The fixture is `HISTORICAL`. Tests replay it under an accelerated clock as
`LIVE_REPLAYED`; neither label means current traffic. TLC states that it did not
create the vendor-submitted trip data and does not guarantee its accuracy.
