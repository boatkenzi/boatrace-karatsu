import unittest
from collector import st,merge,ALL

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
    def test_items(self): self.assertEqual(len(ALL),len(set(ALL)));self.assertEqual(len(ALL),40)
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

if __name__=='__main__': unittest.main()
