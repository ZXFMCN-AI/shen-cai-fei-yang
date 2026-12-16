#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""神彩飞扬开奖自动同步（GitHub Actions 用）v2：八个彩种 + 试机号

每晚 21:20-22:00（北京时间）由 GitHub Actions 定时运行：
- 判断哪些彩种已到开奖时间（开奖日 + 开奖时刻，Asia/Shanghai）；
- 从开奖助手 81888（主源，kjih 静态表格）抓当期期号 + 开奖号码
  （只取“开奖号码”列，绝不取“开机号”列；-- 表示未开奖，跳过该行）；
- 用 500 彩票网手机站 m.500.com（副源）交叉核对，期号和号码都对上才写；
  副源抓不到只记警告、仍以主源为准；两处对不上就跳过该彩种，绝不写错数；
- 把新行追加进 index.html 对应的 JS 数据数组，并同步更新该彩种
  “更新至”文案、数据范围期号、数据注释里的期数范围 / 总期数 / 截至日期
  （文案更新失败只警告，不回滚已追加的数据行）；
- 福彩3D / 排列三另外从乐彩网 17500 试机号页（/chart/3d-sjh.html、/chart/pl3-sjh.html）
  同步试机号到 SD_TEST / PL3_TEST
  （只保留最近 30 期；试机号各站不一致、无官方源，页面已标注「试机号（神彩飞扬）仅供参考」；
  傍晚时段（北京时间 16:30-19:00）Actions 也会跑本脚本，试机号一出即同步，
  未开奖期数不会被误加——开奖号码为 -- 的行一律跳过）；
- 双色球 / 大乐透另外从 datachart.500.com 历史页“奖池奖金”列同步奖池
  到页面 POOL 标记段；抓不到或期号与页面最新开奖对不上就 amount 写 null
  （页面自动不显示），绝不编数；
- 统计全部由页面自己的 JS 根据数组现算，不用改别处；
- 该期已在库里就跳过（幂等）；没公布或抓不到就跳过该彩种，不报错退出。

期号绝不按日期推算：期号一律从源站页面解析（81888 表格里的 3 位短号、
500 手机站 canonical 链接里的 5 位 / 7 位号），只做“补年份前缀”的格式归一；
开奖日期用 81888 表格里的星期字段相对今天推导（同日为当天，跨日为最近的那个星期 X）。

只用标准库。测试可用环境变量 LOTTERY_NOW="YYYY-MM-DD HH:MM"（北京时间）
覆盖当前时间；用 --file 指定要改的 index.html（默认 ./index.html）。
"""

import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8))
WEEKDAY_CN = {'一': 0, '二': 1, '三': 2, '四': 3, '五': 4, '六': 5, '日': 6, '天': 6}

UA_DESKTOP = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
              'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'}
UA_MOBILE = {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
             'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1'}

# draw: (hour, minute) 北京时间；weekdays: Python weekday，Mon=0；None 表示每天
# anchor: 页面里该彩种 desc 文案之前最近的唯一 id，用来定位“更新至”文案
# test_array / test_urls: 试机号对象名与乐彩网 17500 试机号页地址（仅福彩3D / 排列三，
# 2026-12-16 站内导航实测的真实地址；此前猜的 /tool/*-allm.html 全是 404）
TYPES = {
    'sd': {
        'name': '福彩3D', 'array': 'RAW', 'anchor': 'id="history"',
        'draw': (21, 15), 'weekdays': None,
        'primary': 'https://kjh.81888.cn/kjih/fcsd/300.html',
        'check': 'https://m.500.com/info/kaijiang/sd/',
        'test_array': 'SD_TEST',
        'test_urls': ['https://www.17500.cn/chart/3d-sjh.html'],
    },
    'ssq': {
        'name': '双色球', 'array': 'SSQ_RAW', 'anchor': 'id="ssqCheckOut"',
        'draw': (21, 15), 'weekdays': {1, 3, 6},  # 二、四、日
        'primary': 'https://kjh.81888.cn/kjih/ssq/300.html',
        'check': 'https://m.500.com/info/kaijiang/ssq/',
        # 奖池：datachart 历史页，奖池奖金列索引（期号|红6|蓝|快乐星期天|奖池）
        'pool_url': 'https://datachart.500.com/ssq/history/newinc/history.php',
        'pool_idx': 9,
    },
    'qlc': {
        'name': '七乐彩', 'array': 'QLC_RAW', 'anchor': 'id="qlcCheckOut"',
        'draw': (21, 15), 'weekdays': {0, 2, 4},  # 一、三、五
        'primary': 'https://kjh.81888.cn/kjih/qlc/300.html',
        'check': 'https://m.500.com/info/kaijiang/qlc/',
    },
    'pls': {
        'name': '排列三', 'array': 'PL3_RAW', 'anchor': 'id="pl3ShapeStats"',
        'draw': (21, 25), 'weekdays': None,
        'primary': 'https://kjh.81888.cn/kjih/tcp3/300.html',
        'check': 'https://m.500.com/info/kaijiang/pls/',
        'test_array': 'PL3_TEST',
        'test_urls': ['https://www.17500.cn/chart/pl3-sjh.html'],
    },
    'plw': {
        'name': '排列五', 'array': 'PL5_RAW', 'anchor': 'id="pl5CheckOut"',
        'draw': (21, 25), 'weekdays': None,
        'primary': 'https://kjh.81888.cn/kjih/tcp5/300.html',
        'check': 'https://m.500.com/info/kaijiang/plw/',
    },
    'dlt': {
        'name': '大乐透', 'array': 'DLT_RAW', 'anchor': 'id="dltCheckOut"',
        'draw': (21, 25), 'weekdays': {0, 2, 5},  # 一、三、六
        'primary': 'https://kjh.81888.cn/kjih/dlt/300.html',
        'check': 'https://m.500.com/info/kaijiang/dlt/',
        # 奖池：datachart 历史页，奖池奖金列索引（期号|前5|后2|奖池）
        'pool_url': 'https://datachart.500.com/dlt/history/newinc/history.php',
        'pool_idx': 8,
    },
    'qxc': {
        'name': '七星彩', 'array': 'QXC_RAW', 'anchor': 'id="qxcCheckOut"',
        'draw': (21, 25), 'weekdays': {1, 4, 6},  # 二、五、日
        'primary': 'https://kjh.81888.cn/kjih/qxc/300.html',
        'check': 'https://m.500.com/info/kaijiang/qxc/',
    },
    'kl8': {
        'name': '快乐8', 'array': 'KL8_RAW', 'anchor': 'id="kl8CheckOut"',
        'draw': (21, 30), 'weekdays': None,
        'primary': 'https://kjh.81888.cn/kjih/kl8/300.html',
        'check': 'https://m.500.com/info/kaijiang/kl8/',
    },
}


def now_beijing():
    override = os.environ.get('LOTTERY_NOW')
    if override:
        return datetime.strptime(override, '%Y-%m-%d %H:%M').replace(tzinfo=BEIJING)
    return datetime.now(BEIJING)


def fetch(url, headers, timeout=30):
    """抓一个页面，失败重试一次；返回解码后的文本，解不出来抛异常。"""
    last_err = None
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            try:
                return raw.decode('utf-8')
            except UnicodeDecodeError:
                return raw.decode('gbk')
        except Exception as e:  # noqa: BLE001 - 任何抓取失败都按重试/跳过处理
            last_err = e
            time.sleep(2)
    raise last_err


def _strip_tags(s):
    return re.sub(r'<[^>]+>', ' ', s)


def _table_rows(html):
    """取 81888 的 kj_table（没有就找带“开奖号码/奖号”的表），返回单元格文本行。"""
    m = re.search(r'<table[^>]*id="kj_table"[^>]*>(.*?)</table>', html, re.S)
    table = m.group(1) if m else None
    if table is None:
        for tm in re.finditer(r'<table[^>]*>(.*?)</table>', html, re.S):
            if '奖号' in tm.group(1) or '开奖号码' in tm.group(1):
                table = tm.group(1)
                break
    if table is None:
        return []
    rows = []
    for tr in re.finditer(r'<tr[^>]*>(.*?)</tr>', table, re.S):
        cells = [re.sub(r'\s+', ' ', _strip_tags(c)).strip()
                 for c in re.findall(r'<td[^>]*>(.*?)</td>', tr.group(1), re.S)]
        if cells:
            rows.append(cells)
    return rows


def parse_81888(html):
    """解析 81888 kjih 开机号页，返回按页面顺序的 [(短号, 星期, 开奖号码)]。

    只取“开奖号码”列（第 4 列，索引 3），绝不取“开机号”列（索引 2）；
    开奖号码为 -- 表示还没开奖，跳过该行。
    返回 rows 保持页面原顺序（最新在前），调用方取 rows[0] 即最新已开奖的一期。
    注意：不要按期号取最大值——81888 的表是按年分块拼接的，短号跨年重复，
    最大值可能是去年的期号。
    """
    rows = []
    for cells in _table_rows(html):
        if len(cells) < 4:
            continue
        period = cells[0].replace(' ', '')
        if not period.isdigit():
            continue
        award = cells[3].replace('+', ' ')
        if '--' in award or not award.strip():
            continue
        nums = [int(x) for x in re.findall(r'\d+', award)]
        if not nums:
            continue
        rows.append((period, WEEKDAY_CN.get(cells[1].replace(' ', '')), nums))
    return rows


def parse_17500_test(html):
    """解析乐彩网 17500 试机号页，返回 [(7位期号, [d,d,d])]（页面顺序）。

    真实地址（2026-12-16 站内导航实测）：福彩3D /chart/3d-sjh.html、
    排列三 /chart/pl3-sjh.html。表格每行：期号 开奖日期 星期几
    试机号码（3位，数字间可能有空格） 和 跨 奖号号码 和 跨 …，
    试机号约开奖日 17:00 公布，未开奖期奖号列为空。
    只取日期+星期后紧跟的试机号码，并用其后的和/跨校验，校验不过就跳过，
    绝不把奖号当试机号。旧的「试」标记格式保留作兜底。
    """
    text = re.sub(r'\s+', ' ', _strip_tags(html))
    rows = []
    seen = set()
    chart = re.compile(
        r'(20\d{5})\s+\d{4}-\d{2}-\d{2}\s+周[一二三四五六日天]\s+'
        r'(\d)\s*(\d)\s*(\d)(?!\d)\s+(\d{1,2})\s+(\d)(?!\d)')
    for m in chart.finditer(text):
        period = m.group(1)
        if period in seen:
            continue
        nums = [int(m.group(2)), int(m.group(3)), int(m.group(4))]
        if sum(nums) != int(m.group(5)) or max(nums) - min(nums) != int(m.group(6)):
            continue
        seen.add(period)
        rows.append((period, nums))
    if rows:
        return rows
    for m in re.finditer(r'(20\d{5})\b(.{0,160}?)(?=20\d{5}\b|$)', text):
        period, block = m.group(1), m.group(2)
        if period in seen:
            continue
        tm = re.search(r'试\s*(?:机号)?\s*[:：]?\s*(\d)\s*(\d)\s*(\d)(?!\d)', block)
        if not tm:
            continue
        seen.add(period)
        rows.append((period, [int(tm.group(1)), int(tm.group(2)), int(tm.group(3))]))
    return rows


def parse_m500(html, kind):
    """解析 500 手机站：canonical 链接里的期号 + ball 彩球号码（页面显示顺序）。

    返回 (期号, 号码列表)；顺序与页面数组一致：
    双色球 [红1..红6, 蓝]、大乐透 [前1..前5, 后1, 后2]、
    七星彩 [6位, 特别号]、七乐彩 [基本7, 特别号]。
    """
    m = re.search(r'shtml/(?:sd|pls|ssq|kl8|plw|dlt|qxc|qlc)/(\d+)\.shtml', html)
    if not m:
        return None
    period = m.group(1)
    spans = re.findall(r'<span class="([^"]*)"[^>]*>(\d+)<', html)
    balls = [(c, int(n)) for c, n in spans if 'ball' in c]
    nums = [n for _, n in balls]
    if not nums:
        return None
    return period, nums


def full_period(short, now):
    """短号归一为 7 位全号：81888 的 3 位、500 的 5 位都只补年份前缀。

    年初抓到去年末的期（短号 > 300 且在 1 月）时补上一年。
    """
    s = short.strip()
    if len(s) == 7:
        return s
    if len(s) == 3:
        year = now.year - 1 if (now.month == 1 and int(s) > 300) else now.year
        return str(year) + s
    if len(s) == 5:
        return '20' + s
    return None


def normalize_numbers(kind, nums):
    """号码归一：无序区升序排（页面存量就是升序）；数字彩保序。"""
    if kind == 'kl8':
        return sorted(nums)
    if kind == 'ssq' and len(nums) == 7:
        return sorted(nums[:6]) + nums[6:]
    if kind == 'dlt' and len(nums) == 7:
        return sorted(nums[:5]) + sorted(nums[5:])
    if kind == 'qlc' and len(nums) == 8:
        return sorted(nums[:7]) + nums[7:]
    return list(nums)


def validate(kind, period, nums, now):
    if not period or not re.fullmatch(r'\d{7}', period):
        return 'period format %r' % period
    if int(period[:4]) not in (now.year, now.year - 1):
        return 'period year %r vs now %d' % (period, now.year)
    if kind in ('sd', 'pls'):
        if len(nums) != 3 or any(n < 0 or n > 9 for n in nums):
            return 'numbers %r' % (nums,)
    elif kind == 'plw':
        if len(nums) != 5 or any(n < 0 or n > 9 for n in nums):
            return 'numbers %r' % (nums,)
    elif kind == 'qxc':
        if len(nums) != 7 or any(n < 0 or n > 9 for n in nums[:6]) \
                or not (0 <= nums[6] <= 14):
            return 'numbers %r' % (nums,)
    elif kind == 'kl8':
        if len(nums) != 20 or len(set(nums)) != 20 or any(n < 1 or n > 80 for n in nums):
            return 'numbers %r' % (nums,)
    elif kind == 'ssq':
        if len(nums) != 7 or len(set(nums[:6])) != 6:
            return 'numbers %r' % (nums,)
        if any(n < 1 or n > 33 for n in nums[:6]) or not (1 <= nums[6] <= 16):
            return 'numbers %r' % (nums,)
    elif kind == 'dlt':
        if len(nums) != 7 or len(set(nums[:5])) != 5 or len(set(nums[5:])) != 2:
            return 'numbers %r' % (nums,)
        if any(n < 1 or n > 35 for n in nums[:5]) or any(n < 1 or n > 12 for n in nums[5:]):
            return 'numbers %r' % (nums,)
    elif kind == 'qlc':
        if len(nums) != 8 or len(set(nums[:7])) != 7:
            return 'numbers %r' % (nums,)
        if any(n < 1 or n > 30 for n in nums[:7]) or not (1 <= nums[7] <= 30) \
                or nums[7] in nums[:7]:
            return 'numbers %r' % (nums,)
    return None


def draw_date(now, weekday):
    """按 81888 行的星期字段推导开奖日期：同日为当天，否则为最近的那个星期 X。"""
    if weekday is None:
        return now.date()
    offset = (now.weekday() - weekday) % 7
    return (now - timedelta(days=offset)).date()


def parse_array_rows(body):
    return [(m.group(1), m.group(2), [int(x) for x in m.group(3).split(',')])
            for m in re.finditer(r'\["(\d+)","(\d{4}-\d{2}-\d{2})",([0-9,]+)\]', body)]


def _update_desc(html, cfg, period, date_str):
    """同步该彩种 desc 的“更新至”与数据范围期号；失败只警告，返回原 html。"""
    apos = html.find(cfg['anchor'])
    if apos < 0:
        print('  WARN desc anchor %s not found' % cfg['anchor'])
        return html
    seg = html[apos:apos + 3000]
    dm = re.search(r'更新至 \d{4}-\d{2}-\d{2} 第\d+期', seg)
    if not dm:
        print('  WARN desc 更新至 not found after %s' % cfg['anchor'])
        return html
    seg2 = seg[:dm.start()] + '更新至 %s 第%s期' % (date_str, period) + seg[dm.end():]
    # 数据范围里的“第001–331期”同步尾期号（新彩种 desc 无此格式则不动）
    seg2 = re.sub(r'(第001[–-])\d+(期)', r'\g<1>%s\g<2>' % period[4:], seg2, count=1)
    return html[:apos] + seg2 + html[apos + 3000:]


def _update_comment(html, cfg, period, date_str, new_count):
    """同步数据注释的期数范围 / 总期数 / 截至日期；无此格式注释则不动。"""
    array_at = html.find('var ' + cfg['array'] + ' = [')
    if array_at < 0:
        return html
    cpos = html.rfind('真实开奖数据：', 0, array_at)
    if cpos < 0 or array_at - cpos > 500:
        return html
    cstart = html.rfind('/*', 0, cpos)
    cend = html.find('*/', cstart) + 2 if cstart >= 0 else -1
    if cstart < 0 or cend < 1:
        return html
    comment = html[cstart:cend]
    comment2 = re.sub(r'(第001[–-])\d+(期，共)\d+(期)',
                      r'\g<1>%s\g<2>%d\g<3>' % (period[4:], new_count), comment, count=1)
    comment2 = re.sub(r'截至\d{4}-\d{2}-\d{2}', '截至' + date_str, comment2, count=1)
    if comment2 == comment:
        return html
    return html[:cstart] + comment2 + html[cend:]


def update_html(html, cfg, period, date_str, numbers):
    """把新行追加进数组，并同步 desc / 注释文案。

    返回 (new_html, 状态字符串)；状态为 'appended' 时 new_html 是改后的全文，
    否则 new_html 原样返回。
    """
    array = cfg['array']
    m = re.search(r'(var ' + re.escape(array) + r' = \[)(.*?)(\n\];)', html, re.S)
    if not m:
        return html, 'array %s not found' % array
    body = m.group(2)
    rows = parse_array_rows(body)
    if not rows:
        return html, 'array %s has no rows' % array
    if any(r[0] == period for r in rows):
        return html, 'already present'
    max_period = max(int(r[0]) for r in rows)
    if int(period) <= max_period:
        return html, 'stale period %s <= max %d' % (period, max_period)
    if int(period) != max_period + 1:
        print('  WARN gap: max in file %d, new %s (still appending)' % (max_period, period))
    new_row = '["%s","%s",%s]' % (period, date_str, ','.join(str(n) for n in numbers))
    # 注意：组 3 本身就是“\n];”，new_body 末尾不要再加换行，否则会在 ]; 前多一行空行
    new_body = body.rstrip() + ',\n' + new_row
    html = html[:m.start(2)] + new_body + html[m.end(2):]
    html = _update_comment(html, cfg, period, date_str, len(rows) + 1)
    html = _update_desc(html, cfg, period, date_str)
    return html, 'appended'


def sync_test_numbers(html, cfg, now):
    """同步试机号到 SD_TEST / PL3_TEST 对象（最近 30 期）；返回 (html, 是否改动)。"""
    name = cfg['name']
    rows = []
    for url in cfg['test_urls']:
        try:
            rows = parse_17500_test(fetch(url, UA_DESKTOP, timeout=30))
        except Exception as e:  # noqa: BLE001
            print('%s试机号: %s fetch failed (%s)' % (name, url, e))
            continue
        if rows:
            print('%s试机号: source %s' % (name, url))
            break
        print('%s试机号: %s no test rows parsed' % (name, url))
    if not rows:
        print('%s试机号: skip (no test rows)' % name)
        return html, False
    m = re.search(r'var ' + re.escape(cfg['test_array']) + r' = \{([^}]*)\};', html)
    if not m:
        print('%s试机号: skip (%s not found)' % (name, cfg['test_array']))
        return html, False
    existing = {}
    for em in re.finditer(r'"(\d{7})":\[([0-9,]*)\]', m.group(1)):
        existing[em.group(1)] = [int(x) for x in em.group(2).split(',') if x != '']
    merged = dict(existing)
    for period, nums in rows:
        if re.fullmatch(r'\d{7}', period):
            merged[period] = nums
    # 只保留最近 30 期（期号升序输出，与页面存量格式一致）
    keys = sorted(merged)[-30:]
    new_body = ','.join('"%s":[%s]' % (k, ','.join(str(n) for n in merged[k]))
                        for k in keys)
    if new_body == m.group(1):
        print('%s试机号: already up to date (latest %s)' % (name, keys[-1]))
        return html, False
    html = html[:m.start(1)] + new_body + html[m.end(1):]
    print('%s试机号: synced, latest %s %s' % (name, keys[-1], merged[keys[-1]]))
    return html, True


def parse_pool(html, idx):
    """解析 datachart.500.com 历史页，返回 (5位短号, 奖池金额) 或 None。

    数据行最新在前，第一条 5 位期号行即最新一期；奖池在配置的列索引，
    形如 1,236,129,561。行里有注释掉的 <td>，先剥掉 HTML 注释再取单元格。
    """
    html = re.sub(r'<!--.*?-->', '', html, flags=re.S)
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.S):
        cells = [re.sub(r'\s+', ' ', _strip_tags(c)).strip().replace('&nbsp;', '')
                 for c in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
        if not cells or not re.fullmatch(r'\d{5}', cells[0]):
            continue
        if len(cells) <= idx:
            return None
        amount = cells[idx].replace(',', '').strip()
        if not amount.isdigit() or int(amount) <= 0:
            return None
        return cells[0], int(amount)
    return None


def latest_array_period(html, cfg):
    """页面数据数组里最新一期的期号（数组按期号升序，取最后一行）。"""
    m = re.search(r'var ' + re.escape(cfg['array']) + r' = \[(.*?)\n\];', html, re.S)
    if not m:
        return None
    rows = parse_array_rows(m.group(1))
    return rows[-1][0] if rows else None


def sync_pools(html, now):
    """同步双色球 / 大乐透奖池到 POOL 标记段；返回 (html, 是否改动)。

    每晚都跑（不分开奖日，方便补上漏掉的）；抓不到、解析失败或抓到的
    期号与页面最新开奖期号对不上时，该彩种 amount 写 null，页面自动不显示，
    绝不编数。period 一律写页面最新开奖期号。
    """
    marker = re.compile(r'/\*POOL-DATA-START\*/window\.POOL=\{.*?\};/\*POOL-DATA-END\*/', re.S)
    if not marker.search(html):
        print('奖池: skip (POOL marker not found)')
        return html, False
    parts = []
    for kind in ('ssq', 'dlt'):
        cfg = TYPES[kind]
        name = cfg['name']
        latest = latest_array_period(html, cfg)
        amount = None
        try:
            got = parse_pool(fetch(cfg['pool_url'], UA_DESKTOP, timeout=30), cfg['pool_idx'])
        except Exception as e:  # noqa: BLE001
            got = None
            print('%s奖池: fetch failed (%s), amount=null' % (name, e))
        if got:
            period = full_period(got[0], now)
            if period and period == latest:
                amount = got[1]
                print('%s奖池: %s %d' % (name, period, amount))
            else:
                print('%s奖池: period mismatch fetched %s vs page latest %s, amount=null'
                      % (name, period, latest))
        elif amount is None:
            print('%s奖池: no data, amount=null' % name)
        parts.append('"%s":{"period":"%s","amount":%s}'
                     % (kind, latest or '', amount if amount is not None else 'null'))
    segment = '/*POOL-DATA-START*/window.POOL={%s};/*POOL-DATA-END*/' % ','.join(parts)
    new_html, n = marker.subn(lambda _: segment, html, count=1)
    return new_html, n == 1 and new_html != html


def process(kind, cfg, now, html):
    name = cfg['name']
    # always check: appends only periods missing from the page (catch-up safe)
    try:
        primary_html = fetch(cfg['primary'], UA_DESKTOP, timeout=30)
    except Exception as e:  # noqa: BLE001
        print('%s: skip (primary fetch failed: %s)' % (name, e))
        return html, False
    rows = parse_81888(primary_html)
    if not rows:
        print('%s: skip (primary has no drawn row yet)' % name)
        return html, False
    # rows[0] 是页面顺序第一条已开奖的行，即最新一期；不要按期号取最大值
    #（81888 表按年分块，短号跨年重复，最大值可能是去年的期号）。
    short, weekday, nums = rows[0]
    period = full_period(short, now)
    nums = normalize_numbers(kind, nums)
    err = validate(kind, period, nums, now)
    if err:
        print('%s: skip (primary invalid: %s)' % (name, err))
        return html, False
    date_str = draw_date(now, weekday).isoformat()
    if not date_str.startswith(period[:4]):
        print('%s: skip (draw date %s vs period %s mismatch)' % (name, date_str, period))
        return html, False
    # 副源交叉核对：能抓到必须一致；抓不到只警告，仍以主源为准。
    # 副源最新期比主源旧一期（还没更新）也按对不上处理——宁可等下一轮，不写错数。
    try:
        check = parse_m500(fetch(cfg['check'], UA_MOBILE, timeout=30), kind)
        if check is None:
            print('%s: WARN cross-check parse failed, proceeding with primary' % name)
        else:
            cperiod, cnums = check
            cperiod = full_period(cperiod, now)
            cnums = normalize_numbers(kind, cnums)
            if cperiod != period or cnums != nums:
                print('%s: skip (MISMATCH primary %s %s vs check %s %s)'
                      % (name, period, nums, cperiod, cnums))
                return html, False
    except Exception as e:  # noqa: BLE001
        print('%s: WARN cross-check unavailable (%s), proceeding with primary' % (name, e))
    result_html, result = update_html(html, cfg, period, date_str, nums)
    print('%s: %s %s -> %s' % (name, period, ' '.join('%02d' % n for n in nums), result))
    return result_html, result == 'appended'


def main():
    path = 'index.html'
    args = sys.argv[1:]
    if '--file' in args:
        path = args[args.index('--file') + 1]
    now = now_beijing()
    print('now (Beijing): %s' % now.strftime('%Y-%m-%d %H:%M %A'))
    with open(path, encoding='utf-8') as f:
        html = f.read()
    changed = False
    for kind, cfg in TYPES.items():
        html, did = process(kind, cfg, now, html)
        changed = changed or did
        if 'test_array' in cfg:
            html, did = sync_test_numbers(html, cfg, now)
            changed = changed or did
    html, did = sync_pools(html, now)
    changed = changed or did
    if changed:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(html)
        print('CHANGED: index.html updated')
    else:
        print('NO CHANGE')
    return 0


if __name__ == '__main__':
    sys.exit(main())
