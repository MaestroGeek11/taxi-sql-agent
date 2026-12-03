"""Profile the loaded data. Every "messy data" number in the docs comes from this script's output
(saved in docs/data_profile.txt). Run: uv run python scripts/profile_data.py"""

import duckdb

from taxi_sql_agent import config

con = duckdb.connect(str(config.DB_PATH), read_only=True)


def show(label: str, sql: str) -> None:
    rows = con.execute(sql).fetchall()
    value = rows[0][0] if len(rows) == 1 and len(rows[0]) == 1 else rows
    print(f"{label}: {value}")


show("trips rows", "SELECT count(*) FROM trips")
show("pickup time range", "SELECT min(tpep_pickup_datetime), max(tpep_pickup_datetime) FROM trips")
show(
    "pickups outside January 2024",
    "SELECT count(*) FROM trips WHERE tpep_pickup_datetime < '2024-01-01' "
    "OR tpep_pickup_datetime >= '2024-02-01'",
)
show("dropoff before pickup", "SELECT count(*) FROM trips WHERE tpep_dropoff_datetime < tpep_pickup_datetime")
for column in ("passenger_count", "RatecodeID", "store_and_fwd_flag", "congestion_surcharge", "Airport_fee"):
    show(f"null {column}", f"SELECT count(*) FROM trips WHERE {column} IS NULL")
show("passenger_count = 0", "SELECT count(*) FROM trips WHERE passenger_count = 0")
show("negative fare_amount", "SELECT count(*) FROM trips WHERE fare_amount < 0")
show("negative total_amount", "SELECT count(*) FROM trips WHERE total_amount < 0")
show("zero trip_distance", "SELECT count(*) FROM trips WHERE trip_distance = 0")
show("trip_distance over 100 miles", "SELECT count(*) FROM trips WHERE trip_distance > 100")
show("VendorID counts", "SELECT VendorID, count(*) FROM trips GROUP BY 1 ORDER BY 1")
show("payment_type counts", "SELECT payment_type, count(*) FROM trips GROUP BY 1 ORDER BY 1")
show("RatecodeID counts", "SELECT RatecodeID, count(*) FROM trips GROUP BY 1 ORDER BY 1")
show("store_and_fwd_flag counts", "SELECT store_and_fwd_flag, count(*) FROM trips GROUP BY 1 ORDER BY 1")
show(
    "pickup ids missing from zones",
    "SELECT count(*) FROM trips t WHERE NOT EXISTS (SELECT 1 FROM zones z WHERE z.LocationID = t.PULocationID)",
)
show("zones rows", "SELECT count(*) FROM zones")
show("zones 264 and 265", "SELECT * FROM zones WHERE LocationID IN (264, 265)")
show("zone names used by more than one id", "SELECT Zone, list(LocationID) FROM zones GROUP BY 1 HAVING count(*) > 1")
print("trips schema:", [(c[0], c[1]) for c in con.execute("DESCRIBE trips").fetchall()])
print("zones schema:", [(c[0], c[1]) for c in con.execute("DESCRIBE zones").fetchall()])
