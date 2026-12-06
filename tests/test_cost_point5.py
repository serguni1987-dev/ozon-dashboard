"""Point5: cost import and cost coverage tests; synthetic data only."""
import importlib.util,io,sqlite3,sys,tempfile,types,unittest
from contextlib import redirect_stdout
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'unitka'
PKG='_point5_tests';pkg=types.ModuleType(PKG);pkg.__path__=[str(ROOT)];sys.modules[PKG]=pkg
def load(name):
    spec=importlib.util.spec_from_file_location(PKG+'.'+name,ROOT/(name+'.py'));m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m);return m
ci=load('cost_import');lc=load('load_costs');cov=load('cost_coverage')
H='offer_id;sku;name;category_l2;cost_price;date_from;cost_price_new;date_from_new\r\n'
SCHEMA="CREATE TABLE product_cost_history(id INTEGER PRIMARY KEY AUTOINCREMENT,sku INTEGER NOT NULL,date_from TEXT NOT NULL,cost_price REAL NOT NULL,source TEXT DEFAULT 'manual',created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(sku,date_from))"
def parse(body,header=H):return ci.parse_cost_csv(header+body)
def codes(r):return [i['code'] for i in r['issues']]
class Parse(unittest.TestCase):
    def test_dotted_date_normalised(self):
        r=parse('A;1;n;c;5337.00;01.01.2026;;\r\n');self.assertEqual((r['records'][0]['date_from'],r['records'][0]['cost_price']),('2026-01-01',5337.0))
    def test_iso_date_accepted(self):self.assertEqual(parse('A;1;n;c;10;2026-02-03;;\r\n')['records'][0]['date_from'],'2026-02-03')
    def test_blank_date_defaults_and_reports(self):
        r=parse('A;1;n;c;10;;;\r\n');self.assertEqual(r['records'][0]['date_from'],'2026-01-01');self.assertIn('DEFAULTED_DATE',codes(r))
    def test_invalid_date_rejects_base(self):
        r=parse('A;1;n;c;10;31.02.2026;;\r\n');self.assertEqual(r['records'],[]);self.assertIn('INVALID_DATE',codes(r))
    def test_ambiguous_date_rejected(self):self.assertEqual(parse('A;1;n;c;10;1/2/2026;;\r\n')['records'],[])
    def test_no_sku_reported_with_offer(self):
        r=parse('OFF;;;;1000;;;\r\n');self.assertEqual(r['records'],[]);self.assertEqual((r['issues'][0]['code'],r['issues'][0]['offer_id']),('NO_SKU','OFF'))
    def test_invalid_sku(self):self.assertIn('INVALID_SKU',codes(parse('A;12x;n;c;10;01.01.2026;;\r\n')))
    def test_money_formats(self):
        for raw,exp in (('1 234,50',1234.5),('1234.5',1234.5),('1\xa0234,5',1234.5)):self.assertEqual(parse('A;1;n;c;%s;01.01.2026;;\r\n'%raw)['records'][0]['cost_price'],exp)
    def test_bad_costs_rejected(self):
        for raw in ('0','-5','abc','nan','inf',''):
            r=parse('A;1;n;c;%s;01.01.2026;;\r\n'%raw);self.assertEqual(r['records'],[],raw)
    def test_new_price_loaded_with_date(self):
        r=parse('A;1;n;c;100;01.01.2026;120;15.03.2026\r\n');self.assertEqual([(x['date_from'],x['cost_price'],x['kind']) for x in r['records']],[('2026-01-01',100.0,'base'),('2026-03-15',120.0,'new')])
    def test_new_price_without_date_not_loaded(self):
        r=parse('A;1;n;c;100;01.01.2026;120;\r\n');self.assertEqual(len(r['records']),1);self.assertIn('INCOMPLETE_NEW_PRICE',codes(r))
    def test_new_date_without_price_not_loaded(self):self.assertIn('INCOMPLETE_NEW_PRICE',codes(parse('A;1;n;c;100;01.01.2026;;15.03.2026\r\n')))
    def test_new_date_not_after_base(self):
        r=parse('A;1;n;c;100;01.03.2026;120;01.03.2026\r\n');self.assertEqual(len(r['records']),1);self.assertIn('NEW_DATE_NOT_AFTER_BASE',codes(r))
    def test_same_duplicate_ignored(self):
        r=parse('A;1;n;c;100;01.01.2026;;\r\nB;1;n;c;100;2026-01-01;;\r\n');self.assertEqual(len(r['records']),1);self.assertIn('DUPLICATE_SAME',codes(r))
    def test_conflicting_duplicate_not_loaded_even_with_third_row(self):
        r=parse('A;1;n;c;100;01.01.2026;;\r\nB;1;n;c;110;01.01.2026;;\r\nC;1;n;c;100;01.01.2026;;\r\n');self.assertEqual(r['records'],[]);self.assertIn('CONFLICT',codes(r))
    def test_missing_required_column(self):
        with self.assertRaises(ci.CostCsvError):ci.parse_cost_csv('offer_id;name\r\nA;n\r\n')
    def test_columns_found_by_name_not_position(self):
        r=ci.parse_cost_csv('date_from;cost_price;sku\r\n01.01.2026;77;5\r\n');self.assertEqual(r['records'][0]['sku'],5)
    def test_empty_file(self):
        with self.assertRaises(ci.CostCsvError):ci.parse_cost_csv('')
    def test_blank_lines_ignored(self):self.assertEqual(parse('\r\n;;;;;;;\r\n')['rows'],0)
class Plan(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.execute(SCHEMA);self.addCleanup(self.c.close)
    def rec(self,sku,day,cost):return {'sku':sku,'date_from':day,'cost_price':cost,'kind':'base','line':2}
    def test_insert_update_same(self):
        self.c.execute("INSERT INTO product_cost_history(sku,date_from,cost_price) VALUES(1,'2026-01-01',10),(2,'2026-01-01',20)")
        p=ci.plan_changes(self.c.cursor(),[self.rec(1,'2026-01-01',10),self.rec(2,'2026-01-01',21),self.rec(3,'2026-01-01',30)])
        self.assertEqual((len(p['inserts']),len(p['updates']),p['same']),(1,1,1));self.assertEqual(p['updates'][0]['old_cost'],20)
    def test_existing_non_iso_reported_not_changed(self):
        self.c.execute("INSERT INTO product_cost_history(sku,date_from,cost_price) VALUES(1,'01.01.2026',10)")
        p=ci.plan_changes(self.c.cursor(),[self.rec(1,'2026-01-01',10)]);self.assertEqual((p['existing_non_iso_rows'],len(p['inserts'])),(1,1))
    def test_apply_does_not_touch_unchanged_rows(self):
        self.c.execute("INSERT INTO product_cost_history(sku,date_from,cost_price,created_at) VALUES(1,'2026-01-01',10,'old')")
        p=ci.plan_changes(self.c.cursor(),[self.rec(1,'2026-01-01',10),self.rec(2,'2026-01-01',5)]);ci.apply_changes(self.c,p,'now')
        self.assertEqual(self.c.execute("SELECT created_at FROM product_cost_history WHERE sku=1").fetchone()[0],'old');self.assertEqual(self.c.execute("SELECT source FROM product_cost_history WHERE sku=2").fetchone()[0],'csv')
class Loader(unittest.TestCase):
    def setUp(self):
        self.d=Path(tempfile.mkdtemp());self.db=self.d/'t.db';self.csv=self.d/'c.csv'
        c=sqlite3.connect(self.db);c.execute(SCHEMA);c.execute("INSERT INTO product_cost_history(sku,date_from,cost_price,source) VALUES(1,'2026-01-01',100,'csv')");c.commit();c.close()
        self.csv.write_text(H+'A;1;n;c;100;01.01.2026;;\r\nB;2;n;c;50;01.01.2026;55;01.03.2026\r\nC;;;;9;;;\r\n',encoding='utf-8-sig')
    def rows(self):
        c=sqlite3.connect(self.db);r=c.execute("SELECT sku,date_from,cost_price FROM product_cost_history ORDER BY 1,2").fetchall();c.close();return r
    def run_load(self,**k):
        buf=io.StringIO()
        with redirect_stdout(buf):n=lc.load_costs(self.csv,self.db,**k)
        return n,buf.getvalue()
    def test_dry_run_changes_nothing(self):
        before=self.rows();n,out=self.run_load(dry_run=True);self.assertEqual((n,self.rows()),(3-1,before));self.assertIn('ПРОБНЫЙ',out)
    def test_dry_run_database_read_only(self):
        self.db.chmod(0o444);before=self.rows();self.run_load(dry_run=True);self.assertEqual(self.rows(),before)
    def test_apply_adds_iso_rows_without_duplicates(self):
        self.run_load();self.assertEqual(self.rows(),[(1,'2026-01-01',100.0),(2,'2026-01-01',50.0),(2,'2026-03-01',55.0)])
    def test_second_run_is_idempotent(self):
        self.run_load();n,_=self.run_load();self.assertEqual(n,0);self.assertEqual(len(self.rows()),3)
    def test_price_update_applies(self):
        self.csv.write_text(H+'A;1;n;c;120;01.01.2026;;\r\n',encoding='utf-8-sig');n,_=self.run_load();self.assertEqual((n,self.rows()[0][2]),(1,120.0))
    def test_missing_csv_returns_zero(self):
        self.csv.unlink();self.assertEqual(self.run_load()[0],0)
    def test_bad_header_returns_zero_without_change(self):
        self.csv.write_text('x;y\r\n1;2\r\n');before=self.rows();self.assertEqual(self.run_load()[0],0);self.assertEqual(self.rows(),before)
    def test_summary_reports_reasons(self):self.assertIn('NO_SKU',self.run_load(dry_run=True)[1])
class Coverage(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.executescript("CREATE TABLE product_cost_history(sku INTEGER,date_from TEXT,cost_price REAL);CREATE TABLE monthly_realization_rows(month TEXT,sku INTEGER,quantity REAL,raw_json TEXT);")
        self.addCleanup(self.c.close)
    LATEST="SELECT sku, cost_price FROM product_cost_history WHERE (sku, date_from) IN (SELECT sku, MAX(date_from) FROM product_cost_history GROUP BY sku)"
    def gaps(self,rows=(),a='2026-01-01',b='2026-03-01',months=None):
        mb=months or (lambda x,y:[('2026-01','2026-01-01','2026-02-01'),('2026-02','2026-02-01','2026-03-01')])
        return cov.cost_gaps(self.c.cursor(),a,b,lambda cur,x,y:iter(rows),lambda s:int(s),mb,self.LATEST)
    def test_no_gap_when_cost_present(self):
        self.c.execute("INSERT INTO product_cost_history VALUES(1,'2026-01-01',10)");self.c.execute("INSERT INTO monthly_realization_rows VALUES('2026-01',1,2,'{}')");self.assertFalse(self.gaps()['has_gap'])
    def test_closed_month_missing_cost(self):
        self.c.execute("INSERT INTO monthly_realization_rows VALUES('2026-01',9,2,'{}')");g=self.gaps();self.assertEqual((g['has_gap'],g['monthly_closed_gap']),(True,{'9':2.0}))
    def test_zero_cost_is_gap(self):
        self.c.execute("INSERT INTO product_cost_history VALUES(9,'2026-01-01',0)");self.c.execute("INSERT INTO monthly_realization_rows VALUES('2026-01',9,1,'{}')");self.assertTrue(self.gaps()['has_gap'])
    def test_fully_returned_quantity_not_gap(self):
        self.c.execute("INSERT INTO monthly_realization_rows VALUES('2026-01',9,1,'{\"return_commission\":{\"quantity\":1}}')");self.assertFalse(self.gaps()['has_gap'])
    def test_open_month_daily_missing_cost(self):
        rows=[{'date':'2026-02-10','sku':7,'accrued_category':'POSTING','sale_price':100,'quantity':3}];g=self.gaps(rows,months=lambda a,b:[]);self.assertEqual(g['daily_open_gap'],{'7':3.0})
    def test_closed_month_daily_rows_ignored(self):
        self.c.execute("INSERT INTO monthly_realization_rows VALUES('2026-01',1,1,'{}')");self.c.execute("INSERT INTO product_cost_history VALUES(1,'2026-01-01',5)")
        rows=[{'date':'2026-01-10','sku':7,'accrued_category':'POSTING','sale_price':100,'quantity':3}];self.assertFalse(self.gaps(rows)['has_gap'])
    def test_non_posting_ignored(self):
        rows=[{'date':'2026-02-10','sku':7,'accrued_category':'ITEM','sale_price':100,'quantity':3}];self.assertFalse(self.gaps(rows,months=lambda a,b:[])['has_gap'])
    def test_negative_sale_nets_to_zero(self):
        rows=[{'date':'2026-02-10','sku':7,'accrued_category':'POSTING','sale_price':100,'quantity':1},{'date':'2026-02-11','sku':7,'accrued_category':'POSTING','sale_price':-100,'quantity':1}];self.assertFalse(self.gaps(rows,months=lambda a,b:[])['has_gap'])
    def test_read_only_queries(self):
        self.c.commit();self.c.execute('PRAGMA query_only=ON');n=self.c.total_changes;self.gaps();self.assertEqual(n,self.c.total_changes)
if __name__=='__main__':unittest.main()
