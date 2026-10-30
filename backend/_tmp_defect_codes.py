import re
from collections import Counter

from database import SessionLocal
from sqlalchemy import text

db = SessionLocal()
rows = db.execute(
    text(
        """
        select defect_detail, defect_summary, bad_point_qty, count(*) n
        from aoi_board_results
        where defect_detail is not null and defect_detail <> ''
        group by 1, 2, 3
        order by n desc
        limit 20
        """
    )
).fetchall()
for r in rows:
    print(r)

c = Counter()
rows2 = db.execute(
    text(
        "select defect_detail from aoi_board_results "
        "where defect_detail is not null and defect_detail <> '' limit 200"
    )
).fetchall()
for (d,) in rows2:
    for p in re.split(r"[,;，；]", d or ""):
        p = p.strip()
        m = re.match(r"^(.+)_(\d+)$", p)
        if m:
            c[m.group(2)] += 1
        elif p:
            c["raw:" + p[:30]] += 1
print("code counts", c.most_common(30))
db.close()
