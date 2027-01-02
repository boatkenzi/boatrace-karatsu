"""からつ公式スマホサイトの読み取り。HTML文字列を受け取り、値だけを返す(通信はしない)。"""
import re, unicodedata
from urllib.parse import parse_qs, urlparse
from bs4 import BeautifulSoup

LANES=set('123456')
MARKS={'01':'◎','02':'○','03':'△','04':'×'}

def soup(html): return BeautifulSoup(html,'html.parser')
def clean(v): return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',str(v or ''))).strip()
def compact(v): return re.sub(r'\s+','',clean(v))
def text(node): return clean(node.get_text(' ',strip=True)) if node else ''
def number(v,low,high):
    s=compact(v).replace(',','').rstrip('%')
    if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)',s): return None
    n=float(s);return n if low<=n<=high else None
def st(v):
    s=compact(v)
    return s if re.fullmatch(r'[FL]\.\d{2}',s) else number(s,0,1)
def cells(row): return row.find_all(['td','th'],recursive=False)
def lines(node): return [clean(x) for x in node.stripped_strings]
def table(s,sel):
    t=s.select_one(sel)
    if t is None: raise ValueError('更新待ち' if '更新まで' in s.get_text() else '表が見つからない: '+sel)
    return t
def need(d,what):
    if set(d)!=LANES: raise ValueError(what+': 6艇そろわない')
    return dict(sorted(d.items()))

def groups(t):
    """枠番セルから次の枠番セルまでを1艇分にまとめる -> {艇番: [行, ...]}"""
    out={};lane=None
    for r in t.find_all('tr'):
        w=r.select_one('td.waku, td[rowspan="6"][class*="tei_color"]')
        if w and compact(w.get_text()) in LANES:
            lane=compact(w.get_text())
            if lane in out: raise ValueError('同じ枠が2回出た')
            out[lane]=[]
        if lane and r.find('td'): out[lane].append(r)
    return need(out,'枠')

def check_page(s, day, race, entry=None):
    """表示中の日付・レース・選手名が、頼んだものと同じかを確かめる。"""
    urls=[parse_qs(urlparse(o.get('data-url') or '').query) for o in s.select('option[selected]')]
    want=day.replace('-','')
    if not urls or any(u.get('nthday')!=[want] or u.get('race')!=[str(race)] for u in urls): raise ValueError('日付またはレースが違うページ')
    if entry: check_names(s,entry)
def check_names(s, entry):
    names={}
    for w in s.select('.yosou_category_players_info td.waku'):
        n=w.find_next_sibling('td',class_='col3')
        names[compact(w.get_text())]=compact(n.get_text() if n else '')
    if set(names)!=LANES or any(names[k]!=compact(entry[k]['name']) for k in LANES): raise ValueError('選手名が出走表と違う')

def syussou(s, day):
    t=table(s,'table.syussou');rows=t.find_all('tr');by={}
    for r in rows:
        head=r.find('th',class_='col_head')
        if head: by[compact(head.get_text())]=[c for c in r.find_all('td',recursive=False)]
    def row(key):
        x=by.get(key)
        if not x or len(x)!=6: raise ValueError('出走表の行がない: '+key)
        return x
    order=[compact(c.get_text()) for c in row('枠')]
    if set(order)!=LANES: raise ValueError('出走表の枠順')
    get=lambda key:dict(zip(order,row(key)))
    pair=lambda key:{k:lines(c) for k,c in get(key).items()}
    regs,names=get('登番'),get('選手名');entry={}
    early=by.get('早見') or [];early=dict(zip(order,early)) if len(early)==6 else {}
    for k in LANES:
        reg=compact(regs[k].get_text())
        if not re.fullmatch(r'\d{4}',reg) or not text(names[k]): raise ValueError('登録番号または選手名')
        entry[k]={'registration':reg,'name':text(names[k]),'grade':text(get('級')[k]),'branch':compact(get('支部')[k].get_text()),'age':number(get('年齢')[k].get_text(),15,90),'early_race':text(early.get(k))}
    if len({e['registration'] for e in entry.values()})!=6: raise ValueError('登録番号の重複')
    nat,loc,mot,boat=pair('全国勝率/2連対率'),pair('当地勝率/2連対率'),pair('モーターNO./2連対率'),pair('ボートNO./2連対率')
    at=lambda v,i,lo,hi:number(v[i],lo,hi) if len(v)>i else None
    stats={k:{'average_st':st(get('平均ST')[k].get_text()),'national_win':at(nat[k],0,0,10),'national_2rate':at(nat[k],1,0,100),'local_win':at(loc[k],0,0,10),'local_2rate':at(loc[k],1,0,100),'f_l':text(get('FL')[k])} for k in LANES}
    motors={k:{'no':at(mot[k],0,1,999),'two_rate':at(mot[k],1,0,100)} for k in LANES}
    boats={k:{'no':at(boat[k],0,1,999),'two_rate':at(boat[k],1,0,100)} for k in LANES}
    mark=lambda c:MARKS.get((re.search(r'ico-mark-(\d+)',(c.find('img') or {}).get('src','')) or [None,''])[1],'')
    marks={k:mark(c) for k,c in get('印').items()}
    grade={}
    for k,c in get('モーター素性').items():
        g={}
        for x in c.select('.item_ttl'):
            label=compact(x.find(string=True)).rstrip(':');g[label]=compact(x.select_one('.sujyo').get_text()) if x.select_one('.sujyo') else mark(x)
        grade[k]=g
    # 節間成績: 着の行とSTの行が交互に並ぶ。対象日以降の結果は先読みになるので捨てる。
    meeting={k:[] for k in LANES};pending=None
    for r in rows:
        tds=r.find_all('td',recursive=False)
        if len(tds)!=6: continue
        if any('col_chaku' in (c.get('class') or []) for c in tds):
            pending=[]
            for k,c in zip(order,tds):
                a=c.find('a');q=parse_qs(urlparse(a['href']).query) if a else {}
                run=None
                if q.get('targetday') and q['targetday'][0]<day.replace('-',''):
                    run={'day':q['targetday'][0],'race':int(q['targetrace'][0]),'finish':compact(a.get_text()),'technique':compact((c.select_one('.item_kimarite') or a).get_text()) if c.select_one('.item_kimarite') else ''}
                    meeting[k].append(run)
                pending.append(run)
        elif pending is not None:
            for run,c in zip(pending,tds):
                v=compact(c.get_text())
                m=re.fullmatch(r'([一二三四五六])([FL]?\.\d{2})',v)
                if run is not None and m: run.update(course='一二三四五六'.index(m[1])+1,st=st(m[2]))
            pending=None
    return {k:entry[k] for k in sorted(entry)},stats,motors,boats,marks,grade,meeting

def comments(s):
    out={};latest={}
    for k,rows in groups(table(s,'table.comment_table')).items():
        f=lambda c:next((text(p) for r in rows for p in r.select('td.col2 p.'+c)),'')
        out[k],latest[k]=f('zComment'),f('cComment')
    return out,latest

def motors_summary(s, meetings=3):
    """直近の節ごとの使用選手・成績・総括コメント。新しい順。"""
    out={k:[] for k in LANES}
    for t in s.select('table.motor_table')[:meetings]:
        for k,rows in groups(t).items():
            a,b=rows[0].find_all('td',recursive=False),rows[1].find_all('td',recursive=False)
            out[k].append({'motor_no':compact(a[1].get_text()),'racer':text(a[2]),'results':compact(a[3].get_text()),'grade':compact(b[0].get_text()),'comment':text(b[1])})
    if any(not v for v in out.values()): raise ValueError('モーター総括がない')
    return out

def ability(s):
    out={}
    for k,rows in groups(table(s,'table.nouryoku')).items():
        a=rows[0].find_all('td',recursive=False)
        def bar(cls):
            x=[{'color':next((c for c in td['class'] if c.endswith('_color')),''),'filled':'colored' in td['class']} for td in rows[1].select('td.'+cls)]
            if not x: raise ValueError('能力指数のバー')
            return {'filled':sum(y['filled'] for y in x),'max':len(x),'segments':x}
        out[k]={'index':number(a[1].get_text(),0,100),'lane_win_rate':number(a[2].get_text(),0,10),'lane_average_st':st(a[3].get_text()),'lane_compatibility':bar('cpLevel'),'start_power':bar('spLevel')}
    if any(v['index'] is None for v in out.values()): raise ValueError('能力指数の値')
    return out

def last10(s):
    """枠番別の過去10走。進入の空欄は枠なり。"""
    out={}
    for k,rows in groups(table(s,'.category-waku10 table')).items():
        course=[compact(c.get_text()) for c in rows[0].select('td.col-data')];finish=[compact(c.get_text()) for c in rows[1].select('td.col-data')]
        if len(course)!=10 or len(finish)!=10: raise ValueError('過去10走の列数')
        runs=[{'runs_ago':10-i,'course':int(c) if c in LANES else (int(k) if not c else None),'finish':f} for i,(c,f) in enumerate(zip(course,finish)) if f not in ('','-')]
        v=lambda c:rows[0].select_one('td.'+c).get_text()
        out[k]={'runs':runs,'count':len(runs),'win_rate':number(v('syoritsu'),0,10),'average_st':st(v('waku-st')),'start_order':number(v('start-jun'),1,6)}
    return out

def score(s):
    rates={};plans={}
    for k,rows in groups(table(s,'.category-hayami table')).items():
        v=[compact(c.get_text()) for c in rows[0].find_all('td',recursive=False)]
        if len(v)<9: raise ValueError('得点率早見の列数')
        rates[k]={'rate':number(v[1],-20,20),'rank':number(v[2],1,99),'early_race':v[9] if len(v)>9 else ''}
        plans[k]=[{'finish':i,'rate':number(v[2+i],-20,20)} for i in range(1,7)]
    return rates,plans

def focus(node): return [re.sub(r'[ー―−–-]','-',compact(li.get_text())) for li in node.select('.focus_list li')]

def prediction(s):
    out={}
    for key,sel in (('reporter','.zyosou_area'),('jlc_data','.jyosou_area')):
        a=s.select_one(sel)
        if not a: continue
        entry=''.join(compact(x.get_text()) for x in a.select('.sinnyu .ico_num, .sinnyu .separator'))
        conf=next((compact(td.get_text()) for td in a.select('td') if re.fullmatch(r'\d+%',compact(td.get_text()))),None)
        out[key]={'entry':entry,'confidence':number(conf,0,100) if conf else None,'focus':focus(a),'comment':text(a.select_one('td.comment'))}
    if not out.get('reporter',{}).get('focus'): raise ValueError('記者予想がない')
    return out

def expert(s):
    t=table(s,'table.cyokuzen_cmt_tbl');conf=next((compact(td.get_text()) for td in t.select('td') if re.fullmatch(r'\d+%',compact(td.get_text()))),None)
    return {'title':text(t.select_one('.title')),'comment':text(t.select_one('.cmt')),'focus':focus(t),'confidence':number(conf,0,100) if conf else None}

def recent_meetings(s, sel):
    out={}
    for k,rows in groups(table(s,sel)).items():
        a,b=rows[0].find_all('td',recursive=False)[1:],rows[1].find_all('td',recursive=False)
        out[k]=[{'grade':text(x.select_one('.ico-grade')),'venue':compact((x.select_one('.item_jo_name') or {}).get_text()) if x.select_one('.item_jo_name') else 'からつ','period':text(x.select_one('.item_date')),'results':compact(y.get_text())} for x,y in zip(a,b) if compact(x.get_text())]
    return out

def course_stats(s):
    out={}
    for k,rows in groups(table(s,'.shinnyu table.normal')).items():
        x=[]
        for r in rows:
            v=[compact(c.get_text()) for c in r.find_all('td',recursive=False)];v=v[-9:]
            if len(v)!=9 or v[0] not in LANES: raise ValueError('コース別成績の列数')
            x.append({'course':v[0],'entry_rate':number(v[1],0,100),'average_st':st(v[2]),'finish_rates':[number(y,0,100) for y in v[3:]]})
        if [y['course'] for y in x]!=list('123456'): raise ValueError('コース別成績の進入順')
        out[k]=x
    return out

def exhibition(s):
    out={n:{} for n in ('exhibition_time','lap_time','turn_time','straight_time','tilt','weight','weight_adjustment','exhibition_rating')}
    for k,rows in groups(table(s,'table.oriten')).items():
        v=[compact(c.get_text()) for c in rows[0].find_all('td',recursive=False)]
        if len(v)!=8: raise ValueError('展示タイムの列数')
        for n,i,lo,hi in (('weight',1,30,99),('tilt',2,-2,4),('exhibition_time',3,5,9),('lap_time',4,20,60),('turn_time',5,3,15),('straight_time',6,3,15),('exhibition_rating',7,0,10)): out[n][k]=number(v[i],lo,hi)
        adj=compact(rows[1].find('td').get_text());out['weight_adjustment'][k]=number(adj,0,20) if adj else 0.0
    return out

def start_exhibition(s):
    order=[];starts={};meeting={};parts={}
    trs=table(s,'table.stten').select('tbody tr')
    for i,r in enumerate(trs):
        w=r.find('td',class_='waku')
        if not w: continue
        k=compact(w.get_text());img=re.search(r'ico-boat0?([1-6])',(r.select_one('img.boat') or {}).get('src',''))
        if not img or img[1]!=k: raise ValueError('スタート展示の艇番')
        v=r.select('td.col4');order.append(k);starts[k]=st(text(r.select_one('.st')))
        meeting[k]={'average_st':st(v[0].get_text()),'start_order':number(v[1].get_text(),1,6)}
        parts[k]=text(trs[i+1].find('td')) or '公式欄空白'
    if set(order)!=LANES or any(starts.get(k) is None for k in LANES): raise ValueError('スタート展示が6艇そろわない')
    return order,starts,meeting,parts

def weather(s):
    t=table(s,'table.suimen');v=[clean(c.get_text(' ',strip=True)) for c in t.select('tbody td')]
    if len(v)!=6 or any(x in ('','-','--','―') for x in v): raise ValueError('気象がない')
    label=next((text(h) for h in s.find_all('h2') if '気象' in h.get_text()),'時点不明')
    return dict(zip(('weather','direction','wind','wave','air_temp','water_temp'),v)),label

def result(s):
    out={};pays=[]
    for r in table(s,'table.seiseki').select('tbody tr'):
        w=r.find('td',class_='waku')
        if not w: continue
        out[compact(w.get_text())]={'finish':compact(r.select_one('.chaku').get_text()),'name_time':compact(r.select_one('.name').get_text())+compact((r.select_one('.result_time') or w).get_text() if r.select_one('.result_time') else '')}
    t=table(s,'table.harai');on=False
    for r in t.select('tr'):
        cs=cells(r);v=[compact(c.get_text()) for c in cs]
        if cs and cs[0].name=='th': on=v[0]=='3連勝単式';v=v[1:]
        if on and len(v)>=2:
            combo=re.sub(r'[ー―−–-]','-',v[0]);yen=re.fullmatch(r'([\d,]+)円',v[1])
            if re.fullmatch(r'[1-6]-[1-6]-[1-6]',combo) and yen: pays.append({'combination':combo,'yen':int(yen[1].replace(',',''))})
    return need(out,'結果'),pays

def pre_inspection(s):
    """モーター抽選結果・前検タイムランキング -> {登録番号: 値}"""
    out={}
    for r in s.select('.tableBlock table tbody tr'):
        v=[compact(c.get_text()) for c in r.find_all('td',recursive=False)];m=re.match(r'(\d{4})/',v[1]) if len(v)==8 else None
        if m: out[m[1]]={'time':number(v[7],5,9),'motor_no':number(v[2],1,999)}
    if not out: raise ValueError('前検タイムがない')
    return out

def score_ranking(s):
    """得点率ランキング(全選手)。集計時点の表示も一緒に返す。"""
    t=table(s,'table.group');rows=[r for r in t.find_all('tr') if r.find('td')];out={}
    for i in range(0,len(rows)-1,2):
        main,sub=cells(rows[i]),cells(rows[i+1])
        if len(main)!=7 or len(sub)!=1: continue
        m=re.match(r'(\d{4})\s*/\s*([AB][12])\s+(.+)',text(main[1]))
        if not m: continue
        out[m.group(1)]={'rank':number(main[0].get_text(),1,100),'grade':m.group(2),'name':clean(m.group(3)),
                         'rate':number(main[2].get_text(),-20,20),'points':number(main[3].get_text(),-100,200),
                         'deduction':number(main[4].get_text(),0,100),'starts':number(main[5].get_text(),0,30),
                         'best_time':text(main[6]),'meeting_results':compact(sub[0].get_text())}
    if not out: raise ValueError('得点率ランキングが読めない')
    body=compact(s.get_text())
    asof=re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日([0-9０-９]+)日目第(\d+)R終了時点',body)
    return {'racers':out,'qualifying_finished':'予選最終日終了時点' in body,
            'final_day':'予選最終日' in body and '予選最終日終了時点' not in body,
            'asof':('-'.join((asof.group(1),asof.group(2).zfill(2),asof.group(3).zfill(2))) if asof else None),
            'asof_day_race':(int(compact(asof.group(4))),int(asof.group(5))) if asof else None}
