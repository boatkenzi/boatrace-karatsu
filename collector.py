"""からつ公式スマホ優先。未確認値は補完せず、時点と出典を保存する。芦屋の収集プログラムと同じ形で保存する。"""
import argparse, json, re, unicodedata, time, shutil
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path
from urllib.parse import urlencode, urlparse, parse_qs
import extras, form, karatsu, scratch, scoring, stats, wind

JST=timezone(timedelta(hours=9))
BASE='https://www.boatrace-karatsu.jp/sp/index.php'
NATIONAL='https://www.boatrace.jp/owpc/pc/race/'
LANES=set(str(i) for i in range(1,7))
COMBOS={'-'.join(x) for x in permutations('123456',3)}
EARLY=('entry','racer_stats','motor_rate','comments','motor_history','motor_previous_evaluation','ability','meeting_results','reporter_prediction','course_last10','course_stats','score_rate','qualification_scenarios')
LATER=('meeting_st','exhibition_st','entry_order','exhibition_time','lap_time','turn_time','straight_time','tilt','parts','exhibition_weather','start_exhibition_evaluation','odds','result','payout','race_weather')
# からつ公式だけにある項目
VENUE_EARLY=('recent_meetings','pre_inspection_time','leg_evaluation')
VENUE_LATER=('expert_prediction','exhibition_rating','latest_comments','scratched')
WIND=('venue_wind_stats','wind_match')  # 風と波ごとの唐津の傾向。wind_matchは展示の風と突き合わせた結果
FORM=('period_stats',)  # 期間ごとのコース別成績
FREEZE={'comments','score_rate','qualification_scenarios','leg_evaluation','qualification_battle'}
ALL=EARLY+LATER+extras.EXTRA+VENUE_EARLY+VENUE_LATER+WIND+FORM+('qualification_battle',)
# レース前に出る項目だけを集めるモード。prefetchは前日の先取りで、朝の値で更新できる。
EARLY_PHASES=('prefetch','morning')
OK=('verified','derived','backup')

def now(): return datetime.now(JST).isoformat(timespec='seconds')

def clean(v): return unicodedata.normalize('NFKC',str(v or '')).strip()

def compact(v): return re.sub(r'\s+','',clean(v))

def number(v,low,high):
    s=compact(v).replace(',','')
    if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)',s): return None
    n=float(s)
    return n if low<=n<=high else None

def st(v):
    s=compact(v)
    if re.fullmatch(r'[FL]\.\d{2}',s): return s
    n=number(s,0,1)
    return n

def national_url(page, day, race): return NATIONAL+page+'?'+urlencode({'hd':day.replace('-',''),'jcd':'23','rno':race})

def cell(row,i): return row[i]['text']

def field(d,name,value,url,phase,detail=None,status='verified'):
    d[name]={'status':status,'value':value,'source':url,'collected_at':now(),'phase':phase}
    if detail: d[name]['detail']=detail

def failure(d, names, url, phase, exc):
    for n in names:
        if n not in d: field(d,n,None,url,phase,str(exc)[:250],'missing')

def weather_reference(label,race):
    # Official weather displayed with start exhibition: previous-race observation is accepted
    # as the reference, not as an observation made at the actual exhibition instant.
    label=compact(label)
    if re.search(r'展示(?:時点|時)(?!点不明|不明)',label):
        return 'verified','公式展示欄の気象'
    m=re.search(r'(\d{1,2})R(?:終了)?時点',label)
    if m and int(m.group(1))==race-1 and race>1:
        return 'verified','公式展示欄の直前レース時点の気象（実際の展示時刻の測定値とは区別）'
    return 'partial','観測時点が対象レースの展示前と確認できない'

def local_url(page, day=None, race=None):
    q={'page':page}
    if day: q['nthday']=day.replace('-','')
    if race: q['race']=race
    return BASE+'?'+urlencode(q)

def fetch(page, url, parse, tries=2):
    """ページを開いて読み取る。読み込み途中で失敗したときだけ1回やり直す。"""
    for attempt in range(tries):
        try:
            page.goto(url,wait_until='load',timeout=30000)
            return parse(karatsu.soup(page.content()))
        except Exception as e:
            if attempt==tries-1 or '更新待ち' in str(e): raise
            time.sleep(2)
        finally: time.sleep(.5)

def complete(v): return all(x is not None for x in v.values())

def read_entry(page, d, day, race, phase, program):
    url=local_url('yosou-syussou',day,race)
    def parse(s):
        karatsu.check_page(s,day,race);return karatsu.syussou(s,day)
    entry,racers,motors,boats,marks,grade,meeting=fetch(page,url,parse)
    official=(program or {}).get(str(race))
    if official and any((official.get(k) or {}).get('registration')!=entry[k]['registration'] for k in LANES): raise ValueError('公式番組表と出走表の登録番号が違う')
    field(d,'entry',entry,url,phase,detail='公式番組表と登録番号を照合済み' if official else '公式番組表との照合は未完了')
    field(d,'racer_stats',racers,url,phase)
    field(d,'motor_rate',motors,url,phase,status='verified' if all(complete(x) for x in motors.values()) else 'partial')
    field(d,'meeting_results',meeting,url,phase,detail='対象日より前の結果だけを保存')
    field(d,'leg_evaluation',grade,url,phase,detail='出走表のモーター素性欄。出足・伸び足の印と素性(A〜C)。回り足と数値のモーター評価はからつ公式にない',
          status='verified' if all({'出足','伸び足','素性'}<=set(g) and all(g.values()) for g in grade.values()) else 'partial')
    return entry,marks,grade

def local_early(page, d, day, race, phase, entry, marks, grade, done, pre):
    def tab(names, name, parse, put):
        """すでに取れている項目のページは開かない。レース後の値での上書きも防ぐ。"""
        if all(n in done for n in names): return
        url=local_url('yosou-'+name,day,race)
        def run(s):
            v=parse(s);karatsu.check_page(s,day,race,entry);return v
        try: put(fetch(page,url,run),url)
        except Exception as e: failure(d,names,url,phase,e)
    tab(['comments'],'comment',lambda s:karatsu.comments(s)[0],lambda v,u:field(d,'comments',v,u,phase,status='verified' if all(v.values()) else 'partial'))
    def motor(v,u):
        field(d,'motor_history',{k:[{a:m[a] for a in ('motor_no','racer','results')} for m in x] for k,x in v.items()},u,phase,detail='新しい節から順')
        field(d,'motor_previous_evaluation',{k:{'grade':x[0]['grade'],'previous_racer':x[0]['racer'],'previous_results':x[0]['results'],'evaluation':x[0]['comment'],'marks':grade.get(k,{})} for k,x in v.items()},u,phase)
    tab(['motor_history','motor_previous_evaluation'],'motorsoukatsu',karatsu.motors_summary,motor)
    tab(['ability'],'nouryoku',karatsu.ability,lambda v,u:field(d,'ability',v,u,phase))
    tab(['course_last10'],'waku10',karatsu.last10,lambda v,u:field(d,'course_last10',v,u,phase,detail='枠番別。進入の空欄は枠なり',status='verified' if all(x['count']==10 for x in v.values()) else 'partial'))
    def score(v,u):
        field(d,'score_rate',v[0],u,phase,status='verified' if all(x['rate'] is not None for x in v[0].values()) else 'partial')
        field(d,'qualification_scenarios',v[1],u,phase,status='verified' if all(y['rate'] is not None for x in v[1].values() for y in x) else 'partial')
    tab(['score_rate','qualification_scenarios'],'tokuhayami',karatsu.score,score)
    tab(['reporter_prediction'],'zenjitsuyosou',karatsu.prediction,lambda v,u:field(d,'reporter_prediction',{**v,'marks':marks},u,phase,detail='記者予想（前日）・JLCデータ予想・出走表の印'))
    national={}
    tab(['recent_meetings'],'zenkoku',lambda s:karatsu.recent_meetings(s,'table.tbl_zenkoku'),lambda v,u:national.update(v))
    if national: tab(['recent_meetings'],'touchi',lambda s:karatsu.recent_meetings(s,'table.tbl_touchi'),lambda v,u:field(d,'recent_meetings',{k:{'national':national[k],'karatsu':v[k]} for k in v},u,phase,detail='全国と当地の近況3節'))
    if 'course_stats' not in done:
        url=local_url('raceinfo-racecourse',race=race)
        def course(s):
            karatsu.check_names(s,entry);return karatsu.course_stats(s)
        try:
            v=fetch(page,url,course);field(d,'course_stats',v,url,phase,status='verified' if all(x['entry_rate'] is not None and x['average_st'] is not None and all(y is not None for y in x['finish_rates']) for a in v.values() for x in a) else 'partial')
        except Exception as e: failure(d,['course_stats'],url,phase,e)
    if 'pre_inspection_time' not in done:
        url=local_url('raceinfo-timerank')
        try:
            v={k:pre[e['registration']] for k,e in entry.items()};field(d,'pre_inspection_time',v,url,phase)
        except (KeyError,TypeError): failure(d,['pre_inspection_time'],url,phase,'前検タイム未取得')

def local_later(page, d, day, race, phase, entry):
    def tab(names, name, parse, put, names_from_page=True):
        url=local_url('yosou-'+name,day,race)
        def run(s):
            v=parse(s);karatsu.check_page(s,day,race,entry if names_from_page else None);return v
        try: put(fetch(page,url,run),url)
        except Exception as e: failure(d,names,url,phase,e)
    def times(v,u):
        for n in ('exhibition_time','lap_time','turn_time','straight_time','tilt','exhibition_rating'): field(d,n,v[n],u,phase,status='verified' if complete(v[n]) else 'partial')
    tab(['exhibition_time','lap_time','turn_time','straight_time','tilt','exhibition_rating'],'tenjitime',karatsu.exhibition,times)
    def start(v,u):
        (order,starts,meeting,parts),w=v
        field(d,'meeting_st',meeting,u,phase,status='verified' if all(x['average_st'] is not None for x in meeting.values()) else 'partial')
        field(d,'entry_order',order,u,phase);field(d,'exhibition_st',starts,u,phase);field(d,'parts',parts,u,phase)
        field(d,'start_exhibition_evaluation',{'order':order,'st':starts,'method':'official measured data only; no invented grade'},u,phase,status='derived')
        if isinstance(w,str): failure(d,['exhibition_weather'],u,phase,w);return
        status,description=weather_reference(w[1],race);field(d,'exhibition_weather',w[0],u,phase,detail=w[1]+'；'+description,status=status)
        d['exhibition_weather']['observation_label']=w[1];d['exhibition_weather']['reference_only']='展示時' not in compact(w[1])
    def both(s):
        a=karatsu.start_exhibition(s)
        try: return a,karatsu.weather(s)
        except ValueError as e: return a,str(e)
    tab(['meeting_st','entry_order','exhibition_st','parts','start_exhibition_evaluation','exhibition_weather'],'sttenji',both,start)
    tab(['expert_prediction'],'cyokuzenyosou',karatsu.expert,lambda v,u:field(d,'expert_prediction',v,u,phase,detail='からつ専属解説者の直前予想'))
    def latest(s):
        v=karatsu.comments(s)[1]
        if not any(v.values()): raise ValueError('更新待ち: 直前コメント')
        return v
    tab(['latest_comments'],'comment',latest,lambda v,u:field(d,'latest_comments',v,u,phase,detail='直前コメント。ない艇は空欄',status='verified' if all(v.values()) else 'partial'))
    def finish(s):
        r,p=karatsu.result(s)
        if any(not r[k]['name_time'].startswith(compact(entry[k]['name'])) for k in LANES): raise ValueError('結果の選手名が出走表と違う')
        try: w=karatsu.weather(s)[0]
        except ValueError as e: w=str(e)
        return r,p,w
    def put(v,u):
        field(d,'result',v[0],u,phase,status='local_only')
        if v[1]: field(d,'payout',v[1],u,phase,status='local_only')
        else: failure(d,['payout'],u,phase,'三連単の払戻がない')
        if isinstance(v[2],str): failure(d,['race_weather'],u,phase,v[2])
        else: field(d,'race_weather',v[2],u,phase)
    tab(['result','payout','race_weather'],'result',finish,put,names_from_page=False)

def odds_rows(rows):
    if len(rows)!=20: raise ValueError('odds rows not 20')
    out={};second=[]
    for i,row in enumerate(rows):
        step=3 if i%4==0 else 2
        if len(row)!=step*6: raise ValueError('odds matrix shape')
        if step==3: second=[cell(row,j*step) for j in range(6)]
        for j in range(6):
            third=cell(row,j*step+step-2); raw=cell(row,j*step+step-1)
            k=f'{j+1}-{second[j]}-{third}'
            if k not in COMBOS or k in out: raise ValueError('odds combination mismatch')
            out[k]=number(raw,1,100000000)
    if set(out)!=COMBOS: raise ValueError('odds 120 combinations mismatch')
    return out

def national_odds(page,d,day,race,phase,entry,tries=3):
    # 表の描き替え中に読むと行数が欠けるため、間を置いて読み直す。
    for attempt in range(tries):
        try: return read_national_odds(page,d,day,race,phase,entry)
        except Exception:
            if attempt==tries-1: raise
            time.sleep(2*(attempt+1))

def read_national_odds(page,d,day,race,phase,entry):
    url=national_url('odds3t',day,race)
    page.goto(url,wait_until='domcontentloaded',timeout=30000)
    if parse_qs(urlparse(page.url).query)!={'hd':[day.replace('-','')],'jcd':['23'],'rno':[str(race)]}: raise ValueError('national odds date/race mismatch')
    page.locator('table').first.wait_for(state='attached',timeout=12000)
    candidates=page.locator('table').evaluate_all('''ts=>ts.map((t,i)=>({i,h:t.querySelector('thead')?.textContent.trim()||'',n:t.querySelectorAll('tbody tr').length}))''')
    matches=[x for x in candidates if x['n']==20 and all(compact(v['name']) in compact(x['h']) for v in entry.values())]
    if len(matches)!=1: raise ValueError('national odds roster/matrix not unique')
    rows=page.locator('table').nth(matches[0]['i']).evaluate('''t=>Array.from(t.querySelectorAll('tbody tr')).map(r=>Array.from(r.cells).map(c=>({text:c.textContent.trim().normalize('NFKC').replace(/\\s+/g,' ').trim()})))''')
    value=odds_rows(rows)
    closed=page.get_by_text('締切時オッズ',exact=True).count()>0
    field(d,'odds',{'type':'closing' if closed else 'snapshot','combinations':value},url,phase,detail='全国公式補助。取得時点を記録',status='verified' if all(v is not None for v in value.values()) else 'partial')

def national_tables(tables,entry):
    finish={}; payouts=[]
    for table in tables:
        heads=[compact(x) for x in table['headers']]
        for row in table['rows']:
            r=[compact(x) for x in row]
            if {'着','枠','ボートレーサー','レースタイム'}.issubset(heads) and len(r)>=4 and r[1] in LANES:
                k=r[1]; e=entry[k]; ident=e['registration']+compact(e['name'])
                if k in finish or r[2]!=ident or not r[0]: raise ValueError('national result identity mismatch')
                finish[k]={'finish':r[0],'name_time':compact(e['name'])+r[3]}
            if {'勝式','組番','払戻金'}.issubset(heads) and len(r)>=3 and r[0]=='3連単':
                combo=r[1]; amount=re.fullmatch(r'¥?([0-9,]+)円?',r[2])
                if combo not in COMBOS or amount is None: raise ValueError('national payout layout mismatch')
                payouts.append({'combination':combo,'yen':int(amount.group(1).replace(',',''))})
    return finish,payouts

def before_info(page,d,day,race,phase,entry):
    """全国公式の直前情報から、安定板の使用と新プロペラへの交換を読む。"""
    url=national_url('beforeinfo',day,race)
    page.goto(url,wait_until='domcontentloaded',timeout=30000)
    if parse_qs(urlparse(page.url).query)!={'hd':[day.replace('-','')],'jcd':['23'],'rno':[str(race)]}: raise ValueError('beforeinfo date/race mismatch')
    page.locator('a[href*="toban="]').first.wait_for(state='attached',timeout=12000)
    rows=page.locator('table tbody').evaluate_all('''bs=>bs.filter(b=>b.querySelector('a[href*="toban="]')).map(b=>({reg:(b.querySelector('a[href*="toban="]').href.match(/toban=(\\d{4})/)||[])[1],head:b.closest('table').querySelector('thead')?.textContent||'',cells:Array.from(b.querySelectorAll('td')).map(c=>c.textContent.trim())}))''')
    marks=propeller_marks(rows,entry)
    field(d,'stabilizer','安定板使用' in compact(page.locator('body').text_content()),url,phase,detail='全国公式の直前情報に「安定板使用」の表示があるか')
    # 展示タイム欄が空なら展示前。空欄を「交換なし」と決めつけない。
    if any(marks[k]['exhibition'] for k in LANES): field(d,'new_propeller',{k:v['mark']=='新' for k,v in marks.items()},url,phase)
    else: field(d,'new_propeller',None,url,phase,'展示前のため未確定','missing')

def propeller_marks(rows,entry):
    regs={e['registration']:k for k,e in entry.items()};out={}
    for r in rows:
        if r['reg'] in regs and 'プロペラ' in compact(r['head']) and len(r['cells'])>7:
            out[regs[r['reg']]]={'exhibition':clean(r['cells'][4]),'mark':clean(r['cells'][6])}
    if set(out)!=LANES or any(v['mark'] not in ('','新') for v in out.values()): raise ValueError('beforeinfo propeller layout mismatch')
    return out

def national_check(page,d,day,race,phase,entry):
    if not any(d.get(k,{}).get('value') for k in ('result','payout')): return
    url=national_url('raceresult',day,race)
    page.goto(url,wait_until='domcontentloaded',timeout=30000)
    if parse_qs(urlparse(page.url).query)!={'hd':[day.replace('-','')],'jcd':['23'],'rno':[str(race)]}: raise ValueError('national result date/race mismatch')
    tables=page.locator('table').evaluate_all('''ts=>ts.map(t=>({headers:Array.from(t.querySelectorAll('thead th')).map(x=>x.innerText.trim()),rows:Array.from(t.querySelectorAll('tbody tr')).map(r=>Array.from(r.cells).map(c=>c.innerText.trim()))}))''')
    finishes,payouts=national_tables(tables,entry)
    local=d.get('result',{}).get('value') or {}
    if set(finishes)==LANES and set(local)==LANES and all(compact(local[k]['finish'])==finishes[k]['finish'] and compact(local[k]['name_time'])==finishes[k]['name_time'] for k in LANES):
        d['result'].update(status='verified',crosscheck=url,crosschecked_at=now(),detail='全6艇の艇番・登録番号・氏名・着順・タイムを全国公式と照合')
    elif 'result' in d: d['result']['crosscheck_note']='全国公式の全着順照合未完了'
    localp=d.get('payout',{}).get('value') or []
    if payouts and sorted((p['combination'],p['yen']) for p in payouts)==sorted((p['combination'],p['yen']) for p in localp):
        d['payout'].update(status='verified',crosscheck=url,crosschecked_at=now(),detail='全国公式の三連単組番・払戻金と一致')
    elif 'payout' in d: d['payout']['crosscheck_note']='全国公式の三連単払戻照合未完了'

def merge(old,new,phase):
    for key,v in new.items():
        existing=old.get(key,{})
        # Never erase successfully collected values or morning snapshots with a later failure.
        # レース前に取れた値は、レース後の値で上書きしない。前日の先取りは当日朝の値でだけ更新できる。
        if key in FREEZE and existing.get('value') is not None and (existing.get('phase')=='morning' or (existing.get('phase')=='prefetch' and phase not in EARLY_PHASES)): continue
        if existing.get('status') in ('verified','derived') and v['status'] in ('missing','partial','local_only'): continue
        if phase=='morning' or v['status'] not in ('missing','partial') or existing.get('value') is None:
            old[key]=v
        elif existing.get('status')!='verified' and v.get('value') is not None: old[key]=v
    return old

def meeting_status(page, day):
    url=NATIONAL+'index?'+urlencode({'hd':day.replace('-','')})
    page.goto(url,wait_until='domcontentloaded',timeout=30000)
    expected=f'{int(day[5:7])}月{int(day[8:10])}日のレース情報'
    if not page.get_by_text(expected,exact=True).count(): return 'unknown'
    links=page.locator('a[href*="/race/racelist"]').evaluate_all('xs=>xs.map(x=>x.href)')
    dates=[parse_qs(urlparse(x).query) for x in links]
    venues={q['jcd'][0] for q in dates if q.get('hd')==[day.replace('-','')] and q.get('jcd')}
    return 'held' if '23' in venues else ('not_held' if venues else 'unknown')

def results_with_weather(day):
    """競走成績を1回だけ取り、風と波も一緒に保存する。"""
    text=stats.download('K',day)
    try: wind.add(text,day)
    except Exception as e: print('風と波の保存失敗:',day,str(e)[:100])
    return text

def set_wind(f, table, phase):
    if not table: failure(f,WIND,stats.OD2,phase,'風と波の記録がない');return
    field(f,'venue_wind_stats',table,stats.OD2,phase,detail='公式競走成績から自作集計。対象日より前の過去365日。風と波は各レースの公式記録',status='derived')
    w=f.get('exhibition_weather') or {}
    if not w.get('value'): failure(f,['wind_match'],stats.OD2,phase,'展示前のため未確定');return
    try: field(f,'wind_match',wind.match(table,w['value']),stats.OD2,phase,detail='展示時の風(レース中の風ではない)に合う過去の傾向。course1_range は1コース1着率の95%区間',status='derived')
    except (ValueError,KeyError) as e:
        f.pop('wind_match',None);failure(f,['wind_match'],stats.OD2,phase,e)

def set_scratched(f, phase):
    source=(f.get('odds') or {}).get('source') or ''
    try: boats,why=scratch.find(f)
    except ValueError as e:
        if (f.get('scratched') or {}).get('value') is None: f.pop('scratched',None);failure(f,['scratched'],source,phase,e)
        return
    field(f,'scratched',boats,source,phase,detail=f'根拠: {why}。空なら欠場なし',status='derived')

def set_battle(doc, race, ranking, phase):
    """勝負駆け。公式得点率ランキングと公式得点率早見から計算し、レース後は上書きしない。"""
    f=doc['races'][str(race)]['fields'];url=local_url('raceinfo-tokutenrank')
    try:
        if not ranking: raise ValueError('得点率ランキング未取得')
        if ranking.get('qualifying_finished'): raise ValueError('予選終了後のため表示なし')
        if ranking.get('asof') and ranking['asof']>doc['date']: raise ValueError('ランキングの集計時点が対象日より後')
        entries={int(n):{k:e['registration'] for k,e in x['fields']['entry']['value'].items()}
                 for n,x in doc['races'].items() if (x['fields'].get('entry') or {}).get('value')}
        if len(entries)!=12: raise ValueError('当日の全レースの出走表がそろっていない')
        scen=(f.get('qualification_scenarios') or {}).get('value')
        rates=(f.get('score_rate') or {}).get('value')
        if not scen or not rates: raise ValueError('得点率早見が未取得(予選最終日までの表示)')
        for k,reg in entries[race].items():
            a,b=rates[k]['rate'],(ranking['racers'].get(reg) or {}).get('rate')
            if a is None or b is None or abs(a-b)>0.005: raise ValueError('ランキングと得点率早見の時点が合わない')
        value=scoring.battle(race,entries,ranking['racers'],scen,ranking.get('final_day',False))
    except Exception as e:
        if (f.get('qualification_battle') or {}).get('value') is None:
            f.pop('qualification_battle',None);failure(f,['qualification_battle'],url,phase,e)
        return
    field(f,'qualification_battle',value,url,phase,
          detail='公式得点率ランキングと公式得点率早見から計算。18位を準優の線とみなす。線は他の選手の結果で動く',status='derived')

def main():
    from playwright.sync_api import sync_playwright
    p=argparse.ArgumentParser();p.add_argument('--date',default=datetime.now(JST).date().isoformat());p.add_argument('--phase',choices=['prefetch','morning','archive','night','live'],default='live');p.add_argument('--race',type=int,choices=range(1,13));a=p.parse_args()
    datetime.strptime(a.date,'%Y-%m-%d');path=Path('data')/(a.date+'.json');path.parent.mkdir(exist_ok=True)
    doc=json.loads(path.read_text()) if path.exists() else {'schema':1,'venue':'唐津','venue_code':'23','date':a.date,'races':{}}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,**({'channel':'chrome'} if shutil.which('google-chrome') else {}));context=browser.new_context(viewport={'width':390,'height':844},locale='ja-JP',timezone_id='Asia/Tokyo');page=context.new_page()
        try: status=meeting_status(page,a.date)
        except Exception: status='unknown'
        doc['meeting_status']=status
        if status=='not_held' and not doc['races']:
            doc['updated_at']=now();path.write_text(json.dumps(doc,ensure_ascii=False,indent=2));print('非開催日: 欠損率の対象外');browser.close();return
        if a.phase=='prefetch':
            try: fetch(page,local_url('yosou-syussou',a.date,a.race or 1),lambda s:karatsu.check_page(s,a.date,a.race or 1))
            except Exception as e: print('先取り: からつ公式に翌日分がまだないため保存しない',str(e)[:100]);browser.close();return
        # 追加項目の元データは1回だけ用意する。失敗しても本体の収集は続ける。
        history=[];venue=None;src={'program':None,'fixed':{},'open_api':None};pre=None
        try: history=stats.update(datetime.now(JST).date().isoformat(),fetch=results_with_weather);venue=stats.venue_stats(history,a.date)
        except Exception as e: print('統計更新失敗:',str(e)[:200])
        breeze=None
        try: breeze=wind.table(history,wind.load(),a.date)
        except Exception as e: print('風の傾向の計算失敗:',str(e)[:200])
        ranking=None
        if a.phase!='night':
            try: ranking=fetch(page,local_url('raceinfo-tokutenrank'),karatsu.score_ranking)
            except Exception as e: print('得点率ランキング取得失敗:',str(e)[:100])
        try: src=extras.load_sources(a.date)
        except Exception as e: print('追加データ取得失敗:',str(e)[:200])
        if a.phase!='night':
            try: pre=fetch(page,local_url('raceinfo-timerank'),karatsu.pre_inspection)
            except Exception as e: print('前検タイム取得失敗:',str(e)[:100])
        for race in ([a.race] if a.race else range(1,13)):
            rec=doc['races'].setdefault(str(race),{'fields':{},'attempts':[]});old=rec['fields'];new={};entry=old.get('entry',{}).get('value')
            if a.phase!='night':
                done=set() if a.phase in EARLY_PHASES else {n for n in EARLY+VENUE_EARLY if old.get(n,{}).get('status') in OK}
                try: entry,marks,grade=read_entry(page,new,a.date,race,a.phase,src['program'])
                except Exception as e: failure(new,EARLY+VENUE_EARLY,local_url('yosou-syussou',a.date,race),a.phase,e)
                else:
                    local_early(page,new,a.date,race,a.phase,entry,marks,grade,done,pre)
                    if a.phase not in EARLY_PHASES: local_later(page,new,a.date,race,a.phase,entry)
            if a.phase not in EARLY_PHASES and entry:
                try: national_odds(page,new,a.date,race,a.phase,entry)
                except Exception as e: failure(new,['odds'],national_url('odds3t',a.date,race),a.phase,e)
                try: before_info(page,new,a.date,race,a.phase,entry)
                except Exception as e: failure(new,['stabilizer','new_propeller'],national_url('beforeinfo',a.date,race),a.phase,e)
                try:
                    for k in ('result','payout'):
                        if k not in new and k in old: new[k]=old[k].copy()
                    national_check(page,new,a.date,race,a.phase,entry)
                except Exception as e: print(f'{race}R 結果の照合: {str(e)[:180]}')
            rec['fields']=merge(old,new,a.phase)
            # 締切前のオッズは、確定オッズで消えないよう別に残す。
            if (new.get('odds',{}).get('value') or {}).get('type')=='snapshot': rec['fields']['odds_before']=new['odds'].copy()
            try:
                if a.phase not in EARLY_PHASES and not (rec['fields'].get('scratched') or {}).get('value'):
                    filled=extras.backup_exhibition(rec['fields'],src,race,a.phase,field,st)
                    if filled: print(f'{race}R Open APIで補完:',', '.join(filled))
            except Exception as e: print(f'{race}R 展示の予備: {str(e)[:180]}')
            try: extras.apply(rec['fields'],race,a.phase,src,venue,history,a.date,field)
            except Exception as e: print(f'{race}R 追加項目: {str(e)[:180]}')
            set_wind(rec['fields'],breeze,a.phase);form.apply(rec['fields'],history,a.date,'23',a.phase,field,failure)
            if a.phase not in EARLY_PHASES: set_scratched(rec['fields'],a.phase)
            rec['attempts'].append({'at':now(),'phase':a.phase,'statuses':{k:v['status'] for k,v in new.items()}})
            rec['missing']=[k for k in ALL if rec['fields'].get(k,{}).get('status') not in OK]
            rec['missing_rate']=round(len(rec['missing'])/len(ALL),4)
            print(f'{race}R: {len(ALL)-len(rec["missing"])}/{len(ALL)} verified; missing/partial: {", ".join(rec["missing"])}',flush=True)
            doc['updated_at']=now();tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(doc,ensure_ascii=False,indent=2));tmp.replace(path)
        # 勝負駆けは、当日の全レースの出走表がそろってから計算する。
        if a.phase in EARLY_PHASES+('live',):
            for race in ([a.race] if a.race else range(1,13)):
                if str(race) not in doc['races']: continue
                set_battle(doc,race,ranking,a.phase);rec=doc['races'][str(race)]
                rec['missing']=[k for k in ALL if rec['fields'].get(k,{}).get('status') not in OK]
                rec['missing_rate']=round(len(rec['missing'])/len(ALL),4)
            tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(doc,ensure_ascii=False,indent=2));tmp.replace(path)
        browser.close()
    print(path)

if __name__=='__main__': main()
