"""Point4 dated wiring tests: no Google, Ozon, live DB or publisher access."""
import ast,importlib.util,sqlite3,sys,types,unittest,io,contextlib
from datetime import date,timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'unitka'
PKG='_point4_wiring_tests'
pkg=types.ModuleType(PKG);pkg.__path__=[str(ROOT)];sys.modules[PKG]=pkg
def load(name):
    spec=importlib.util.spec_from_file_location(PKG+'.'+name,ROOT/(name+'.py'));m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m);return m
ctx=load('as_of_context');views=load('as_of_views')
TODAY='2026-11-25'
def main_fn(filename,extra):
    text=(ROOT/filename).read_text(encoding='utf-8-sig');tree=ast.parse(text)
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
    env={'__package__':PKG};env.update(extra);exec(compile(ast.Module(body=[node],type_ignores=[]),filename,'exec'),env);return env['main']
class Boom(Exception):pass
class Creds:
    @staticmethod
    def from_service_account_file(*a,**k):raise Boom('legacy publisher path reached')
class FakeConn:
    def __init__(self):self.closed=False
    def cursor(self):return object()
    def close(self):self.closed=True
class Context(unittest.TestCase):
    def test_resolve_historical(self):self.assertTrue(ctx.resolve_as_of('2026-11-24',TODAY)['historical'])
    def test_today_not_historical(self):self.assertFalse(ctx.resolve_as_of(TODAY,TODAY)['historical'])
    def test_future_rejected(self):
        with self.assertRaises(ValueError):ctx.resolve_as_of('2026-11-26',TODAY)
    def test_invalid_rejected(self):
        for bad in ['2026-02-30','20261125',None,'2026-1-5']:
            with self.assertRaises(ValueError):ctx.resolve_as_of(bad,TODAY)
    def test_cap_range_inclusive_end(self):self.assertEqual(ctx.cap_range(('2026-11-01','2026-12-01'),'2026-11-16'),('2026-11-01','2026-11-17'))
    def test_cap_range_keeps_complete_month(self):self.assertEqual(ctx.cap_range(('2026-10-01','2026-11-01'),'2026-11-16'),('2026-10-01','2026-11-01'))
    def test_leap_month_end(self):self.assertEqual(ctx.last_day_of_month(2028,2),date(2028,2,29))
class Previews(unittest.TestCase):
    def rb(self,value=100.0,ok=True):
        return lambda a,b:({'receivables':value,'balance_available':ok,'actual_period':'2026-09-30','balance_fetched_at':'2026-10-01 00:00:00','balance_period_matches_requested':True,'balance_fetched_before_period_end':False},[],[])
    def stock(self,value=20.0,status='AS_REQUESTED'):
        return lambda cur,a:{'actual_stock_date':'2026-09-30','status':status,'value':value,'known_subtotal':value or 0.0,'missing_or_ambiguous_cost_positions':0,'invalid_quantity_positions':0}
    def test_balance_never_publishes_and_closes(self):
        conn=FakeConn();v=views.balance_preview(lambda:conn,'2026-09-30',TODAY,self.rb(),self.stock())
        self.assertFalse(v['published']);self.assertEqual(v['status'],'HISTORICAL_PREVIEW');self.assertTrue(conn.closed)
    def test_balance_partial_assets_and_unknown_totals(self):
        v=views.balance_preview(FakeConn,'2026-09-30',TODAY,self.rb(),self.stock());self.assertEqual(v['known_partial_assets'],120.0);self.assertIsNone(v['total_assets']);self.assertIsNone(v['equity'])
    def test_balance_missing_stock_is_unknown_not_zero(self):
        v=views.balance_preview(FakeConn,'2026-09-30',TODAY,self.rb(),self.stock(None,'NO_STOCK_SNAPSHOT'));self.assertIsNone(v['inventory']['value']);self.assertIsNone(v['known_partial_assets'])
    def test_balance_missing_receivable_unknown_not_zero(self):
        v=views.balance_preview(FakeConn,'2026-09-30',TODAY,self.rb(0.0,False),self.stock());self.assertIsNone(v['receivables']['value']);self.assertFalse(v['receivables']['available'])
    def test_balance_true_zero_receivable_kept(self):
        v=views.balance_preview(FakeConn,'2026-09-30',TODAY,self.rb(0.0,True),self.stock());self.assertEqual(v['known_partial_assets'],20.0)
    def test_balance_current_date_refused(self):
        with self.assertRaises(ValueError):views.balance_preview(FakeConn,TODAY,TODAY,self.rb(),self.stock())
    def test_balance_invalid_before_connect(self):
        def connect():raise AssertionError('connect before validation')
        with self.assertRaises(ValueError):views.balance_preview(connect,'2026-02-30',TODAY,self.rb(),self.stock())
    def test_undated_manual_inputs_listed(self):
        v=views.balance_preview(FakeConn,'2026-09-30',TODAY,self.rb(),self.stock());self.assertEqual(set(v['undated_manual_inputs_excluded']),{'cash','accounts_payable','tax_paid'})
    def test_dashboard_ranges_and_no_recommendations(self):
        calls=[]
        def pnl(cur,a,b):calls.append((a,b));return {'income':1,'gross_profit':2,'margin_pct':3,'cogs_missing':False,'cogs_estimated':True}
        v=views.dashboard_preview(FakeConn,'2026-11-16',TODAY,self.rb(),self.stock(),pnl)
        self.assertEqual(calls,[('2026-11-01','2026-11-17'),('2026-10-01','2026-11-01'),('2026-01-01','2026-11-17')]);self.assertIsNone(v['recommendations']);self.assertIsNone(v['rescue_plan']);self.assertIsNone(v['tax_burden'])
    def test_dashboard_january_previous_month(self):
        calls=[]
        def pnl(cur,a,b):calls.append((a,b));return {'income':0,'gross_profit':0,'margin_pct':0,'cogs_missing':False,'cogs_estimated':False}
        views.dashboard_preview(FakeConn,'2026-01-15',TODAY,self.rb(),self.stock(),pnl);self.assertEqual(calls[1],('2025-12-01','2026-01-01'))
    def cash(self,as_of,outflows,start=1000.0):
        seen={}
        def inflows(year,as_of=None):seen['args']=(year,as_of);return {1:100.0,2:200.0,3:300.0}
        v=views.cashflow_preview('sheet',as_of,start,inflows,lambda sh:outflows,TODAY);return v,seen
    def test_cashflow_complete_months_and_cutoff_argument(self):
        v,seen=self.cash('2026-02-28',{1:10.0,2:20.0});self.assertEqual(seen['args'],(2026,'2026-02-28'));self.assertEqual([m['closing'] for m in v['months'][:2]],[1090.0,1270.0]);self.assertEqual(v['months'][2]['status'],'NOT_REACHED')
    def test_cashflow_partial_month_has_no_closing(self):
        v,_=self.cash('2026-03-15',{1:10.0,2:20.0,3:30.0});self.assertEqual(v['months'][2]['status'],'PARTIAL');self.assertIsNone(v['months'][2]['outflow']);self.assertIsNone(v['months'][2]['closing'])
    def test_cashflow_missing_outflow_breaks_chain(self):
        v,_=self.cash('2026-03-31',{1:10.0,3:30.0});self.assertIsNone(v['months'][1]['net']);self.assertIsNone(v['months'][2]['closing'])
    def test_cashflow_zero_outflow_is_known(self):
        v,_=self.cash('2026-01-31',{1:0.0});self.assertEqual(v['months'][0]['closing'],1100.0)
    def test_cashflow_empty_outflows_unknown(self):
        v,_=self.cash('2026-01-31',{});self.assertIsNone(v['months'][0]['closing'])
    def test_cashflow_start_unknown_cumulative_flow(self):
        v,_=self.cash('2026-01-31',{1:10.0},None);self.assertEqual(v['months'][0]['closing'],90.0);self.assertFalse(v['opening_balance_known'])
    def test_cashflow_bank_dates_and_cash_gap_not_claimed(self):
        v,_=self.cash('2026-01-31',{1:0.0});self.assertFalse(v['bank_dates_verified']);self.assertEqual(v['cash_now_gap'],'UNAVAILABLE_UNDATED')
class Wiring(unittest.TestCase):
    def test_balance_historical_skips_credentials(self):
        class Gs:
            def __getattr__(self,n):raise AssertionError('gspread used')
        f=main_fn('calc_balance.py',{'connect':FakeConn,'Credentials':Creds,'gspread':Gs()})
        old=views.balance_preview;views.balance_preview=lambda c,a:{'status':'HISTORICAL_PREVIEW','published':False}
        try:self.assertFalse(f(as_of='2026-09-30')['published'])
        finally:views.balance_preview=old
    def test_balance_legacy_paths_still_reach_publisher(self):
        f=main_fn('calc_balance.py',{'connect':FakeConn,'Credentials':Creds,'gspread':object(),'CRED':'x','SCOPES':[]})
        for value in (None,date.today().isoformat()):
            with self.assertRaises(Boom):f(as_of=value) if value else f()
    def test_dashboard_historical_skips_credentials(self):
        f=main_fn('calc_dashboard.py',{'connect':FakeConn,'Credentials':Creds,'gspread':object()})
        old=views.dashboard_preview;views.dashboard_preview=lambda c,a:{'published':False}
        try:self.assertFalse(f(as_of='2026-09-30')['published'])
        finally:views.dashboard_preview=old
    def test_dashboard_legacy_path(self):
        f=main_fn('calc_dashboard.py',{'connect':FakeConn,'Credentials':Creds,'gspread':object(),'CRED':'x','SCOPES':[]})
        with self.assertRaises(Boom):f()
    def test_future_cutoff_rejected_before_credentials(self):
        f=main_fn('calc_balance.py',{'connect':FakeConn,'Credentials':Creds,'gspread':object()})
        with self.assertRaises(ValueError):f(as_of=(date.today()+timedelta(days=1)).isoformat())
    def test_cashflow_historical_uses_cutoff_after_start_balance(self):
        class Client:
            def open_by_key(self,k):return 'sheet'
        class Gs:
            @staticmethod
            def authorize(c):return Client()
        class OkCreds:
            @staticmethod
            def from_service_account_file(*a,**k):return object()
        seen={}
        f=main_fn('calc_cashflow.py',{'Credentials':OkCreds,'gspread':Gs,'CRED':'x','SCOPES':[],'SHEET_ID':'id','get_start_balance':lambda sh:1.0,'get_ozon_inflows':lambda y,as_of=None:seen.setdefault('inflow',(y,as_of)) and {},'get_manual_outflows':lambda sh:{1:1.0}})
        old=views.cashflow_preview;views.cashflow_preview=lambda sh,a,s,i,o:{'published':False,'start':s,'sheet':sh};
        try:r=f(as_of='2026-01-31')
        finally:views.cashflow_preview=old
        self.assertEqual((r['start'],r['sheet'],r['published']),(1.0,'sheet',False))
    def test_run_finance_passes_cutoff_to_three_consumers(self):
        tree=ast.parse((ROOT/'run_finance.py').read_text(encoding='utf-8-sig'));main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
        got={}
        for n in ast.walk(main):
            if isinstance(n,ast.Call) and getattr(n.func,'id',None)=='required' and len(n.args)>=3 and isinstance(n.args[2],ast.Attribute):
                got[n.args[2].value.id]=[k.arg for k in n.keywords]
        for name in ('calc_balance','calc_cashflow','calc_dashboard'):self.assertEqual(got[name],['as_of'])
        for name in ('calc_receivables',):self.assertNotIn('as_of',got.get(name,[]))
    def test_run_finance_validates_before_import_and_loaders(self):
        text=(ROOT/'run_finance.py').read_text(encoding='utf-8-sig');self.assertLess(text.index('--to is in the future'),text.index('from . import'))
        self.assertLess(text.index('as_of = date_to'),text.index('load_transactions.main'))
if __name__=='__main__':unittest.main()
