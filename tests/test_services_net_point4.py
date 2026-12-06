"""Point 4: net other charges/adjustments. No API or publisher imports."""
import importlib.util,json,os,sqlite3,unittest
from pathlib import Path
from unitka.finance_core import ozon_pnl

SCHEMA="""
CREATE TABLE accruals(accrual_id INTEGER PRIMARY KEY,date TEXT,sku INTEGER,seller_price REAL,sale_price REAL,sale_commission REAL,bonus REAL,coinvestment REAL,accrued_category TEXT,raw_json TEXT);
CREATE TABLE finance_transactions(operation_id TEXT,date TEXT,type TEXT,operation_type TEXT,amount REAL);
CREATE TABLE monthly_reports(month TEXT,sale_price_sum REAL,bonus_sum REAL,coinvestment_sum REAL,gross_commission_sum REAL);
CREATE TABLE monthly_realization_rows(month TEXT,sku INTEGER,quantity INTEGER,raw_json TEXT);
CREATE TABLE product_cost_history(sku INTEGER,date_from TEXT,cost_price REAL);
INSERT INTO product_cost_history VALUES(1,'2026-01-01',30);
"""

class ServicesNetPoint4Tests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(':memory:');self.con.executescript(SCHEMA);self.ident=0
        self.addCleanup(self.con.close)

    def add(self,income=0,commission=0,net=0,day='2026-10-10',category='POSTING',quantity=1):
        self.ident+=1
        products=[{'sku':1,'quantity':quantity,'commission':{'seller_price':income,'sale_price':income,'sale_commission':-commission,'bonus':0,'coinvestment':0}}] if category=='POSTING' else []
        raw=json.dumps({'posting':{'products':products}})
        self.con.execute('INSERT INTO accruals VALUES(?,?,?,?,?,?,?,?,?,?)',(self.ident,day,1,income,income,-commission,0,0,category,raw))
        self.con.execute('INSERT INTO finance_transactions VALUES(?,?,?,?,?)',(str(self.ident),day,'accrual' if net>=0 else 'deduction',category,net))

    def pnl(self,start='2026-10-01',end='2026-11-01'):
        return ozon_pnl(self.con.cursor(),start,end)

    def test_exclusive_end_date(self):
        self.add(net=-7,day='2026-09-30',category='NON_ITEM')
        self.add(net=-2,day='2026-10-01',category='NON_ITEM')
        self.add(net=-3,day='2026-10-31',category='NON_ITEM')
        self.add(net=-11,day='2026-11-01',category='NON_ITEM')
        self.assertEqual(self.pnl()['services'],5)

    def test_partial_month_ignores_full_month_header(self):
        self.add(income=100,commission=10,net=80,day='2026-10-15')
        self.con.execute("INSERT INTO monthly_reports VALUES('2026-10',1000,0,0,-200)")
        p=self.pnl('2026-10-15','2026-10-16')
        self.assertEqual((p['income'],p['commission'],p['services']),(100,10,10))

    def test_closed_month_header_used(self):
        self.add(income=777,commission=77,net=80)
        self.con.execute("INSERT INTO monthly_reports VALUES('2026-10',100,0,0,-10)")
        p=self.pnl();self.assertEqual((p['income'],p['commission'],p['services']),(100,10,10))

    def test_product_quantity_is_not_multiplied_twice(self):
        self.add(income=200,commission=20,net=170,quantity=2)
        p=self.pnl();self.assertEqual((p['income'],p['commission'],p['services'],p['cogs']),(200,20,10,60))

    def test_readonly_calculation(self):
        self.add(income=100,commission=10,net=80);self.con.commit()
        changes=self.con.total_changes;self.con.execute('PRAGMA query_only=ON')
        self.assertEqual(self.pnl()['services'],10);self.assertEqual(self.con.total_changes,changes)

    def test_period_additivity_of_services(self):
        self.add(net=-5,day='2026-10-10',category='NON_ITEM')
        self.add(net=2,day='2026-10-20',category='NON_ITEM')
        whole=self.pnl()['services'];a=self.pnl('2026-10-01','2026-10-15')['services'];b=self.pnl('2026-10-15','2026-11-01')['services']
        self.assertEqual(whole,a+b);self.assertEqual(whole,3)

    def test_unrelated_outputs_unchanged(self):
        path=os.environ.get('POINT4_ORIGINAL_CORE')
        if not path:self.skipTest('Original source path is provided by isolated builder')
        spec=importlib.util.spec_from_file_location('unitka._point4_original_core',path)
        old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
        self.add(income=100,commission=10,net=80)
        self.add(net=5,category='NON_ITEM')
        before=old.ozon_pnl(self.con.cursor(),'2026-10-01','2026-11-01');after=self.pnl()
        self.assertEqual({k:v for k,v in before.items() if k!='services'},{k:v for k,v in after.items() if k!='services'})

CASES=[
 ('empty',[],0),
 ('sale_without_other_charges',[(100,10,90,'POSTING')],0),
 ('sale_with_embedded_charge',[(100,10,80,'POSTING')],10),
 ('full_sale_and_return',[(100,10,90,'POSTING'),(-100,-10,-90,'POSTING')],0),
 ('full_return_without_fee',[(-100,-10,-90,'POSTING')],0),
 ('return_reverses_charge',[(-100,-10,-80,'POSTING')],-10),
 ('partial_return',[(100,10,80,'POSTING'),(-50,-5,-40,'POSTING')],5),
 ('standalone_expense',[(0,0,-5,'NON_ITEM')],5),
 ('positive_adjustment',[(0,0,7,'NON_ITEM')],-7),
 ('expense_and_compensation',[(0,0,-10,'NON_ITEM'),(0,0,4,'NON_ITEM')],6),
 ('fully_reversed_expense',[(0,0,-10,'NON_ITEM'),(0,0,10,'NON_ITEM')],0),
 ('sale_and_external_fee',[(100,10,90,'POSTING'),(0,0,-5,'ITEM')],5),
 ('sale_and_compensation',[(100,10,90,'POSTING'),(0,0,5,'NON_ITEM')],-5),
 ('zero_operation',[(0,0,0,'NON_ITEM')],0),
 ('refund_plus_external_expense',[(100,10,90,'POSTING'),(-100,-10,-90,'POSTING'),(0,0,-5,'NON_ITEM')],5),
]
def case(records,expected):
    def test(self):
        for income,commission,net,category in records:self.add(income,commission,net,category=category)
        p=self.pnl();self.assertAlmostEqual(p['services'],expected,places=8)
    return test
for name,records,expected in CASES:setattr(ServicesNetPoint4Tests,'test_'+name,case(records,expected))
if __name__=='__main__':unittest.main()
