"""Two dough seals and one synthetic paired-study protocol."""
def seed(conn):
    conn.execute("INSERT INTO press_inserts(code,label,mold_family) VALUES "
                 "('PRESS-A','Plain pastry insert','MOULD-9'),('PRESS-B','Fine-textured insert','MOULD-9') "
                 "ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO dough_batches(code,knead_slip,rested_minutes) VALUES "
                 "('DOUGH-18','KNEAD-AM',32),('DOUGH-19','KNEAD-NOON',33) ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO release_studies(code,alternative,baseline,release_seconds) "
                 "VALUES ('STUDY-Q2','PRESS-B','PRESS-A',18) ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO mass_bands(study,code,min_g,max_g) VALUES "
                 "('STUDY-Q2','G36-40',36,40),('STUDY-Q2','G41-45',41,45) ON CONFLICT DO NOTHING")
