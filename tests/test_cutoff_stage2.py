"""Point4 dates stage 2: historical cutoff for core receivables and Ozon inflows."""
import ast,sqlite3,unittest,logging
from datetime import date
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'unitka'
def pick(name,fn):
    for n in ast.parse((ROOT/name).read_text(encoding='utf-8-sig')).body:
        if isinstance(n,ast.FunctionDef) and n.name==fn:return n
    raise AssertionError(fn)
SCHEMA="""
CREATE TABLE balance_periods(period_begin TEXT,period_end TEXT,end_balance REAL);
CREATE TABLE finance_transactions(date TEXT,amount REAL);
CREATE TABLE finance_payouts(date TEXT,amount REAL);
INSERT INTO balance_periods VALUES('2026-09-01','2026-09-30',100);
INSERT INTO balance_periods VALUES('2026-10-01','2026-10-31',200);
INSERT INTO balance_periods VALUES('2026-11-01','2026-11-15',NULL);
INSERT INTO finance_transactions VALUES('2026-09-30',50),('2026-10-01',70);
INSERT INTO finance_payouts VALUES('2026-09-30',10),('2026-10-31',20),('2026-11-01',30),('2025-12-31',5);
"""
class Conn:
    def __init__(self,c):self.c=c;self.closed=False
    def cursor(self):return self.c.cursor()
    def close(self):self.closed=True
class Cur:
    def __init__(self):self.calls=0
    def execute(self,*a):self.calls+=1
class Stage2(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.executescript(SCHEMA);self.addCleanup(self.db.close)
        self.conn=Conn(self.db);self.opens=0
        def connect():self.opens+=1;return self.conn
        self.ns={'date':date,'log':logging.getLogger('t'),'connect':connect}
        exec(compile(ast.Module(body=[pick('finance_core.py','_one'),pick('finance_core.py','receivables'),pick('calc_cashflow.py','get_ozon_inflows')],type_ignores=[]),'stage2','exec'),self.ns)
    def rec(self,*a,**k):return self.ns['receivables'](self.db.cursor(),*a,**k)
    def test_legacy_latest_known(self):self.assertEqual(self.rec(),200)
    def test_historical_balance(self):self.assertEqual(self.rec(as_of='2026-09-30'),100)
    def test_cutoff_day_included(self):self.assertEqual(self.rec(as_of='2026-10-31'),200)
    def test_null_does_not_hide_known(self):self.assertEqual(self.rec(as_of='2026-11-16'),200)
    def test_true_zero_kept(self):
        self.db.execute("UPDATE balance_periods SET end_balance=0 WHERE period_end='2026-10-31'");self.assertEqual(self.rec(as_of='2026-11-16'),0)
    def test_fallback_uses_cutoff(self):
        self.db.execute('DELETE FROM balance_periods');self.assertEqual(self.rec(as_of='2026-09-30'),50-10-5)
    def test_fallback_legacy_all_rows(self):
        self.db.execute('DELETE FROM balance_periods');self.assertEqual(self.rec(),120-65)
    def test_invalid_date_before_queries(self):
        cur=Cur()
        with self.assertRaises(ValueError):self.ns['receivables'](cur,as_of='2026-02-30')
        self.assertEqual(cur.calls,0)
    def test_noncanonical_and_non_string(self):
        for bad in ['20260930',20260930,'']:
            with self.assertRaises(ValueError):self.rec(as_of=bad)
    def test_inflows_legacy_year(self):self.assertEqual(self.ns['get_ozon_inflows'](2026),{9:10,10:20,11:30})
    def test_inflows_cutoff_includes_end_day(self):self.assertEqual(self.ns['get_ozon_inflows'](2026,as_of='2026-10-31'),{9:10,10:20})
    def test_inflows_cutoff_before_year(self):self.assertEqual(self.ns['get_ozon_inflows'](2026,as_of='2025-12-31'),{})
    def test_inflows_later_cutoff_does_not_cut(self):self.assertEqual(self.ns['get_ozon_inflows'](2026,as_of='2027-01-31'),{9:10,10:20,11:30})
    def test_inflows_timestamp_end_day(self):
        self.db.execute("INSERT INTO finance_payouts VALUES('2026-10-31T23:59:00',7)");self.assertEqual(self.ns['get_ozon_inflows'](2026,as_of='2026-10-31')[10],27)
    def test_inflows_invalid_before_connect(self):
        with self.assertRaises(ValueError):self.ns['get_ozon_inflows'](2026,as_of='2026-13-01')
        self.assertEqual(self.opens,0)
    def test_inflows_connection_closed(self):self.ns['get_ozon_inflows'](2026,as_of='2026-09-30');self.assertTrue(self.conn.closed)
    def test_inflows_connection_closed_on_error(self):
        self.db.execute('DROP TABLE finance_payouts')
        with self.assertRaises(sqlite3.Error):self.ns['get_ozon_inflows'](2026)
        self.assertTrue(self.conn.closed)
if __name__=='__main__':unittest.main()
