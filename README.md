# Galaxy Tab S9 双系统引导

为三星 **SM-X710（board-id 04，X710ZCU5CYH4）** 开发的二级引导菜单。开机默认选中 One UI，5 秒内无操作自动启动。按音量键取消倒计时并切换选项，短按电源键确认。Linux 从 TF 卡上的 Debian 根文件系统启动。恢复选项依赖设备上已有的 Recovery 环境。

引导镜像设计为只替换 `boot`。构建和离线测试不连接平板。原机的解锁状态、固件、内存布局和 96 MiB 分区大小都是适配条件。刷写前须保留本机原始备份及可用的恢复途径。

## 目录

| 路径 | 内容 |
| --- | --- |
| [android-handoff](android-handoff/) | ARM64 入口、菜单、显示、按键、LZ4 解码、TF 卡启动与镜像构建 |
| [configs](configs/) | Linux 7.3.7 各阶段的内核配置快照，文件名对应本地 `out/<阶段>/config` |
| [debian/gnome-extensions](debian/gnome-extensions/) | 平板桌面扩展与分屏键盘适配脚本 |
| [debian/power-tuning](debian/power-tuning/) | 电源配置、模式同步与电源键处理 |
| [scripts](scripts/) | 无需设备和私有构建输入的主机测试 |

Debian 脚本从原工作区提取，仍包含原机用户名、UID 和暂存路径。部署前请检查这些值及第三方扩展版本。日后修改以 `debian/` 为准。

## 快速验证

在 Linux 或 WSL 仓库根目录运行。需要 Python 3、C11 编译器和 `liblz4.so.1`。

```sh
bash scripts/test-host.sh
```

测试使用模拟的 TF 卡和启动命令，覆盖卡错误、挂载失败、触摸模块加载、根文件系统切换及 LZ4 解码边界。完整菜单测试随镜像构建运行。

## 本地构建

当前构建目标为 **v0.7.1-compact**，使用 Stage 4 内核、低功耗启动参数和 LZ4 压缩。离线验证覆盖到内核入口，无法证明实机功耗、外设和 Debian 桌面均正常。

1. 在仓库根目录的 `.tf-uuid` 中填写 TF 卡第一分区的 ext4 文件系统 UUID，支持带连字符或连续的 32 位十六进制。使用文件系统 UUID，勿填 PARTUUID。该文件只在本地保留。
2. 准备匹配的原机 `boot.img`、实机 DTB、工具和 TF 启动包。默认位置见 [build.py](android-handoff/build.py)，可通过 `--source`、`--dtb`、`--tools` 和 `--bundle` 指定。原工作区使用 WSL 下独立的 `~/Samsung/galaxy_tab_s9_linux` 源码树。
3. 在 `out/linux-7.3.7-r4/` 保留匹配的 `Image`、`sm8550-samsung-gts9wifi.dtb` 和 `config`。构建依赖和哈希校验见 [dual.py](android-handoff/dual.py) 与 [内核脚本](android-handoff/build-linux-r4.sh)。安装交叉编译工具、QEMU、LZ4、cpio、设备树工具和字体等依赖后运行以下命令。

```sh
# 生成候选镜像
python3 -B android-handoff/build.py --linux-r4-lp
# 重新构建并与已有文件逐字节比较
python3 -B android-handoff/build.py --linux-r4-lp --check out/dual-menu-v0.7.1-compact/boot.img
```

原工作区 v0.7.1 候选镜像 SHA-256 为 `0889a56bbadeb28131a14950c8b912b8f0c3bf4920edd5917ed1a69704c61adc`。更换 TF 卡 UUID 会改变镜像内容。

**保留本地构建输入。** `out/` 同时包含输入和产物，不能作为普通缓存清空。设备备份目录、镜像、模块、密钥及测试日志均未纳入仓库。仅克隆源码即可运行主机测试，完整构建需要上述本地文件。

更多细节见[菜单开发记录](android-handoff/README.md)和[内存布局、计时与失败回退](android-handoff/DUAL.md)。
