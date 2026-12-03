"""Second profiling pass (stage 4): messiness the agent's prompt does NOT mention.

Read-only over data/taxi.duckdb; output saved to docs/data_quirks.txt. The eval's edge cases are
picked from what this prints, so they test real properties of the data, not invented ones.
"""

import duckdb

CHECKS = [
    ("exact duplicate rows (all 19 columns equal), extra copies",
     "SELECT (SELECT count(*) FROM trips) - (SELECT count(*) FROM (SELECT DISTINCT * FROM trips))"),
    ("zones whose name mentions an airport", "SELECT * FROM zones WHERE Zone ILIKE '%airport%' ORDER BY 1"),
    ("Airport_fee values", "SELECT Airport_fee, count(*) FROM trips GROUP BY 1 ORDER BY 2 DESC"),
    ("Airport_fee > 0 with a pickup outside JFK (132) and LaGuardia (138)",
     "SELECT count(*) FROM trips WHERE Airport_fee > 0 AND PULocationID NOT IN (132, 138)"),
    ("congestion_surcharge values", "SELECT congestion_surcharge, count(*) FROM trips GROUP BY 1 ORDER BY 2 DESC"),
    ("negative values: extra, mta_tax, tip, tolls, improvement, congestion, airport",
     "SELECT count(*) FILTER (extra < 0), count(*) FILTER (mta_tax < 0), count(*) FILTER (tip_amount < 0), "
     "count(*) FILTER (tolls_amount < 0), count(*) FILTER (improvement_surcharge < 0), "
     "count(*) FILTER (congestion_surcharge < 0), count(*) FILTER (Airport_fee < 0) FROM trips"),
    ("cash trips (payment_type 2): count, with tip > 0, average tip",
     "SELECT count(*), count(*) FILTER (tip_amount > 0), avg(tip_amount) FROM trips WHERE payment_type = 2"),
    ("passenger_count distribution", "SELECT passenger_count, count(*) FROM trips GROUP BY 1 ORDER BY 1"),
    ("duration: max, over 1 day, exactly zero",
     "SELECT max(tpep_dropoff_datetime - tpep_pickup_datetime), "
     "count(*) FILTER (tpep_dropoff_datetime - tpep_pickup_datetime > INTERVAL 1 DAY), "
     "count(*) FILTER (tpep_dropoff_datetime = tpep_pickup_datetime) FROM trips"),
    ("trips whose dropoff zone is missing from zones",
     "SELECT count(*) FROM trips t WHERE NOT EXISTS (SELECT 1 FROM zones z WHERE z.LocationID = t.DOLocationID)"),
    ("extremes: max fare, min fare, max total, max distance, max tip",
     "SELECT max(fare_amount), min(fare_amount), max(total_amount), max(trip_distance), max(tip_amount) FROM trips"),
    ("VendorID 6 trips by payment_type (count, non-null passenger_count)",
     "SELECT payment_type, count(*), count(passenger_count) FROM trips WHERE VendorID = 6 GROUP BY 1 ORDER BY 1"),
    ("trips picked up in January that end in February",
     "SELECT count(*) FROM trips WHERE tpep_pickup_datetime >= '2024-01-01' AND tpep_pickup_datetime < '2024-02-01' "
     "AND tpep_dropoff_datetime >= '2024-02-01'"),
    ("store_and_fwd_flag by VendorID", "SELECT VendorID, store_and_fwd_flag, count(*) FROM trips GROUP BY ALL ORDER BY ALL"),
    ("fare_amount = 0, total_amount = 0",
     "SELECT count(*) FILTER (fare_amount = 0), count(*) FILTER (total_amount = 0) FROM trips"),
    ("total_amount differs from the sum of its parts by more than 1 cent (NULL parts as 0)",
     "SELECT count(*) FILTER (abs(total_amount - (fare_amount + extra + mta_tax + tip_amount + tolls_amount + "
     "improvement_surcharge + coalesce(congestion_surcharge, 0) + coalesce(Airport_fee, 0))) > 0.01) FROM trips"),
    ("RatecodeID 99 trips by payment_type", "SELECT payment_type, count(*) FROM trips WHERE RatecodeID = 99 GROUP BY 1 ORDER BY 1"),
]


def main() -> None:
    con = duckdb.connect("data/taxi.duckdb", read_only=True)
    for label, sql in CHECKS:
        print(f"{label}: {con.execute(sql).fetchall()}")


if __name__ == "__main__":
    main()
