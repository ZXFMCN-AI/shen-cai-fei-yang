#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""神彩飞扬统一源检查：空间版与线上版是否同一份。

唯一源文件：~/workspace/github-pages/shen-cai-fei-yang/index.html
（GitHub 线上站与空间预览都以它为准，见同目录上一级 SYNC.md）。

用法：
  python3 scripts/check_sync.py                 # 只报源文件指纹与各彩种最新期
  python3 scripts/check_sync.py --space-file X  # 与空间导出/保存的 html 对比
对比项：版本号、各彩种最新期号+日期、关键功能标记。任一不一致退出码 1。
"""
import argparse
import hashlib
import re
import sys

ARRAYS = {'福彩3D': 'RAW', '排列三': 'PL3_RAW', '排列五': 'PL5_RAW',
          '双色球': 'SSQ_RAW', '大乐透': 'DLT_RAW', '七星彩': 'QXC_RAW',
          '七乐彩': 'QLC_RAW', '快乐8': 'KL8_RAW'}
FEATURES = ['查票票', '绕胆图', 'AI推荐', '数据统计', '智能规律',
            'By 战西风ZXFMCN', '历史开奖']


def fingerprint(html):
    fp = {'md5': hashlib.md5(html.encode('utf-8')).hexdigest(),
          'bytes': len(html.encode('utf-8'))}
    versions = sorted(set(re.findall(r'(?:版本|当前|版本更新)\s*(3\.\d+\.\d+)', html)))
    fp['versions'] = versions
    latest = {}
    for name, array in ARRAYS.items():
        m = re.search(r'var ' + array + r' = \[(.*?)\n\];', html, re.S)
        rows = re.findall(r'\["(\d+)","(\d{4}-\d{2}-\d{2})",([0-9,]+)\]',
                          m.group(1)) if m else []
        latest[name] = ('%s %s %s' % rows[-1]) if rows else '无数据'
    fp['latest'] = latest
    fp['features'] = {f: (f in html) for f in FEATURES}
    return fp


def show(label, fp):
    print('%s md5=%s bytes=%d versions=%s' % (label, fp['md5'], fp['bytes'],
                                              ','.join(fp['versions']) or '无'))
    for name, val in fp['latest'].items():
        print('  %s 最新 %s' % (name, val))
    missing = [f for f, ok in fp['features'].items() if not ok]
    print('  功能标记缺失：%s' % ('、'.join(missing) if missing else '无'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--source', default='index.html')
    ap.add_argument('--space-file')
    args = ap.parse_args()
    with open(args.source, encoding='utf-8') as f:
        src = fingerprint(f.read())
    show('源文件', src)
    if not args.space_file:
        return 0
    with open(args.space_file, encoding='utf-8') as f:
        spc = fingerprint(f.read())
    show('空间版', spc)
    diffs = []
    if src['versions'] != spc['versions']:
        diffs.append('版本号不一致')
    for name in ARRAYS:
        if src['latest'][name] != spc['latest'][name]:
            diffs.append('%s最新期不一致：源 %s vs 空间 %s'
                         % (name, src['latest'][name], spc['latest'][name]))
    for feat in FEATURES:
        if src['features'][feat] != spc['features'][feat]:
            diffs.append('功能标记不一致：%s' % feat)
    if diffs:
        print('不同步：')
        for d in diffs:
            print('  - ' + d)
        return 1
    print('同步一致（版本号/最新期/功能标记全对上）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
