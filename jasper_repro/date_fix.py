"""Task 1: shift CH-benCHmark date columns in DB `ch` into the authors' date window.

Evidence for the authors' data (dev/estimator/ch_columns_ranges_meta.py + ch_partition_meta.py,
4 warehouses):
  o_entry_d, ol_delivery_d range = [2024-10-23 17:03:47, 2024-11-06 15:15:03]
  4 equal-width buckets over that range:
    o_entry_d     : [62012, 61956, 525, 545]
    ol_delivery_d : [437420, 438568, 4465, 4609]   (rest NULL = undelivered)
    h_date        : [123883, 0, 0, 1030]  (range ends 2024-11-01 15:15:05)
  => the initially loaded orders/order lines are spread evenly over the first two buckets
     (2024-10-23 17:03:47 .. 2024-10-30 16:09:25), independent of o_id (delivered lines are
     split evenly too); a few hundred later rows came from OLTP runs; history rows all carry the
     load time.  The queries' constants ('2024-10-23 17:00', '2024-10-28 17:00', '2025-10-23 17:00')
     are the original CH-benCHmark constants (1999/2007/2012/2020) shifted into this window.

What we do (deterministic, no randomness):
  o_entry_d     = 2024-10-23 17:03:47 + (CRC32(w-d-o) mod 601538) seconds   (uniform over 7 days)
  ol_delivery_d = o_entry_d of the parent order, only where ol_delivery_d IS NOT NULL
                  (TPC-C/go-tpc loader semantics: delivered lines carry the order's entry time)
  h_date, c_since = 2024-10-23 17:03:47 (load time, as in the authors' metadata)
Resulting selectivity of `o_entry_d > '2024-10-28 17:00:00'` ~ 28%.
"""
import sys, time
import mysql.connector

DB = sys.argv[1] if len(sys.argv) > 1 else "ch"
BASE = "2024-10-23 17:03:47"
SPAN = 601538  # seconds from BASE to 2024-10-30 16:09:25 (end of bucket 2)


def main():
    c = mysql.connector.connect(host="127.0.0.1", port=4000, user="root", database=DB, autocommit=True)
    cur = c.cursor()
    t0 = time.time()
    cur.execute("SELECT MAX(w_id) FROM warehouse")
    nw = cur.fetchone()[0]          # step 3: any warehouse count (was range(1, 5) for the 4-wh `ch`)
    for w in range(1, nw + 1):
        cur.execute(f"UPDATE orders SET o_entry_d = TIMESTAMPADD(SECOND, CRC32(CONCAT_WS('-',o_w_id,o_d_id,o_id)) % {SPAN}, '{BASE}') WHERE o_w_id={w}")
        cur.execute(f"UPDATE history SET h_date = '{BASE}' WHERE h_w_id={w}")
        cur.execute(f"UPDATE customer SET c_since = '{BASE}' WHERE c_w_id={w}")
        for d in range(1, 11):
            cur.execute(f"""UPDATE order_line ol JOIN orders o ON o.o_w_id=ol.ol_w_id AND o.o_d_id=ol.ol_d_id AND o.o_id=ol.ol_o_id
                            SET ol.ol_delivery_d = o.o_entry_d
                            WHERE ol.ol_w_id={w} AND ol.ol_d_id={d} AND ol.ol_delivery_d IS NOT NULL""")
        print("warehouse", w, "done", round(time.time() - t0, 1), "s", flush=True)
    for t in ["orders", "order_line", "history", "customer"]:
        cur.execute(f"ANALYZE TABLE {t}")
    for q in ["SELECT MIN(o_entry_d), MAX(o_entry_d), AVG(o_entry_d > '2024-10-28 17:00:00') FROM orders",
              "SELECT COUNT(ol_delivery_d), AVG(ol_delivery_d > '2024-10-28 17:00:00'), SUM(ol_delivery_d >= '2024-10-23 17:00:00' AND ol_delivery_d < '2024-10-28 17:00:00') FROM order_line",
              "SELECT COUNT(*) FROM order_line ol JOIN orders o ON o.o_w_id=ol.ol_w_id AND o.o_d_id=ol.ol_d_id AND o.o_id=ol.ol_o_id WHERE ol.ol_delivery_d <> o.o_entry_d"]:
        cur.execute(q)
        print(q, "->", cur.fetchall())
    print("total", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
