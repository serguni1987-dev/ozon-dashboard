"""Point4 stage5: remaining current-state publishers get dated, non-publishing previews."""
import ast,importlib.util,sys,types,unittest
from datetime import date,timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'unitka'
PKG='_point4_stage5_tests'
pkg=types.ModuleType(PKG);pkg.__path__=[str(ROOT)];sys.modules[PKG]=pkg
def load(name):
    spec=importlib.util.spec_from_file_location(PKG+'.'+name,ROOT/(name+'.py'));m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m);return m
load('as_of_context');views=load('as_of_views')
TODAY='2026-11-25'
def main_fn(filename,extra):
    text=(ROOT/filename).read_text(encoding='utf-8-sig');node=next(n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name=='main')
    env={'__package__':PKG,'sys':sys};env.update(extra);exec(compile(ast.Module(body=[node],type_ignores=[]),filename,'exec'),env);return env['main']
class Boom(Exception):pass
class Creds:
    @staticmethod
    def from_service_account_file(*a,**k):raise Boom('legacy publisher path reached')
class Conn:
    def __init__(self):self.closed=False
    def cursor(self):return object()
    def close(self):self.closed=True
def pnl(cur,a,b):return {'income':10.0,'commission':1.0,'services':2.0,'ozon_total':3.0,'cogs':4.0,'gross_profit':3.0,'cogs_missing':False,'cogs_estimated':True}
def stock(cur,a):return {'actual_stock_date':'2026-09-30','status':'AS_REQUESTED','value':20.0,'known_subtotal':20.0,'missing_or_ambiguous_cost_positions':0,'invalid_quantity_positions':0}
def rb(a,b):return {'receivables':5.0,'balance_available':True,'actual_period':'2026-09-30','balance_fetched_at':'x','balance_period_matches_requested':True,'balance_fetched_before_period_end':False},[],[]
class Previews(unittest.TestCase):
    def test_taxes_caps_ytd_and_does_not_recompute_tax(self):
        seen=[];c=Conn()
        def p(cur,a,b):seen.append((a,b));return pnl(cur,a,b)
        v=views.taxes_preview(lambda:c,'2026-11-16',TODAY,p);self.assertEqual(seen,[('2026-01-01','2026-11-17')]);self.assertIsNone(v['tax_to_pay']);self.assertFalse(v['published']);self.assertTrue(c.closed)
    def test_working_capital_unknown_manual_and_ratios(self):
        v=views.working_capital_preview(Conn,'2026-09-30',TODAY,pnl,stock,rb)
        for key in ('cash','accounts_payable','total_capital','dio','dso','dpo','ccc','roi','turnover'):self.assertIsNone(v[key])
        self.assertEqual(v['inventory']['value'],20.0);self.assertEqual(v['receivables']['value'],5.0)
    def test_working_capital_missing_stock_not_zero(self):
        missing=lambda cur,a:{'actual_stock_date':None,'status':'NO_STOCK_SNAPSHOT','value':None,'known_subtotal':0.0,'missing_or_ambiguous_cost_positions':0,'invalid_quantity_positions':0}
        self.assertIsNone(views.working_capital_preview(Conn,'2026-01-31',TODAY,pnl,missing,rb)['inventory']['value'])
    def test_money_in_goods_summary_without_rows_publication(self):
        g=lambda cur,a:{'actual_stock_date':'2026-09-30','status':'OLDER_SNAPSHOT','value':1.0,'known_subtotal':1.0,'sales_window_start':'2026-08-31','sales_window_end':'2026-09-30','sales_day_divisor':30,'sales_completeness_verified':False,'rows':[1,2]}
        v=views.money_in_goods_preview(Conn,'2026-10-15',TODAY,g);self.assertEqual((v['row_count'],v['actual_stock_date'],v['published']),(2,'2026-09-30',False));self.assertNotIn('rows',v)
    def test_current_and_invalid_dates_rejected(self):
        for fn in (lambda d:views.taxes_preview(Conn,d,TODAY,pnl),lambda d:views.working_capital_preview(Conn,d,TODAY,pnl,stock,rb),lambda d:views.money_in_goods_preview(Conn,d,TODAY,lambda c,a:{})):
            for bad in (TODAY,'2026-02-30','2026-11-26'):
                with self.assertRaises(ValueError):fn(bad)
class Wiring(unittest.TestCase):
    def test_taxes_historical_skips_publisher(self):
        f=main_fn('calc_taxes.py',{'connect':Conn,'Credentials':Creds});old=views.taxes_preview;views.taxes_preview=lambda c,a:{'published':False}
        try:self.assertFalse(f(as_of='2026-09-30')['published'])
        finally:views.taxes_preview=old
    def test_taxes_legacy_path(self):
        f=main_fn('calc_taxes.py',{'connect':Conn,'Credentials':Creds,'CRED':'x','SCOPES':[]})
        with self.assertRaises(Boom):f()
        with self.assertRaises(Boom):f(as_of=date.today().isoformat())
    def test_working_capital_historical_skips_publisher(self):
        f=main_fn('calc_working_capital.py',{'connect':Conn,'Credentials':Creds});old=views.working_capital_preview;views.working_capital_preview=lambda c,a:{'published':False}
        try:self.assertFalse(f(as_of='2026-09-30')['published'])
        finally:views.working_capital_preview=old
    def test_working_capital_legacy_path(self):
        f=main_fn('calc_working_capital.py',{'connect':Conn,'Credentials':Creds,'CRED':'x','SCOPES':[]})
        with self.assertRaises(Boom):f()
    def test_money_in_goods_historical_skips_build_and_publisher(self):
        def build(*a,**k):raise AssertionError('current-state build called')
        f=main_fn('calc_money_in_goods.py',{'connect':Conn,'build':build,'Credentials':Creds});old=views.money_in_goods_preview;views.money_in_goods_preview=lambda c,a:{'published':False}
        try:self.assertFalse(f(as_of='2026-09-30')['published'])
        finally:views.money_in_goods_preview=old
    def test_money_in_goods_legacy_path(self):
        called=[];f=main_fn('calc_money_in_goods.py',{'connect':Conn,'build':lambda:called.append(1) or [],'Credentials':Creds});f();f(as_of=date.today().isoformat());self.assertEqual(called,[1,1])
    def test_future_rejected_before_publisher(self):
        f=main_fn('calc_working_capital.py',{'connect':Conn,'Credentials':Creds})
        with self.assertRaises(ValueError):f(as_of=(date.today()+timedelta(days=1)).isoformat())
    def test_run_finance_passes_cutoff_to_all_six_dated_consumers(self):
        tree=ast.parse((ROOT/'run_finance.py').read_text(encoding='utf-8-sig'));main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main');got={}
        for n in ast.walk(main):
            if isinstance(n,ast.Call) and getattr(n.func,'id',None)=='required' and len(n.args)>=3 and isinstance(n.args[2],ast.Attribute):got[n.args[2].value.id]=[k.arg for k in n.keywords]
        for name in ('calc_balance','calc_taxes','calc_cashflow','calc_working_capital','calc_money_in_goods','calc_dashboard'):self.assertEqual(got[name],['as_of'])
        self.assertNotIn('as_of',got.get('calc_receivables',[]))
if __name__=='__main__':unittest.main()
