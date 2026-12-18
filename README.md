# 日常生活 benchmark · 题库

112 道中文日常任务，用来比较大模型干日常杂活靠不靠谱、划不划算。比如出国旅行 AA 算账、信用卡利息、团购接龙、从聊天记录里找电话、抢救误删的照片、清 C 盘、看超市结账录像。

[**题本（先看这个）**](QUESTIONS.md) · [评分表](docs/scoring.md) · [榜单：每道题、每一档丢分的原因](https://www.bilibili.com/toy/daily-life-bench/index.html)

这里放了 97 道，含题面、现场文件的生成程序、判分程序、参考解和典型错解。另外 15 道之前已经在 [pi-bench-15](https://github.com/3121455692atou-sudo/pi-bench-15) 开源，[编号对照在题本末尾](QUESTIONS.md#p-组--已在-pi-bench-15-开源)。

![照片和录像题](docs/visual-overview.jpg)

## 有哪些题

按类别：修电脑 26 道、看图看视频 24 道、办公 23 道、编程 20 道、生活 9 道、信息 5 道、数学 5 道。

按素材：纯文字 80 道、图片 17 道、音视频 15 道。

题目整体不难，榜单上 15 个档位在 52 道题上全部满分。它适合看谁少犯低级错误、做完要花多少钱，不适合判断能力上限。

## 怎么用

需要 Python 3.11 以上。判分时会运行交上来的代码，所以放在隔离环境里跑：macOS 用系统自带的 sandbox-exec，Linux 要装 bubblewrap。没有在 Windows 上测过。部分题还要用到 git、ssh、make、sqlite3、unzip、ffmpeg 和 ffprobe。Linux 还要装中文字体，比如 `fonts-noto-cjk`，不然要画图的题生成不了。

```sh
pip install -r requirements.txt

python3 bench.py list                                  # 看全部题目
python3 bench.py prompt C04                            # 打印题面
python3 bench.py build C04 ../c04 --seed 101           # 生成现场
# 把题面和 ../c04 交给模型，让它直接在文件夹里干活
python3 bench.py check C04 ../c04 --seed 101           # 判分，满分 10
```

只把生成出来的现场和题面交给模型，别让它看到这个仓库，里面有答案。榜单用的种子是 101，每题限时 30 分钟，超时记 0 分。换一个种子，多数题的数据和答案会跟着变；V 组是固定的照片和录像，不会变。

想确认判分程序在你的电脑上正常，可以跑自测。它会检查三件事：原样不动得 0 分，参考解得满分，典型错解拿不到满分。

```sh
python3 bench.py selftest C04 S01 --seeds 101
```

## 图片和录像题

V 组 12 道题的照片和录像共 233 MB，放在 [Releases](https://github.com/3121455692atou-sudo/daily-life-bench/releases) 里。下载 `visual-media.zip` 后运行：

```sh
python3 attach.py visual-media.zip
```

程序会逐个核对校验值，再放进对应的题目。只想看素材的话，解压后双击里面的网页就行。

照片是 AI 生成的，录像用 Blender 制作，都不是真实场景。

## 文件说明

```
QUESTIONS.md          全部题面
tasks/题号_名字/
  prompt.md           题面
  build.py            生成现场文件
  check.py            判分
  solve.py            参考解
  wrong/              典型错解，用来检验判分程序
  NOTES.md            出题思路、陷阱和答案
rubrics.json          每个得分点的分值
questions.sha256      题目文件校验值
```

## 说明

- 题里的人名、公司、电话、邮箱、单据和密钥都是编的，由程序随机生成。如果和真实信息重合，纯属巧合。
- 题目公开以后，可能会进入新模型的训练数据。拿它测以后发布的模型，分数可能偏高。
- 发现题目或判分有错，欢迎提 issue，最好附上题号、种子和交卷文件。

代码用 [MIT](LICENSE) 许可，题面和素材用 [CC BY 4.0](DATA_LICENSE.md) 许可，可以转载和改编，注明出处就行。
