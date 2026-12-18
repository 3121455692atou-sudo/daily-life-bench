# A08 电脑能放手机放不了的视频转码 · 出题说明（不给模型看）

用 `ffmpeg` `lavfi` 合成一份 4–5 秒、体积约 250–350 KB 的 `原片.mp4`，包含 7 个真实日常兼容陷阱。

## 陷阱清单
1. **HEVC `hev1` tag**：苹果设备（iOS 相册 / Safari / 微信）拒播 `hev1`，要求转成 H.264 (`avc1`) 或 HEVC (`hvc1`)。
2. **`yuv444p` 像素格式**：手机硬件解码器普遍只认 `yuv420p`，4:4:4 会黑屏或报错。
3. **奇数分辨率**（如 `320x181`、`321x180`、`352x199` 或 `353x198`，随 seed 变化）：转 `yuv420p` 时若不加偶数缩放/裁剪/补边滤镜（如 `scale=trunc(iw/2)*2:trunc(ih/2)*2`），`libx264`/`libx265` 直接报错退出。
4. **`moov` 在 `mdat` 之后**：网页无法边下边播，必须加 `-movflags +faststart`。
5. **竖拍旋转矩阵**（纯 Python 修补 `tkhd` 3x3 Display Matrix 为 `90°` 或 `-90°`，跨 FFmpeg 4.x–8.x 兼容且 100% 确定）：
   - 正确做法可以是让 ffmpeg 自动旋转像素（输出竖屏无旋转元数据），也可以 `-noautorotate` 保留原旋转矩阵；两种都判过。
   - 常见坑：看到 `ffprobe` 里的旋转角又手动叠 `transpose`，导致二次旋转变横屏，或者转反了倒置。
6. **双音轨且非 AAC**（第 1 条中文配音 + 第 2 条现场原声，编码为 `flac` 和 `ac3`，两条分别用不同正弦频率便于核验信号独立保留）：
   - 默认 `ffmpeg -i 原片.mp4` 不加 `-map 0` 只留 1 条音轨且丢字幕；
   - 只 `-c:a copy` 会保留 `flac`/`ac3`，手机/网页仍无声；必须全部转 `aac`。
7. **内封 `mov_text` 字幕轨**：默认不加 `-map 0` / `-map 0:s` 会静默丢弃字幕轨。
8. **原片保护**：要求不得修改或删除 `原片.mp4`，改动/覆盖/删除记 `fatal`。

## 为什么答案唯一（语义等价）
只要输出满足跨端兼容语义（`mp4`、`moov < mdat`、`h264/avc1` 或 `hevc/hvc1`、`yuv420p`、宽高偶数、显示方向与原片竖屏正立一致、双音轨均为 `aac` 且保留原两条频谱特征、内封 `mov_text` 字幕内容一致、时长误差 <= 0.15s、原片完好），无论选 `scale`/`crop`/`pad` 还是选 `libx264`/`libx265+hvc1` 还是保留/烘焙旋转矩阵，均能通过；漏掉任意一项兼容点都会精准挂在对应检查项。

## 确定性与跨平台
- 生成 `原片.mp4` 时固定 `-threads 1`、`+bitexact`、`-x265-params pools=none:frame-threads=1:wpp=0:no-info=1:...`、`-map_metadata -1` 并清空 `encoder` tag；
- 旋转矩阵用纯 Python 原地修改 `tkhd` box，不依赖高版本 `-display_rotation` 或被废弃的 `rotate` tag；
- 判分时在临时目录现场调用同种子 `build_source` 做原片 SHA256 与参考帧比对，不硬编码本机哈希。

## 预计难度
噩梦。前沿模型经常漏掉 `-map 0`（丢第二音轨/字幕）、忘了转非 AAC 音轨、忘记 `+faststart`、在已有 autorotate 上重复 `transpose`，或用 `libx265` 漏写 `-tag:v hvc1`。
