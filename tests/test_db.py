

def test_postgres_params_skip_quoted_literals():
    from common.db import Tx

    t = Tx(None, "postgres")
    sql = t._sql("SELECT * FROM offers WHERE session_key = 'DRV010:SHP1010' AND x = :x AND y LIKE 'a%' AND z::text = :z")
    assert sql == ("SELECT * FROM offers WHERE session_key = 'DRV010:SHP1010' AND x = %(x)s AND y LIKE 'a%%' "
                   "AND z::text = %(z)s")
    assert t._sql("SELECT 'it''s :not' AS a, :p") == "SELECT 'it''s :not' AS a, %(p)s"
