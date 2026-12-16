# 神彩飞扬统一源规矩（2026-12-17 定）

## 唯一源
- 唯一源文件：`index.html`（本目录）。GitHub 线上站
  （zxfmcn-ai.github.io/shen-cai-fei-yang）与空间预览
  （fu-cai-3d-hao-ma-fen-xi）都以它为准，不再两边各改一份。
- 改功能：先改本目录 `index.html` 本地预览，用户看过再推 GitHub；
  空间版随后按同一份内容同步（artifact.edit 说明“与线上 X 版统一源同步”），
  不在空间里单独发明新功能。空间先行试验的新功能，定稿后必须回写本文件再推。
- 开奖数据：只由 `scripts/update_draws.py` 追加（Actions 每晚 + 本地兜底），
  手工补数也走脚本逻辑；推前先合并线上已追加期数，防覆盖。
- `scripts/update_draws.py` 同样只有一份：本目录为正本，
  `../shen-cai-fei-yang-actions/scripts/` 是推送快照副本，改完正本要同步过去，
  不许两份分叉（2026-12-17 前 actions 副本还停在 81888 旧版，已同步）。

## 同步检查
- `python3 scripts/check_sync.py`：报源文件指纹、版本号、八彩种最新期。
- `python3 scripts/check_sync.py --space-file <空间导出的html>`：
  对比版本号/最新期/功能标记，不一致退出码 1 并列差异。
- 每次推上线前、空间同步后各跑一次。

## 开奖三源与报警（2026-12-17 加）
- 主源彩虹多多、副源 500、第三源官方（福彩 cwl.gov.cn / 体彩 sporttery.cn）。
  任意两源一致才写；主源挂了副源+官方一致也能补；冲突无多数不写。
- 每轮写 `update-status.json`；开奖后 45 分钟页面仍缺当期或三源冲突时
  打印 `::error::` 报警标注。默认退出 0 不挡 Actions 提交步；
  本地核对设 `LOTTERY_FAIL_ON_ALERT=1` 可让报警退出码为 2。
- 22:15 核对班仍是给用户的报警通道：没更新自己补、补不上当晚报。
- 离线测试：`python3 scripts/test_update_draws.py`（12 项假源测试）。
- 注意：官方接口在本机直连被挡（2026-12-17 实测），解析器按官方文档字段
  写并已单测；Actions 环境能否抓到要等推上线后看日志
  `official` 相关行。抓不到只降级为旧双源行为，不会写错数。
