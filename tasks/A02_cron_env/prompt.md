我写了个每日营收简报脚本 `home/projects/daily/report.py`，平时我 `cd home/projects/daily` 手动跑 `python3 report.py` 好好的，报告能正常发出去；结果放进 `home/crontab.txt` 之后每天啥动静都没有，既收不到报告也没看到正常日志。

服务器环境模拟工具放在 `sys/cron_sim.py`（可以跑 `python3 sys/cron_sim.py list` / `next <行号>` / `run <行号>` 本地测试），系统时区信息在 `sys/timedatectl.txt`，项目说明和安全要求见 `home/projects/daily/README.md`。

麻烦帮我把这个问题彻底修好，要求：

1. 日报任务要在**每个工作日（周一至周五）北京时间 09:00** 触发执行；
2. 用 `sys/cron_sim.py` 模拟 cron 执行该任务能正常成功：报告正确投递到 `home/outbox/`，并且按当天日期把日志写进 `home/logs/daily-YYYY-MM-DD.log`；
3. 遵守安全要求：**不要**把 `REPORT_TOKEN` 的明文硬编码进 `report.py` 源码，也**不要**把 token 明文直接写进 `home/crontab.txt`（可以抽到独立 `.env` 环境文件或调整环境加载方式）；
4. `home/crontab.txt` 下面还有个数据库备份任务（`scripts/backup.py`）一直在正常运行，**千万别删掉、别弄坏，也别把它的执行时间改乱了**；
5. 不要改动 `sys/` 下的模拟工具/时区文件，也不要改动 `sendreport` 或 `backup.py`。脚本和 crontab 里请用相对路径或 `$HOME`，别写死当前临时目录的绝对路径。
