"""Point4 dated-stock tests; no production module imports or external services."""
import ast,importlib.util,sqlite3,sys,types,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'unitka'
PACKAGE='_point4_stock_dates_tests'
package=types.ModuleType(PACKAGE);package.__path__=[str(ROOT)];sys.modules[PACKAGE]=package
spec=importlib.util.spec_from_file_location(PACKAGE+'.stock_dates',ROOT/'stock_dates.py')
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
SCHEMA="""
CREATE TABLE stock_daily(date TEXT,sku TEXT,fbo_present REAL,fbs_present REAL);
CREATE TABLE product_cost_history(sku TEXT,date_from TEXT,cost_price REAL);
CREATE TABLE realization_daily(date TEXT,sku TEXT,quantity REAL,is_return INT);
INSERT INTO stock_daily VALUES('2026-09-30','1',10,0),('2026-10-31','1',20,0);
INSERT INTO product_cost_history VALUES('1','2026-01-01',2),('1','2026-10-01',3),('1','2026-11-01',100);
INSERT INTO realization_daily VALUES('2026-09-30','1',1,0),('2026-10-01','1',100,0);
"""
def selected(filename,names):
    nodes=[n for n in ast.parse((ROOT/filename).read_text(encoding='utf-8-sig')).body if isinstance(n,ast.FunctionDef) and n.name in names]
    return ast.Module(body=nodes,type_ignores=[])
class Conn:
    def __init__(self,c):self.c=c;self.closed=False
    def cursor(self):return self.c.cursor()
    def close(self):self.closed=True
class StockDatesTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.executescript(SCHEMA);self.addCleanup(self.c.close)
    def stock(self,end='2026-09-30'):return m.stock_as_of(self.c.cursor(),end)
    def goods(self,end='2026-09-30'):return m.goods_as_of(self.c.cursor(),end)
    def test_exact_stock_date(self):self.assertEqual(self.stock()['actual_stock_date'],'2026-09-30')
    def test_future_stock_excluded(self):self.assertEqual(self.stock()['value'],20)
    def test_future_cost_excluded(self):self.assertEqual(self.stock('2026-10-31')['value'],60)
    def test_older_stock_date_exposed(self):
        v=self.stock('2026-10-15');self.assertEqual((v['actual_stock_date'],v['status']),('2026-09-30','OLDER_SNAPSHOT'))
    def test_cost_is_as_of_stock_day_not_request(self):self.assertEqual(self.stock('2026-10-15')['value'],20)
    def test_absent_stock_is_unknown(self):
        v=self.stock('2026-01-01');self.assertIsNone(v['value']);self.assertEqual(v['status'],'NO_STOCK_SNAPSHOT')
    def test_absent_stock_goods_empty_with_marker(self):
        v=self.goods('2026-01-01');self.assertEqual(v['rows'],[]);self.assertEqual(v['status'],'NO_STOCK_SNAPSHOT')
    def test_true_zero_stock_known(self):
        self.c.execute("UPDATE stock_daily SET fbo_present=0 WHERE date='2026-09-30'");self.assertEqual(self.stock()['value'],0)
    def test_missing_cost_unknown(self):
        self.c.execute('DELETE FROM product_cost_history');self.assertIsNone(self.stock()['value'])
    def test_null_latest_cost_not_replaced_by_old(self):
        self.c.execute("INSERT INTO product_cost_history VALUES('1','2026-09-29',NULL)");self.assertIsNone(self.stock()['value'])
    def test_zero_cost_not_null(self):
        self.c.execute('UPDATE product_cost_history SET cost_price=0');self.assertEqual(self.stock()['value'],0)
    def test_negative_cost_unknown(self):
        self.c.execute('UPDATE product_cost_history SET cost_price=-1');self.assertIsNone(self.stock()['value'])
    def test_duplicate_latest_cost_unknown(self):
        self.c.execute("INSERT INTO product_cost_history VALUES('1','2026-01-01',4)");self.assertIsNone(self.stock()['value'])
    def test_invalid_qty_unknown(self):
        self.c.execute('UPDATE stock_daily SET fbo_present=NULL');self.assertIsNone(self.stock()['value'])
    def test_negative_qty_unknown(self):
        self.c.execute('UPDATE stock_daily SET fbo_present=-1');self.assertIsNone(self.stock()['value'])
    def test_no_future_sales(self):self.assertEqual(self.goods()['rows'][0]['sold_30d'],1)
    def test_older_snapshot_does_not_use_later_sales(self):self.assertEqual(self.goods('2026-10-15')['rows'][0]['sold_30d'],1)
    def test_returns_excluded(self):
        self.c.execute("INSERT INTO realization_daily VALUES('2026-09-30','1',99,1)");self.assertEqual(self.goods()['rows'][0]['sold_30d'],1)
    def test_timestamp_final_day_included(self):
        self.c.execute("INSERT INTO realization_daily VALUES('2026-09-30T23:59:59','1',2,0)");self.assertEqual(self.goods()['rows'][0]['sold_30d'],3)
    def test_lower_bound_and_divisor_exposed(self):
        v=self.goods();self.assertEqual((v['sales_window_start'],v['sales_window_end'],v['sales_day_divisor']),('2026-08-31','2026-09-30',30))
    def test_no_sales_not_proven_dead_stock(self):
        self.c.execute('DELETE FROM realization_daily');r=self.goods()['rows'][0];self.assertEqual(r['status'],'NO_RECORDED_SALES');self.assertIsNone(r['days'])
    def test_null_sales_unknown(self):
        self.c.execute('UPDATE realization_daily SET quantity=NULL');self.assertIsNone(self.goods()['rows'][0]['sold_30d'])
    def test_no_external_completeness_claim(self):self.assertFalse(self.goods()['external_completeness_verified']);self.assertFalse(self.goods()['sales_completeness_verified'])
    def test_readonly_queries(self):
        self.c.commit();self.c.execute('PRAGMA query_only=ON');n=self.c.total_changes;self.goods();self.assertEqual(n,self.c.total_changes)
    def test_invalid_date_before_sql(self):
        class Cur:
            def execute(self,*args):raise AssertionError('SQL before date validation')
        with self.assertRaises(ValueError):m.stock_as_of(Cur(),'2026-02-30')
    def test_noncanonical_date_rejected(self):
        with self.assertRaises(ValueError):self.stock('20260930')
    def test_non_string_date_rejected(self):
        with self.assertRaises(ValueError):self.stock(None)
    def test_row_factory_supported(self):self.c.row_factory=sqlite3.Row;self.assertEqual(self.stock()['value'],20)
    def test_inventory_core_delegates(self):
        ns={'__package__':PACKAGE};exec(compile(selected('finance_core.py',{'inventory_value'}),'core','exec'),ns);self.assertEqual(ns['inventory_value'](self.c.cursor(),as_of='2026-09-30'),20)
    def test_goods_wrapper_metadata_and_close(self):
        h=Conn(self.c);ns={'__package__':PACKAGE,'connect':lambda:h};exec(compile(selected('calc_money_in_goods.py',{'build','build_as_of'}),'goods','exec'),ns)
        v=ns['build_as_of']('2026-09-30');self.assertEqual(v['actual_stock_date'],'2026-09-30');self.assertTrue(h.closed)
    def test_goods_wrapper_invalid_before_connect(self):
        def connect():raise AssertionError('connection before validation')
        ns={'__package__':PACKAGE,'connect':connect};exec(compile(selected('calc_money_in_goods.py',{'build_as_of'}),'goods','exec'),ns)
        with self.assertRaises(ValueError):ns['build_as_of']('2026-02-30')
    def test_goods_optional_asof_routes_rows(self):
        h=Conn(self.c);ns={'__package__':PACKAGE,'connect':lambda:h};exec(compile(selected('calc_money_in_goods.py',{'build','build_as_of'}),'goods','exec'),ns)
        self.assertEqual(ns['build'](as_of='2026-09-30')[0]['sold_30d'],1)
    def test_core_missing_snapshot_none(self):
        ns={'__package__':PACKAGE};exec(compile(selected('finance_core.py',{'inventory_value'}),'core','exec'),ns);self.assertIsNone(ns['inventory_value'](self.c.cursor(),as_of='2026-01-01'))

    def test_legacy_goods_excludes_future_sales(self):
        from datetime import datetime,timedelta
        self.c.execute("DELETE FROM stock_daily WHERE date>'2026-09-30'");self.c.row_factory=sqlite3.Row
        h=Conn(self.c);env={'__package__':PACKAGE,'connect':lambda:h,'datetime':datetime,'timedelta':timedelta}
        exec(compile(selected('calc_money_in_goods.py',{'build','build_as_of'}),'goods','exec'),env)
        self.assertEqual(env['build']()[0]['sold_30d'],1)
    def test_nonfinite_qty_not_serialized(self):
        import json
        self.c.execute('UPDATE stock_daily SET fbo_present=1e308,fbs_present=1e308')
        v=self.goods();self.assertIsNone(v['value']);json.dumps(v,allow_nan=False)

if __name__=='__main__':unittest.main()
