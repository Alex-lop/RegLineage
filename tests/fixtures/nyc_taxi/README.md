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

The committed benchmark binding is:

- fixture manifest SHA-256: `41ca42289c55c232c8c39f9606b2829cd3c904572b3664d51600f1c0a1c8ed86`
- projected trip fixture SHA-256: `519b4dc6f95fb79e6566a8283ad2e16bccf7556397027d7991126d7d8e7427b5`
- projected lookup fixture SHA-256: `7cd699d80990bdc120bb714bf7a8fa65e54e69317029bfb13c022ed47dd2e8e7`

Agent 6 used this `OFFLINE_REAL_FIXTURE` for five independent complete repairs;
all five passed. Its 30 enforcement timings used a separate local in-memory
monitoring gateway and durable stores, not these row volumes or live GMS.

The fixture is `HISTORICAL`. Tests replay it under an accelerated clock as
`LIVE_REPLAYED`; neither label means current traffic. TLC states that it did not
create the vendor-submitted trip data and does not guarantee its accuracy.
