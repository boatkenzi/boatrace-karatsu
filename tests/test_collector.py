import unittest
from collector import st,merge,ALL,COMBOS

class ReliabilityTests(unittest.TestCase):
    def test_odds_retry_then_success(self):
        from unittest import mock
        import collector as c
        with mock.patch.object(c,'read_national_odds',side_effect=[ValueError('odds rows not 20'),None]) as m, mock.patch.object(c.time,'sleep'):
            c.national_odds(None,{},'2026-12-31',1,'live',{})
        self.assertEqual(m.call_count,2)

    def test_odds_retry_gives_up(self):
        from unittest import mock
        import collector as c
        with mock.patch.object(c,'read_national_odds',side_effect=ValueError('x')) as m, mock.patch.object(c.time,'sleep'):
            with self.assertRaises(ValueError): c.national_odds(None,{},'2026-12-31',1,'live',{})
        self.assertEqual(m.call_count,3)

    def test_prefetch_is_frozen_against_after_race_values(self):
        import collector as c
        v=lambda x,ph,s='verified':{'status':s,'value':x,'phase':ph}
        old=c.merge({'score_rate':v('前日','prefetch')},{'score_rate':v('レース後','archive')},'archive')
        self.assertEqual(old['score_rate']['value'],'前日')
        old=c.merge({'score_rate':v(None,'prefetch','missing')},{'score_rate':v('当日','archive')},'archive')
        self.assertEqual(old['score_rate']['value'],'当日')

    def test_morning_replaces_prefetch_but_stays_frozen(self):
        import collector as c
        v=lambda x,ph:{'status':'verified','value':x,'phase':ph}
        old=c.merge({'comments':v('先取り','prefetch')},{'comments':v('朝','morning')},'morning')
        self.assertEqual(old['comments']['value'],'朝')
        old=c.merge(old,{'comments':v('夕方','archive')},'archive')
        self.assertEqual(old['comments']['value'],'朝')

K="""23KBGN
   1R       サンライズＶ                 H1800m  雨　  風  無風　 0m  波　  1cm
  着 艇 登番 　選　手　名　　ﾓｰﾀｰ ﾎﾞｰﾄ 展示 進入 ｽﾀｰﾄﾀｲﾐﾝｸ ﾚｰｽﾀｲﾑ 差し　　　
  01  2 4709 岡　村　　将　也 23  120  6.72   2    0.10     1.47.0
  02  1 5382 山　下　　心　一 51  114  6.82   1    0.18     1.49.2
  F   3 5271 杉　山　　太　陽 56  125  6.75   3   F0.01      .  . 
23KEND
"""

class ExtraItemTests(unittest.TestCase):
    def test_parse_results_and_techniques(self):
        import stats
        rows=stats.parse_results(K,'2026-12-30')
        self.assertEqual(rows,[['2026-12-30','23','1','差し','5382:2:0.18','4709:1:0.10','5271:F:F0.01','','','']])
        v=stats.venue_stats(rows,'2026-12-31')
        self.assertEqual(v['courses']['2']['winning_techniques'],{'差し':1}); self.assertEqual(v['courses']['3']['starts'],0)
        r=stats.racer_stats(rows,'2026-12-31',['5382','5271'])
        self.assertEqual(r['5382']['1']['lost_to'],{'差し':1}); self.assertEqual(r['5271']['3']['fl'],1)
    def test_no_result_lookahead(self):
        import stats
        rows=stats.parse_results(K,'2026-12-31')
        self.assertEqual(stats.venue_stats(rows,'2026-12-31')['races'],0)
        self.assertEqual(stats.racer_stats(rows,'2026-12-31',['5382']),{'5382':{}})
    def test_history_round_trip(self):
        import stats,tempfile
        rows=stats.parse_results(K,'2026-12-30')
        with tempfile.TemporaryDirectory() as d:
            stats.save(rows,d); self.assertEqual(stats.load(d),rows)
    def test_program_line(self):
        import extras
        t='23BBGN\n　１Ｒ  サンライズＶ          Ｈ１８００ｍ\n1 4566塩田北斗39福岡54A1 6.69 43.10 6.77 47.89 40 25.60151 31.33 1 5522      10\n23BEND'
        self.assertEqual(extras.parse_program(t)['1']['1'],{'registration':'4566','weight':54.0,'motor_no':40,'boat_no':151,'boat_2rate':31.33})
    def test_rank_ties_and_missing(self):
        import extras
        self.assertEqual(extras.rank({'1':6.7,'2':6.6,'3':6.7,'4':None},False),{'1':2,'2':1,'3':2})
    def test_roster_mismatch_rejected(self):
        import extras
        with self.assertRaises(ValueError): extras.extra_rates({'program':{'1':{'1':{'registration':'1'}}},'open_api':None},1,{'1':{'registration':'2'}})

def api_doc(course=None):
    ks='123456'
    return {'programs':{'stadiums':{'23':{'races':{'1':{'racers':{k:{'number':4000+int(k)} for k in ks},'preview':{'racers':{k:{'course_number':int(k),'start_timing_source':'F.01' if k=='2' else '.1'+k,'exhibition_time':6.7,'tilt_adjustment':0,'parts':[]} for k in ks}}}}}}}}

class BackupTests(unittest.TestCase):
    entry={k:{'registration':str(4000+int(k)),'name':'x'} for k in '123456'}
    def run_backup(self,f):
        import collector as c,extras
        return extras.backup_exhibition(f,{'open_api':api_doc()},1,'archive',c.field,st)
    def test_fills_only_gaps(self):
        f={'entry':{'value':self.entry},'exhibition_time':{'status':'verified','value':'公式'},'tilt':{'status':'missing','value':None}}
        done=self.run_backup(f)
        self.assertNotIn('exhibition_time',done);self.assertEqual(f['exhibition_time']['value'],'公式')
        self.assertEqual(f['tilt']['status'],'backup');self.assertEqual(f['exhibition_st']['value']['2'],st('F.01'));self.assertIn('Open API',f['tilt']['detail'])
    def test_official_value_replaces_backup(self):
        f={'entry':{'value':self.entry}};self.run_backup(f)
        merge(f,{'tilt':{'status':'verified','value':'公式','phase':'archive'}},'archive');self.assertEqual(f['tilt']['value'],'公式')
        merge(f,{'exhibition_time':{'status':'missing','value':None,'phase':'archive'}},'archive');self.assertEqual(f['exhibition_time']['status'],'backup')
    def test_roster_mismatch_not_used(self):
        e=dict(self.entry,**{'1':{'registration':'9999','name':'x'}});self.assertEqual(self.run_backup({'entry':{'value':e}}),[])
    def test_fixed_races(self):
        import extras
        t='23BBGN\n　３Ｒ  サンライズＸ          Ｈ１８００ｍ\n　４Ｒ  サンライズＹ 進入固定 Ｈ１８００ｍ\n23BEND'
        self.assertEqual(extras.fixed_races(t),{'3':False,'4':True})
    def test_propeller_marks(self):
        import collector as c
        rows=[{'reg':str(4000+int(k)),'head':'枠 プロペラ','cells':[k,'','名','52.0kg','6.70','0.0','新' if k=='3' else ' ','','']} for k in '123456']
        m=c.propeller_marks(rows,self.entry);self.assertEqual([k for k in m if m[k]['mark']=='新'],['3'])
        with self.assertRaises(ValueError): c.propeller_marks(rows[:5],self.entry)

ROW=lambda head,vals,cls='': '<tr>'+''.join(f'<td class="{cls}">{v}</td>' for v in reversed(vals))+f'<th class="col_head">{head}</th></tr>'
def card(day='20270101',race='1'):
    n=range(1,7);names=[f'選手　{k}' for k in n]
    rows=[ROW('印',['']*6),ROW('枠',list(n)),ROW('級',['A1']*6),ROW('登番',[4000+k for k in n]),ROW('選手名',names),ROW('支部',['佐　賀']*6),ROW('年齢',[30]*6),ROW('FL',['']*6),ROW('平均ST',['.15']*6)]
    rows+=[ROW(h,['5.00<br>30.0']*6) for h in ('全国勝率/2連対率','当地勝率/2連対率')]+[ROW(h,['12<br>33.3']*6) for h in ('モーターNO./2連対率','ボートNO./2連対率')]
    rows.append(ROW('モーター素性',['<span class="item_ttl">素性 ：<span class="sujyo">Ａ</span></span>']*6))
    for d,f in (('20261231','１'),('20270101','６')):
        rows.append('<tr>'+f'<td class="col_chaku"><a href="?page=raceinfo-result&targetday={d}&targetrace=3">{f}</a><span class="item_kimarite"></span></td>'*6+'</tr>');rows.append('<tr>'+'<td>二.12</td>'*6+'</tr>')
    return f'<option selected data-url="?nthday={day}&race={race}"></option><table class="syussou">'+''.join(rows)+'</table>'

class KaratsuTests(unittest.TestCase):
    def test_items(self): self.assertEqual(len(ALL),len(set(ALL)));self.assertEqual(len(ALL),46)
    def test_card_and_no_lookahead(self):
        import karatsu
        s=karatsu.soup(card());karatsu.check_page(s,'2027-01-01',1)
        entry,stats,motors,boats,marks,grade,meeting=karatsu.syussou(s,'2027-01-01')
        self.assertEqual(entry['1']['registration'],'4001');self.assertEqual(entry['6']['name'],'選手 6');self.assertEqual(grade['1'],{'素性':'A'})
        self.assertEqual([(r['day'],r['finish'],r['course'],r['st']) for r in meeting['1']],[('20261231','1',2,.12)])
    def test_wrong_page_rejected(self):
        import karatsu
        with self.assertRaises(ValueError): karatsu.check_page(karatsu.soup(card(race='2')),'2027-01-01',1)
        with self.assertRaises(ValueError): karatsu.check_page(karatsu.soup(card(day='20261231')),'2027-01-01',1)
    def test_waiting_page(self):
        import karatsu
        with self.assertRaisesRegex(ValueError,'更新待ち'): karatsu.exhibition(karatsu.soup('<p>更新までしばらくお待ちください</p>'))
    def test_missing_lane_rejected(self):
        import karatsu
        with self.assertRaises(ValueError): karatsu.groups(karatsu.soup('<table><tr><td class="waku">1</td></tr></table>').table)

class WindTests(unittest.TestCase):
    def test_relation_matches_official_labels(self):
        import wind
        # からつ公式の気象表示で確認: 北=追い風, 北西=右横風
        self.assertEqual([wind.RELATION[k] for k in ('北','北西','南')],[ '追い風','右横風','向い風']);self.assertEqual(len(wind.RELATION),9)
    def test_parse(self):
        import wind
        t="23KBGN\n   1R       予選                 H1800m  晴　  風  北　 6m  波　  6cm\n  12R       優勝戦               H1200m  曇り  風  無風　 0m  波　  0cm\n23KEND"
        self.assertEqual(wind.parse(t,'2026-12-31'),[['2026-12-31','1','晴','北','6','6'],['2026-12-31','12','曇り','無風','0','0']])
    def test_label_mismatch_rejected(self):
        import wind
        t=wind.table([['2026-12-01','23',str(i),'逃げ']+[f'{4000+c}:{c}:0.10' for c in range(1,7)] for i in range(1,13)],[['2026-12-01',str(i),'晴','北','6','3'] for i in range(1,13)],'2027-01-01')
        self.assertEqual(wind.match(t,{'direction':'北 (追い風)','wind':'6m'})['relation'],'追い風')
        with self.assertRaises(ValueError): wind.match(t,{'direction':'北 (向い風)','wind':'6m'})

class ScratchTests(unittest.TestCase):
    def f(self,blank='',empty='',hole=None):
        c={k:(None if set(k.split('-'))&set(empty) else 10.0) for k in COMBOS}
        if hole: c[hole]=None
        return {'exhibition_time':{'value':{k:None if k in blank else 6.8 for k in '123456'}},'odds':{'value':{'combinations':c}}}
    def test_found_and_none(self):
        import scratch
        self.assertEqual(scratch.find(self.f('6','6'))[0],['6']);self.assertEqual(scratch.find(self.f())[0],[])
    def test_unclear_is_not_guessed(self):
        import scratch
        for x in (self.f('123456'),self.f('2',''),self.f('','2'),self.f('','','1-2-3'),{}):
            with self.assertRaises(ValueError): scratch.find(x)
    def test_result_wins(self):
        import collector as c
        f=self.f('2','');f['result']={'value':{k:{'finish':'欠' if k=='2' else k} for k in '123456'}};c.set_scratched(f,'archive')
        self.assertEqual((f['scratched']['value'],f['scratched']['status']),(['2'],'derived'))

def ranking_doc(final=True):
    # 18位の得点率が6.00になるランキングと、対象レースの6艇
    ranking={str(5000+i):{'rate':round(9.0-0.2*i,2),'rank':i+1,'starts':5,'points':round((9.0-0.2*i)*5,1)} for i in range(30)}
    ranking['4001']={'rate':7.0,'rank':10,'starts':5,'points':35}   # 6着でも線の上
    ranking['4002']={'rate':5.8,'rank':20,'starts':5,'points':29}   # 3着以内
    ranking['4003']={'rate':3.0,'rank':40,'starts':5,'points':15}   # 1着でも届かない
    for k in '456': ranking['400'+k]={'rate':6.0,'rank':18,'starts':5,'points':30}
    scen={'1':[{'finish':i,'rate':r} for i,r in enumerate([8,7.6,7.3,7.0,6.7,6.4],1)],
          '2':[{'finish':i,'rate':r} for i,r in enumerate([7,6.6,6.2,5.9,5.6,5.3],1)],
          '3':[{'finish':i,'rate':r} for i,r in enumerate([4.2,3.9,3.6,3.3,3.0,2.8],1)]}
    for k in '456': scen[k]=[{'finish':i,'rate':r} for i,r in enumerate([7.5,7.1,6.8,6.5,6.2,6.0],1)]
    entries={r:{k:str(4000+int(k)) if r==1 else str(6000+r*10+int(k)) for k in '123456'} for r in range(1,13)}
    entries[10]['1']='4002'  # 2号艇は今日もう1走ある
    return entries,ranking,scen

class ScoringTests(unittest.TestCase):
    def test_battle_labels_final_day(self):
        import scoring
        entries,ranking,scen=ranking_doc()
        v=scoring.battle(1,entries,ranking,scen,True)
        self.assertEqual(v['stage'],'予選最終日');self.assertEqual(v['boats']['1']['border_rate'],6.0)
        self.assertEqual(v['boats']['1']['label'],'安全圏')
        self.assertEqual((v['boats']['2']['label'],v['boats']['2']['condition'][:4],v['boats']['2']['races_left_today']),('勝負駆け','3着以内',[1,10]))
        self.assertEqual(v['boats']['3']['label'],'届かない')
        self.assertEqual(v['boats']['2']['needed_points'],13)  # 6.0*(5+2)-29
    def test_battle_labels_not_final(self):
        import scoring
        entries,ranking,scen=ranking_doc()
        v=scoring.battle(1,entries,ranking,scen,False)
        self.assertEqual(v['boats']['1']['label'],'今日は線の上を保てる')
        self.assertEqual(v['boats']['2']['label'],'今日の着順しだいで線の上')
    def test_border_needs_18(self):
        import scoring
        entries,ranking,scen=ranking_doc()
        with self.assertRaises(ValueError): scoring.battle(1,entries,{'4001':ranking['4001']},scen,True)
    def test_ranking_parse(self):
        import karatsu
        rows=''.join(f"<tr><td>{i}</td><td>{5000+i} / A1 選手{i}</td><td>{9-0.1*i:.2f}</td><td>{50-i}</td><td></td><td>5</td><td>1'47\"0</td></tr><tr><td>１ ２</td></tr>" for i in range(1,25))
        s=karatsu.soup(f"<p>予選最終日終了時点のデータを表示しています 2027年1月1日 ４日目 第12R終了時点</p><table class='group'>{rows}</table>")
        r=karatsu.score_ranking(s)
        self.assertEqual(len(r['racers']),24);self.assertTrue(r['qualifying_finished']);self.assertEqual(r['asof'],'2027-01-01');self.assertEqual(r['asof_day_race'],(4,12))
    def test_leg_marks(self):
        import karatsu
        cell='<span class="item_ttl">出足 ：<img src="/sp/page/yosou/images/ico-mark-01.svg"></span><span class="item_ttl">伸び足：<img src="/sp/page/yosou/images/ico-mark-02.svg"></span><span class="item_ttl">素性 ：<span class="sujyo">Ｂ</span></span>'
        html=card().replace('<span class="item_ttl">素性 ：<span class="sujyo">Ａ</span></span>',cell)
        grade=karatsu.syussou(karatsu.soup(html),'2027-01-01')[5]
        self.assertEqual(grade['1'],{'出足':'◎','伸び足':'○','素性':'B'})

class FormTests(unittest.TestCase):
    def test_period_stats_no_lookahead(self):
        import collector as c,form,stats
        rows=stats.parse_results(K,'2026-12-30')+stats.parse_results(K,'2027-01-01')
        f={'entry':{'value':{k:{'registration':r} for k,r in zip('123456',['5382','4709','5271','4004','4005','4006'])}}}
        form.apply(f,rows,'2027-01-01','23','morning',c.field,c.failure)
        v=f['period_stats'];self.assertEqual(v['status'],'derived')
        self.assertEqual(v['value']['1']['course'],1);self.assertEqual(v['value']['1']['1か月']['starts'],1)
        self.assertEqual(v['value']['1']['当地1年']['top2_rate'],100.0)

if __name__=='__main__': unittest.main()
