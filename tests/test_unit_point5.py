"""Point5 unit economics tests: missing cost flag and positive-income overhead allocation."""
import ast,importlib.util,sqlite3,sys,tempfile,types,unittest
from datetime import date,timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'unitka'
PKG='_p5ut'
def load_pkg():
    d=Path(tempfile.mkdtemp())
    (d/'finance_core.py').write_text('DEFAULT_TAX_RATE_PCT=5.0\nREGIME_DR="Д-Р"\n_COST_LATEST="SELECT sku, cost_price FROM product_cost_history"\ndef _month_bounds(a,b):\n    return [("2026-01","2026-01-01","2026-02-01")]\nPNL={}\ndef ozon_pnl(cur,a,b):\n    return PNL\n',encoding='utf-8')
    (d/'accrual_detail.py').write_text('ROWS=[]\ndef iter_accrual_products(cur,a,b):\n    return iter(ROWS)\n',encoding='utf-8')
    (d/'cost_asof.py').write_bytes((ROOT/'cost_asof.py').read_bytes())
    (d/'unit_core.py').write_bytes((ROOT/'unit_core.py').read_bytes())
    pkg=types.ModuleType(PKG);pkg.__path__=[str(d)];sys.modules[PKG]=pkg
    mods={}
    for n in ('finance_core','accrual_detail','cost_asof','unit_core'):
        s=importlib.util.spec_from_file_location(PKG+'.'+n,d/(n+'.py'));m=importlib.util.module_from_spec(s);sys.modules[s.name]=m;s.loader.exec_module(m);mods[n]=m
    return mods
M=load_pkg()
SCHEMA="""CREATE TABLE monthly_realization_rows(month TEXT,sku INTEGER,offer_id TEXT,item_name TEXT,quantity REAL,raw_json TEXT);
CREATE TABLE accruals_services(sku INTEGER,type_id INTEGER,amount REAL,date TEXT);
CREATE TABLE product_cost_history(sku INTEGER,date_from TEXT,cost_price REAL);
CREATE TABLE products(sku INTEGER,offer_id TEXT,name TEXT);
CREATE TABLE stock_daily(date TEXT,sku INTEGER,fbo_present REAL,fbs_present REAL);"""
def row(c,sku,dq=0,amount=0,fee=0,rq=0,ramount=0,rfee=0):
    import json
    raw=json.dumps({'delivery_commission':{'quantity':dq,'amount':amount,'standard_fee':fee},'return_commission':{'quantity':rq,'amount':ramount,'standard_fee':rfee}})
    c.execute("INSERT INTO monthly_realization_rows VALUES('2026-01',?,?,?,?,?)",(sku,'o%d'%sku,'n',dq,raw))
class Unit(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.executescript(SCHEMA);self.addCleanup(self.c.close)
        M['finance_core'].PNL={'ozon_total':400.0,'income':1200.0,'cogs':0.0,'gross_profit':0.0,'cogs_estimated':False}
        row(self.c,1,dq=2,amount=1000,fee=100);row(self.c,2,dq=1,amount=500,fee=50);row(self.c,3,rq=1,ramount=300)
        self.c.executemany("INSERT INTO product_cost_history VALUES(?,?,?)",[(1,'2026-01-01',100.0),(3,'2026-01-01',50.0)])
        self.c.execute("INSERT INTO stock_daily VALUES('2026-01-31',4,5,0)")
    def eco(self):return M['unit_core'].sku_economics(self.c.cursor(),'2026-01-01','2026-02-01')
    def test_missing_cost_flag_for_sold_sku(self):
        e=self.eco();self.assertTrue(e['skus'][2]['cost_missing']);self.assertFalse(e['skus'][1]['cost_missing'])
    def test_returned_without_sale_with_cost_not_flagged(self):self.assertFalse(self.eco()['skus'][3]['cost_missing'])
    def test_returned_only_without_cost_flagged(self):
        self.c.execute("DELETE FROM product_cost_history WHERE sku=3");self.assertTrue(self.eco()['skus'][3]['cost_missing'])
    def test_stock_only_without_cost_not_flagged_as_profit_error(self):self.assertFalse(self.eco()['skus'][4]['cost_missing'])
    def test_zero_cost_is_missing(self):
        self.c.execute("UPDATE product_cost_history SET cost_price=0 WHERE sku=1");self.assertTrue(self.eco()['skus'][1]['cost_missing'])
    def test_totals_count_and_income(self):
        t=self.eco()['totals'];self.assertEqual((t['cost_missing_skus'],t['cost_missing_income']),(1,500.0))
    def test_overhead_uses_positive_income_only(self):
        e=self.eco();o={k:v['overhead'] for k,v in e['skus'].items()}
        self.assertAlmostEqual(o[1],250*1000/1500);self.assertAlmostEqual(o[2],250*500/1500);self.assertEqual(o[3],0.0)
    def test_overhead_allocation_still_sums_to_total(self):
        e=self.eco();self.assertAlmostEqual(sum(s['overhead'] for s in e['skus'].values()),e['totals']['overhead'])
    def test_profit_sum_matches_gross_profit(self):
        e=self.eco();self.assertAlmostEqual(sum(s['profit'] for s in e['skus'].values()),e['totals']['gross_profit'])
    def test_no_negative_income_matches_legacy_proportional_formula(self):
        self.c.execute("DELETE FROM monthly_realization_rows WHERE sku=3");e=self.eco()
        inc=e['totals']['income'];self.assertAlmostEqual(e['skus'][1]['overhead'],e['totals']['overhead']*e['skus'][1]['income']/inc)
    def test_all_income_zero_no_division_error(self):
        self.c.execute("DELETE FROM monthly_realization_rows");e=self.eco();self.assertTrue(all(s['overhead']==0.0 for s in e['skus'].values()))
    def test_missing_cost_profit_not_silently_trusted(self):
        s=self.eco()['skus'][2];self.assertEqual(s['cogs'],0.0);self.assertTrue(s['cost_missing'])
def summary_env(eco):
    text=(ROOT/'calc_unit_summary.py').read_text(encoding='utf-8-sig');tree=ast.parse(text)
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in {'_quality_note','build_period'}]
    env={'date':date,'timedelta':timedelta,'sku_economics':lambda cur,a,b:eco};exec(compile(ast.Module(body=nodes,type_ignores=[]),'summary','exec'),env);return env
def sku(**k):
    d={'income':100.0,'cogs':10.0,'commission':20.0,'svc_fixed':1.0,'svc_pct':1.0,'overhead':3.0,'profit':65.0,'offer_id':'o','cost_missing':False};d.update(k);return d
class Summary(unittest.TestCase):
    def test_missing_cost_status_and_count(self):
        eco={'skus':{1:sku(),2:sku(cost_missing=True,profit=70.0)},'totals':{'cogs_estimated':False,'cost_missing_skus':1}}
        env=summary_env(eco);r=env['build_period'](None,None,{},'2026-01-01','2026-01-31');st={i['sku']:i['status'] for i in r['items']}
        self.assertEqual((st[1],st[2],r['cost_missing_skus']),('Прибыльный','Нет себестоимости',1))
    def test_negative_profit_status_unchanged_when_cost_present(self):
        eco={'skus':{1:sku(profit=-5.0)},'totals':{'cogs_estimated':False}};r=summary_env(eco)['build_period'](None,None,{},'2026-01-01','2026-01-31');self.assertEqual(r['items'][0]['status'],'Убыточный');self.assertEqual(r['cost_missing_skus'],0)
    def test_quality_note_prefix_only_when_missing(self):
        n=summary_env({})['_quality_note']
        self.assertEqual(n({'cogs_estimated':True}),'Себестоимость включает оценку незакрытого периода.')
        self.assertTrue(n({'cogs_estimated':True,'cost_missing_skus':2}).startswith('Нет себестоимости у 2 SKU'))
        self.assertIn('не подтверждена',n({'cogs_estimated':None,'cost_missing_skus':1}))
    def test_quality_note_legacy_texts_preserved(self):
        n=summary_env({})['_quality_note'];self.assertEqual(n({'cogs_estimated':None}),'Признак оценки себестоимости недоступен.');self.assertTrue(n({'cogs_estimated':False}).startswith('Ядро не помечает'))
if __name__=='__main__':unittest.main()
