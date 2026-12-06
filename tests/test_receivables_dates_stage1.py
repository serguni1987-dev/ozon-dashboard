"""Point4 dates stage 1; AST-selected build only, no publisher imports."""
import ast,sqlite3,unittest
from pathlib import Path

SOURCE=Path(__file__).resolve().parents[1]/'unitka'/'calc_receivables.py'
node=next(n for n in ast.parse(SOURCE.read_text(encoding='utf-8-sig')).body if isinstance(n,ast.FunctionDef) and n.name=='build')
SCHEMA="""
CREATE TABLE balance_periods(period_begin TEXT,period_end TEXT,end_balance REAL,fetched_at TEXT);
CREATE TABLE finance_transactions(operation_id TEXT,date TEXT,type TEXT,operation_type TEXT,amount REAL,posting_number TEXT,sku TEXT);
CREATE TABLE finance_payouts(date TEXT,amount REAL,period_from TEXT,period_to TEXT,status TEXT);
INSERT INTO balance_periods VALUES('2026-09-01','2026-09-30',100,'2026-10-01 01:00:00');
INSERT INTO balance_periods VALUES('2026-10-01','2026-10-31',200,'2026-11-01 01:00:00');
INSERT INTO finance_transactions VALUES('1','2026-09-30','accrual','POSTING',20,'a','1');
INSERT INTO finance_transactions VALUES('2','2026-10-01','accrual','POSTING',30,'b','1');
INSERT INTO finance_payouts VALUES('2026-08-31',3,'2026-08-01','2026-08-31','completed');
INSERT INTO finance_payouts VALUES('2026-09-30',5,'2026-09-01','2026-09-30','completed');
"""
class Borrowed:
    def __init__(self,con):self.con=con;self.closed=False
    def cursor(self):return self.con.cursor()
    def close(self):self.closed=True

class ReceivablesDatesStage1Tests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(':memory:');self.con.executescript(SCHEMA);self.addCleanup(self.con.close)
        self.handle=Borrowed(self.con);self.opens=0
        def connect():self.opens+=1;return self.handle
        self.ns={'connect':connect};exec(compile(ast.Module(body=[node],type_ignores=[]),str(SOURCE),'exec'),self.ns)
    def build(self,a='2026-09-01',b='2026-09-30'):return self.ns['build'](a,b)
    def test_historical_cutoff_and_legacy_fields(self):
        s,t,p=self.build();self.assertEqual({k:s[k] for k in ['accrued','paid','receivables','actual_period']},{'accrued':100,'paid':8,'receivables':100,'actual_period':'2026-09-30'})
    def test_final_day_included(self):self.assertEqual((len(self.build()[1]),len(self.build()[2])),(1,1))
    def test_single_day_allowed(self):self.assertEqual(len(self.build('2026-09-30','2026-09-30')[1]),1)
    def test_invalid_date_before_db(self):
        with self.assertRaises(ValueError):self.build('2026-02-01','2026-02-30')
        self.assertEqual(self.opens,0)
    def test_reversed_range_before_db(self):
        with self.assertRaises(ValueError):self.build('2026-10-01','2026-09-30')
        self.assertEqual(self.opens,0)
    def test_noncanonical_date_rejected(self):
        with self.assertRaises(ValueError):self.build('20260901','2026-09-30')
    def test_non_string_date_rejected(self):
        with self.assertRaises(ValueError):self.build(None,'2026-09-30')
    def test_null_latest_uses_previous_known(self):
        self.con.execute("UPDATE balance_periods SET end_balance=NULL WHERE period_end='2026-10-31'")
        s=self.build('2026-10-01','2026-10-31')[0];self.assertEqual((s['receivables'],s['actual_period']),(100,'2026-09-30'));self.assertFalse(s['balance_period_matches_requested'])
    def test_true_zero_not_skipped(self):
        self.con.execute("UPDATE balance_periods SET end_balance=0 WHERE period_end='2026-10-31'")
        s=self.build('2026-10-01','2026-10-31')[0];self.assertEqual(s['receivables'],0);self.assertTrue(s['balance_available'])
    def test_missing_balance_marker(self):
        s=self.build('2026-01-01','2026-01-31')[0];self.assertFalse(s['balance_available']);self.assertEqual(s['actual_period'],'нет данных');self.assertIsNone(s['balance_fetched_at'])
    def test_fetch_metadata_preserved(self):self.assertEqual(self.build()[0]['balance_fetched_at'],'2026-10-01 01:00:00')
    def test_nominal_period_after_fetch_flag(self):
        self.con.execute("UPDATE balance_periods SET fetched_at='2026-10-30 01:00:00' WHERE period_end='2026-10-31'")
        self.assertTrue(self.build('2026-10-01','2026-10-31')[0]['balance_fetched_before_period_end'])
    def test_invalid_fetch_not_treated_as_fresh(self):
        self.con.execute("UPDATE balance_periods SET fetched_at='unknown'")
        self.assertIsNone(self.build()[0]['balance_fetched_before_period_end'])
    def test_connection_closed(self):self.build();self.assertTrue(self.handle.closed)
    def test_readonly(self):
        self.con.commit();self.con.execute('PRAGMA query_only=ON');n=self.con.total_changes;self.build();self.assertEqual(self.con.total_changes,n)
    def test_missing_fetch_column_is_unknown(self):
        self.con.execute('ALTER TABLE balance_periods RENAME TO old_balance')
        self.con.execute('CREATE TABLE balance_periods(period_begin TEXT,period_end TEXT,end_balance REAL)')
        self.con.execute("INSERT INTO balance_periods VALUES('2026-09-01','2026-09-30',100)")
        s=self.build()[0];self.assertIsNone(s['balance_fetched_at']);self.assertIsNone(s['balance_fetched_before_period_end'])

if __name__=='__main__':unittest.main()
