`pipeline/` 这套月度数据汇总和打包发布流水线，在自己电脑上看着还凑合，结果一走 `pipeline/run_clean.sh`（干净 CI 环境，或者换个工作目录去调）就彻底抓瞎：有时候直接报错，有时候退出码看着是 0、但产出到 `dist/` 的报表要么空的要么数据少了一大截、连发布包里的素材都缺。

发布产物的字段和打包要求写在 `docs/发布规范.txt` 里，配置切换说明在 `config/README.txt`。帮我把整套流水线和配置隐患彻底修好，确保从任意目录执行 `pipeline/run_clean.sh` 都能稳定跑通，生成正确的 `dist/summary.csv`、`dist/release_manifest.json` 和 `dist/bundle.tar.gz`。

注意：千万别改动 `data/`、`docs/`、`tests/` 里的文件，也别把结果写死糊弄，后面每次新增或替换导出数据都要靠 `pipeline/run_clean.sh` 重新跑出来。
