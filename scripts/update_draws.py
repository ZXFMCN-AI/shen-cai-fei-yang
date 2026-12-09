#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""神彩飞扬开奖自动同步（GitHub Actions 用）

每晚 21:20-22:00（北京时间）由 GitHub Actions 定时运行：
- 判断哪些彩种已到开奖时间；
- 从开奖助手 81888（主源，静态表格）抓当期期号 + 号码；
- 用 500 彩票网手机站 m.500.com（副源）交叉核对，期号和号码都对上才写；
  副源抓不到就只记一条警告、仍以主源为准；两处对不上就跳过该彩种，绝不写错数；
- 把新行追加进 index.html 里对应的 JS 数据数组，并同步更新
  “更新至”文案、数据注释里的期数范围 / 总期数、历史开奖标题里的期数；
- 统计全部由页面自己的 JS 根据数组现算，不用改别处；
- 该期已在库里就跳过（幂等）；没公布或抓不到就跳过该彩种，不报错退出。

期号绝不按日期推算：期号一律从源站页面里解析（81888 表格里的 3 位短号、
500 手机站 canonical 链接里的 5 位 / 7 位号），只做“补年份前缀”的格式归一；
开奖日期用 81888 表格里的星期字段相对今天推导（同日为当天，跨日为最近的那个星期 X）。

只用标准库。测试可用环境变量 LOTTERY_NOW="YYYY-MM-DD HH:MM"（北京时间）
覆盖当前时间；用 --file 指定要改的 index.html（默认 ./index.html）。
"""

import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8))
WEEKDAY_CN = {'一': 0, '二': 1, '三': 2, '四': 3, '五': 4, '六': 5, '日': 6, '天': 6}

UA_DESKTOP = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
              'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'}
UA_MOBILE = {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
             'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1'}

# draw: (hour, minute) 北京时间；weekdays: Python weekday，Mon=0；None 表示每天
TYPES = {
    'sd': {
        'name': '福彩3D', 'array': 'RAW', 'desc_marker': '新浪彩票福彩3D走势图',
        'draw': (21, 15), 'weekdays': None,
        'primary': 'https://kjh.81888.cn/kjih/fcsd/300.html',
        'check': 'https://m.500.com/info/kaijiang/sd/',
    },
    'pls': {
        'name': '排列三', 'array': 'PL3_RAW', 'desc_marker': '500彩票网与开奖助手排列三开奖记录',
        'draw': (21, 25), 'weekdays': None,
        'primary': 'https://kjh.81888.cn/kjih/tcp3/300.html',
        'check': 'https://m.500.com/info/kaijiang/pls/',
    },
    'kl8': {
        'name': '快乐8', 'array': 'KL8_RAW', 'desc_marker': '铭煌网快乐8开奖列表',
        'draw': (21, 30), 'weekdays': None,
        'primary': 'https://kjh.81888.cn/kjih/kl8/300.html',
        'check': 'https://m.500.com/info/kaijiang/kl8/',
    },
    'ssq': {
        'name': '双色球', 'array': 'SSQ_RAW', 'desc_marker': '东方财富彩票双色球开奖历史',
        'draw': (21, 15), 'weekdays': {1, 3, 6},  # 二、四、日
        'primary': 'https://kjh.81888.cn/kjih/ssq/300.html',
        'check': 'https://m.500.com/info/kaijiang/ssq/',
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


def parse_81888(html):
    """解析 81888 开机号页的 kj_table，返回按期号倒序的 [(短号, 星期, 号码)]。

    只取“奖号/开奖号码”列（第 4 列），绝不取“开机号”列；
    奖号为 -- 表示还没开奖，跳过该行。
    返回的 rows 保持页面原顺序（最新在前），调用方取 rows[0] 即最新已开奖的一期。
    注意：不要按期号取最大值——81888 的表是按年分块拼接的（当年 142→001、
    去年 151→001、再往前 151→…），短号会在不同年份重复出现，最大值可能是去年的期号。
    """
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
        cells = re.findall(r'<td[^>]*>(.*?)</td>', tr.group(1), re.S)
        if len(cells) < 4:
            continue
        period = re.sub(r'\s+', '', _strip_tags(cells[0]))
        if not period.isdigit():
            continue
        weekday_ch = re.sub(r'\s+', '', _strip_tags(cells[1]))
        award = _strip_tags(cells[3]).replace('+', ' ')
        if '--' in award or not award.strip():
            continue
        nums = [int(x) for x in re.findall(r'\d+', award)]
        if not nums:
            continue
        rows.append((period, WEEKDAY_CN.get(weekday_ch), nums))
    return rows


def parse_m500(html, kind):
    """解析 500 手机站：canonical 链接里的期号 + ball 彩球号码。

    返回 (期号, 号码列表)；双色球号码按 [红1..红6, 蓝] 排。
    """
    m = re.search(r'shtml/(?:sd|pls|ssq|kl8)/(\d+)\.shtml', html)
    if not m:
        return None
    period = m.group(1)
    spans = re.findall(r'<span class="([^"]*)"[^>]*>(\d+)<', html)
    balls = [(c, int(n)) for c, n in spans if 'ball' in c]
    if kind == 'ssq':
        reds = sorted(n for c, n in balls if 'red-ball' in c)
        blues = [n for c, n in balls if 'blue-ball' in c]
        if len(reds) != 6 or len(blues) != 1:
            return None
        return period, reds + blues
    nums = [n for _, n in balls]
    return period, nums


def full_period(short, year):
    """短号归一为 7 位全号：81888 的 3 位、500 的 5 位都只补年份前缀。"""
    s = short.strip()
    if len(s) == 7:
        return s
    if len(s) == 3:
        return str(year) + s
    if len(s) == 5:
        return '20' + s
    return None


def normalize_numbers(kind, nums):
    """号码归一：快乐8 与双色球红球按升序排（页面存量就是升序）；3D/排列三保序。"""
    if kind == 'kl8':
        return sorted(nums)
    if kind == 'ssq':
        return sorted(nums[:6]) + nums[6:]
    return list(nums)


def validate(kind, period, nums, year):
    if not period or not re.fullmatch(r'\d{7}', period):
        return 'period format %r' % period
    if not period.startswith(str(year)):
        return 'period year %r != %d' % (period, year)
    if kind in ('sd', 'pls'):
        if len(nums) != 3 or any(n < 0 or n > 9 for n in nums):
            return 'numbers %r' % (nums,)
    elif kind == 'kl8':
        if len(nums) != 20 or len(set(nums)) != 20 or any(n < 1 or n > 80 for n in nums):
            return 'numbers %r' % (nums,)
    elif kind == 'ssq':
        if len(nums) != 7 or len(set(nums[:6])) != 6:
            return 'numbers %r' % (nums,)
        if any(n < 1 or n > 33 for n in nums[:6]) or not (1 <= nums[6] <= 16):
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


def update_html(html, cfg, period, date_str, numbers):
    """把新行追加进数组，并同步改注释、更新至文案、历史标题。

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
    new_count = len(rows) + 1
    first_period = rows[0][0]
    html = html[:m.start(2)] + new_body + html[m.end(2):]

    # 注释：真实开奖数据：起–止，共N期（…，截至DATE）
    # 注意：只有福彩3D那条注释带“===== ”前缀，其余三条是“/* 真实开奖数据：”，
    # 所以先定位“真实开奖数据：”再往回找“/*”，不能按“/* ===== ”搜。
    array_at = html.find('var ' + array + ' = [')
    cpos = html.rfind('真实开奖数据：', 0, array_at)
    cstart = html.rfind('/*', 0, cpos) if cpos >= 0 else -1
    cend = html.find('*/', cstart) + 2 if cstart >= 0 else -1
    if cstart < 0 or cend < 1:
        return html, 'comment not found'
    comment = html[cstart:cend]
    comment2 = re.sub(r'真实开奖数据：(\d+)[–-](\d+)，共(\d+)期',
                      '真实开奖数据：%s–%s，共%d期' % (first_period, period, new_count),
                      comment, count=1)
    comment2 = re.sub(r'截至\d{4}-\d{2}-\d{2}', '截至' + date_str, comment2, count=1)
    if comment2 == comment:
        return html, 'comment update failed'
    html = html[:cstart] + comment2 + html[cend:]

    # “更新至”文案：按本彩种独有的数据来源短语定位
    dpos = html.find(cfg['desc_marker'])
    if dpos < 0:
        return html, 'desc marker not found'
    dm = re.search(r'更新至 \d{4}-\d{2}-\d{2} 第\d+期', html[dpos:dpos + 800])
    if not dm:
        return html, 'desc update failed'
    new_desc = '更新至 %s 第%s期' % (date_str, period)
    html = html[:dpos + dm.start()] + new_desc + html[dpos + dm.end():]
    desc_pos = dpos + dm.start()

    # 历史开奖标题：取文案之前最近的一个“历史开奖（近N期）”
    headers = list(re.finditer(r'历史开奖（近\d+期）', html[:desc_pos]))
    if not headers:
        return html, 'history header not found'
    h = headers[-1]
    html = html[:h.start()] + '历史开奖（近%d期）' % new_count + html[h.end():]
    return html, 'appended'


def process(kind, cfg, now, html):
    name = cfg['name']
    if cfg['weekdays'] is not None and now.weekday() not in cfg['weekdays']:
        print('%s: skip (not a draw day)' % name)
        return html, False
    if (now.hour, now.minute) < cfg['draw']:
        print('%s: skip (before draw time %02d:%02d)' % (name, cfg['draw'][0], cfg['draw'][1]))
        return html, False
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
    period = full_period(short, now.year)
    nums = normalize_numbers(kind, nums)
    err = validate(kind, period, nums, now.year)
    if err:
        print('%s: skip (primary invalid: %s)' % (name, err))
        return html, False
    date_str = draw_date(now, weekday).isoformat()
    if not date_str.startswith(period[:4]):
        print('%s: skip (draw date %s vs period %s mismatch)' % (name, date_str, period))
        return html, False
    # 副源交叉核对：能抓到必须一致；抓不到只警告，仍以主源为准
    try:
        check = parse_m500(fetch(cfg['check'], UA_MOBILE, timeout=30), kind)
        if check is None:
            print('%s: WARN cross-check parse failed, proceeding with primary' % name)
        else:
            cperiod, cnums = check
            cperiod = full_period(cperiod, now.year)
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
    if changed:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(html)
        print('CHANGED: index.html updated')
    else:
        print('NO CHANGE')
    return 0


if __name__ == '__main__':
    sys.exit(main())
