#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""update_draws 三源投票 + 报警离线测试（假源，不联网）。

运行：python3 scripts/test_update_draws.py
"""
import json
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_draws as ud  # noqa: E402

NOW = datetime(2026, 12, 16, 22, 30, tzinfo=ud.BEIJING)  # 周三
HTML = ('<div id="history"></div>更新至 2026-12-15 第2026335期\n'
        'var RAW = [\n["2026335","2026-12-15",9,5,5]\n];\n')


def chdd(period='2026336', date='2026-12-16', nums='0 1 7'):
    return '福彩3D 第%s期 %s 星期三 %s 走势图' % (period, date, nums)


def m500(period='2026336', nums=(0, 1, 7)):
    balls = ''.join('<span class="ball">%d</span>' % n for n in nums)
    return '<a href="shtml/sd/%s.shtml">x</a>%s' % (period, balls)


def cwl(period='2026336', nums='0,1,7'):
    return json.dumps({'result': [{'code': period, 'date': '2026-12-16(三)',
                                    'red': nums, 'blue': ''}]})


class FakeFetch:
    def __init__(self, primary=None, check=None, official=None):
        self.map = {'caihongduoduo': primary, 'm.500': check, 'cwl.gov': official}

    def __call__(self, url, headers, timeout=30):
        for key, val in self.map.items():
            if key in url:
                if val is None:
                    raise OSError('down')
                return val
        raise AssertionError(url)


class VoteTest(unittest.TestCase):
    def run_sd(self, fake):
        old = ud.fetch
        ud.fetch = fake
        try:
            return ud.process('sd', ud.TYPES['sd'], NOW, HTML)
        finally:
            ud.fetch = old

    def test_primary_down_backup_official_agree(self):
        html, did, st = self.run_sd(FakeFetch(None, m500(), cwl()))
        self.assertTrue(did)
        self.assertIn('["2026336","2026-12-16",0,1,7]', html)
        self.assertEqual(st['state'], 'appended')

    def test_conflict_official_breaks_tie(self):
        # 主源错号、副源与官方一致 -> 写副源/官方的号
        html, did, st = self.run_sd(FakeFetch(chdd(nums='9 9 9'), m500(), cwl()))
        self.assertTrue(did)
        self.assertIn('["2026336","2026-12-16",0,1,7]', html)

    def test_all_disagree_skip_conflict(self):
        html, did, st = self.run_sd(FakeFetch(
            chdd(nums='9 9 9'), m500(nums=(1, 2, 3)), cwl(nums='4,5,6')))
        self.assertFalse(did)
        self.assertEqual(st['state'], 'conflict')
        self.assertNotIn('2026336', html.split('var RAW')[1])

    def test_primary_only_still_writes(self):
        html, did, st = self.run_sd(FakeFetch(chdd(), None, None))
        self.assertTrue(did)

    def test_single_backup_never_writes(self):
        html, did, st = self.run_sd(FakeFetch(None, m500(), None))
        self.assertFalse(did)
        self.assertEqual(st['state'], 'failed')

    def test_stale_check_not_conflict(self):
        html, did, st = self.run_sd(FakeFetch(
            chdd(), m500(period='2026335', nums=(9, 5, 5)), None))
        self.assertTrue(did)


class OfficialParseTest(unittest.TestCase):
    def test_cwl_ssq(self):
        text = json.dumps({'result': [{'code': '2026144', 'date': '2026-12-15(二)',
                                        'red': '10,13,27,30,31,32', 'blue': '08'}]})
        self.assertEqual(ud.parse_cwl(text, 'ssq'),
                         ('2026144', '2026-12-15', [10, 13, 27, 30, 31, 32, 8]))

    def test_sporttery_dlt_and_pls(self):
        text = json.dumps({'value': {'list': [{
            'lotteryDrawNum': '26144', 'lotteryDrawResult': '11 23 24 26 31 06 12',
            'lotteryDrawTime': '2026-12-16'}]}})
        self.assertEqual(ud.parse_sporttery(text, 'dlt')[2],
                         [11, 23, 24, 26, 31, 6, 12])
        text5 = json.dumps({'value': {'list': [{
            'lotteryDrawNum': '26336', 'lotteryDrawResult': '8 2 0 7 1',
            'lotteryDrawTime': '2026-12-16'}]}})
        self.assertEqual(ud.parse_sporttery(text5, 'pls')[2], [8, 2, 0])


class AlertTest(unittest.TestCase):
    def status(self, state='failed', detail='x'):
        return {'kind': 'sd', 'name': '福彩3D', 'state': state,
                'period': None, 'detail': detail}

    def test_alert_after_grace_missing_today(self):
        alerts = ud.evaluate_alerts([self.status()], HTML, NOW)
        self.assertEqual(len(alerts), 1)

    def test_no_alert_before_grace(self):
        early = datetime(2026, 12, 16, 21, 30, tzinfo=ud.BEIJING)
        self.assertEqual(ud.evaluate_alerts([self.status()], HTML, early), [])

    def test_no_alert_when_today_present(self):
        html = HTML.replace('2026-12-15",9,5,5', '2026-12-16",0,1,7')
        self.assertEqual(ud.evaluate_alerts([self.status('already')], html, NOW), [])

    def test_conflict_always_alerts(self):
        alerts = ud.evaluate_alerts([self.status('conflict')], HTML, NOW)
        self.assertEqual(len(alerts), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
