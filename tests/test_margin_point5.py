"""Point5 calc_margin tests: honest labels and missing-cost control."""
import contextlib,importlib.util,io,sqlite3,sys,tempfile,types,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'unitka'
PKG='_p5cm'
ADDED=[]
def load():
    d=Path(tempfile.mkdtemp());db=d/'t.db'
    (d/'config.py').write_text('DB_PATH="%s"\nCREDENTIALS="x"\nSHEET_ID="x"\nMARGIN_SHEET="m"\nSETTINGS_SHEET="s"\nPROJECT="."\n'%str(db).replace('\\','/'),encoding='utf-8')
    (d/'settings.py').write_text('def unit_params(sh):\n    return {}\n',encoding='utf-8')
    (d/'unit_core.py').write_text('def sku_economics(*a):\n    return {"skus":{}}\ndef min_prices(*a):\n    return {}\n',encoding='utf-8')
    (d/'finance_core.py').write_text('REGIME_DR="DR"\nREGIME_INCOME="INC"\ndef tax_settings(sh):\n    return {}\ndef ozon_pnl(c,a,b):\n    return {"ozon_total":0}\n',encoding='utf-8')
    (d/'calc_margin.py').write_bytes((ROOT/'calc_margin.py').read_bytes())
    for name,attrs in (('gspread',{}),('google',{}),('google.oauth2',{}),('google.oauth2.service_account',{'Credentials':object})):
        if name not in sys.modules:
            m=types.ModuleType(name);m.__dict__.update(attrs);sys.modules[name]=m;ADDED.append(name)
    pkg=types.ModuleType(PKG);pkg.__path__=[str(d)];sys.modules[PKG]=pkg
    mods={}
    for n in ('config','settings','unit_core','finance_core','calc_margin'):
        s=importlib.util.spec_from_file_location(PKG+'.'+n,d/(n+'.py'));m=importlib.util.module_from_spec(s);sys.modules[s.name]=m;s.loader.exec_module(m);mods[n]=m
    for name in ADDED:
        sys.modules.pop(name,None)
    return mods,db
M,DBP=load();CM=M['calc_margin']
SCHEMA="""CREATE TABLE current_stocks(sku INTEGER,offer_id TEXT,fbo_present REAL,fbs_present REAL);
CREATE TABLE postings_daily(date TEXT,sku INTEGER,quantity REAL,is_cancelled INT,is_returned INT,status TEXT);
CREATE TABLE realization_daily(date TEXT,posting_number TEXT,sku INTEGER,quantity REAL,seller_price REAL,sale_price REAL,bonus REAL,coinvestment REAL,commission REAL,delivery_total REAL);
CREATE TABLE accrual_sku_daily(date TEXT,sku INTEGER,type_id INTEGER,amount REAL);
CREATE TABLE accrual_non_item_daily(date TEXT,posting_number TEXT,type_id INTEGER,amount REAL);
CREATE TABLE product_cost_history(sku INTEGER,date_from TEXT,cost_price REAL);
CREATE TABLE products(sku INTEGER,category_l1 TEXT,name TEXT,offer_id TEXT);"""
def fresh():
    if DBP.exists():DBP.unlink()
    c=sqlite3.connect(DBP);c.executescript(SCHEMA)
    c.executemany("INSERT INTO realization_daily VALUES('2026-01-10',?,?,?,?,?,0,0,?,0)",[('p1',1,2,1000,1000,-300),('p2',2,1,500,500,-150)])
    c.executemany("INSERT INTO accrual_sku_daily VALUES('2026-01-10',?,?,?)",[(1,3,-60.0),(1,32,-100.0),(2,1,-10.0)])
    c.execute("INSERT INTO product_cost_history VALUES(1,'2026-01-01',100)");c.commit();c.close()
def rows():
    fresh();buf=io.StringIO()
    with contextlib.redirect_stdout(buf):r=CM.build('2026-01-05','2026-01-20',5.0,None,None)
    return r,buf.getvalue()
class Margin(unittest.TestCase):
    def test_groups_are_disjoint(self):
        ids=[i for v in CM.SERVICE_GROUPS.values() for i in v];self.assertEqual(len(ids),len(set(ids)))
    def test_type45_still_logistics(self):self.assertIn(45,CM.SERVICE_GROUPS['logistics'])
    def test_header_labels_not_called_advertising(self):
        h=CM.HEADER;self.assertNotIn('Реклама, руб.',h);self.assertNotIn('Реклама на ед., руб.',h);self.assertIn('Бренд-комиссия, рассрочка, баллы, руб.',h);self.assertEqual(h[-1],'Контроль данных')
    def test_row_length_matches_header(self):
        r,_=rows();self.assertTrue(all(len(x)==len(CM.HEADER) for x in r))
    def test_brand_commission_value_kept_under_new_label(self):
        r,_=rows();h=r[0];row=[x for x in r[1:] if x[0]==1][0];self.assertEqual(row[h.index('Бренд-комиссия, рассрочка, баллы, руб.')],60.0)
    def test_drr_is_not_available(self):
        r,_=rows();h=r[0];i=[k for k,v in enumerate(h) if v.startswith('ДРР %')][0];self.assertTrue(all(x[i]=='н/д' for x in r[1:]))
    def test_missing_cost_flagged_and_warned(self):
        r,out=rows();h=r[0];c=h.index('Контроль данных');d={x[0]:x for x in r[1:]}
        self.assertEqual(d[1][c],'');self.assertIn('нет себестоимости',d[2][c]);self.assertIn('Нет себестоимости у 1 SKU',out)
    def test_numeric_columns_unchanged_for_costed_sku(self):
        r,_=rows();h=r[0];x=[y for y in r[1:] if y[0]==1][0]
        self.assertEqual((x[h.index('Выручка, руб.')],x[h.index('Себестоимость, руб.')],x[h.index('Комиссия МП, руб.')],x[h.index('Логистика МП, руб.')]),(1000.0,200.0,300.0,100.0))
    def test_zero_cost_is_missing(self):
        fresh();c=sqlite3.connect(DBP);c.execute("UPDATE product_cost_history SET cost_price=0");c.commit();c.close()
        with contextlib.redirect_stdout(io.StringIO()):r=CM.build('2026-01-05','2026-01-20',5.0)
        self.assertTrue(all('нет себестоимости' in x[-1] for x in r[1:]))
    def test_format_range_covers_new_column(self):
        self.assertIn('grid("A1:BA1")',(ROOT/'calc_margin.py').read_text(encoding='utf-8-sig'))
if __name__=='__main__':unittest.main()
