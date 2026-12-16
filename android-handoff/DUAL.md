# SM-X710 双系统引导

> 本文是分版本的开发记录。最新构建入口见[项目首页](../README.md)。文中 `out/` 下的镜像、日志和预览仅在原工作区可用。

## v0.6.3 压缩启动优化

继续使用 v0.6.2 压缩对照版的布局。两个成品从 Android Image 起到载荷结束的 82,733,568 字节完全相同，包含 Android、签名触摸启动包及 LZ4 压缩的主线内核。AVB 预算余量仍为 15,757,296 字节。已刷入并回读校验，以下耗时来自模拟器。

- SM-X710 的八个核心均报告 CRC32 支持。构建时由 liblz4 验证压缩块可正确还原，记录压缩块及其页填充的 CRC32。确认 Linux 后用 ARM64 CRC32 指令校验，失败显示 E4，可手动确认 Android。CRC 只用于检测偶发损坏，不提供签名认证，也不覆盖未压缩尾段。
- 旧版在覆盖 Android 内存副本前逐项预解析压缩流。新版在解码时进行长度、距离和边界检查，使用对齐的 64 位读写和寄存器暂存。启动包与内核尾段每轮搬移 64 字节。若校验通过后出现异常，且已开始覆盖 Android 内存副本，则停止交接，需要重新启动。
- [QEMU 结果](../out/dual-menu-v0.6.3-compact/validation.txt)包含五个加载地址及单比特损坏后手动返回 Android 的测试。五组交接耗时中位数从旧版 4,719.8 ms 降到 3,597.5 ms。数值受模拟器指令跟踪影响，不可据此推算平板等待时间。

在 WSL 项目根目录运行以下命令。

```sh
python3 -B android-handoff/build.py --word-lz4
python3 -B android-handoff/build.py --word-lz4 --check out/dual-menu-v0.6.3-compact/boot.img
```

进入 Debian 后在电脑执行 `python -B android-handoff/timing.py --adb`。属性扩展为八个大端 64 位数。旧版 prepare_image 对应新版 copy_initrd、decode_lz4、copy_tail 三项之和，包含少量计时、地址修补及寄存器恢复开销。用 total 对比旧版实机 23,553.039 ms，另记 systemd-analyze 结果，区分引导耗时和桌面加载耗时。

## v0.6.2 启动计时

两版都使用 v0.6.1 的 Android 和 Linux 内核、TF 根分区、签名触摸模块和 USER_NS 配置。只增加 Linux 专用设备树中的计时属性，不改 Android 设备树。压缩版已完成 Linux 实机计时，并从 Debian 正常重启回到 One UI。解锁后复核六个分区哈希均与刷写后相符。免解压版仅有离线结果。

| 候选版 | AVB 计算的有效占用 | 剩余字节 | Linux 交接 |
| --- | ---: | ---: | --- |
| [fast](../out/dual-menu-v0.6.2-fast/validation.txt) | 99,729,424 | 864,240 | 内核原样存放。入口已对齐则直接跳转，否则按 64 字节一组向低地址搬移 |
| [compact](../out/dual-menu-v0.6.2-compact/validation.txt) | 84,836,368 | 15,757,296 | 与 v0.6.1 相同的 LZ4 校验、解压和尾段复制 |

2026-12-14 [压缩对照版实测](../out/dual-menu-v0.6.2-compact/device-test-20261214.txt)使用 19.2 MHz 计数器。一次启动中，确认按键后校验 4,501.954 ms，画面提交 40.329 ms，镜像准备 18,970.003 ms，缓存维护 40.752 ms，合计 23,553.039 ms。校验与镜像准备合占 99.66%。本次没有对 LZ4 解码和数据搬移分别计时。进入内核后约 10.237 秒到达 graphical.target。触摸与设置正常。可在项目根目录执行下列命令复核本次数据。

    python -B android-handoff/timing.py out/dual-menu-v0.6.2-compact/boot-timing-20261214.bin

两者仍是完整的 96 MiB 分区镜像。免解压版取消了逐字节解码，但引导程序需要装载更多数据。模拟器测试不能预测实际速度。

```sh
python3 -B android-handoff/build.py --fast
python3 -B android-handoff/build.py --timed-compact
```

在 Debian 启动后、下一次重启之前，可在有 ADB 的电脑运行 `python -B android-handoff/timing.py --adb`。直接在 Debian 中运行该脚本时省略 --adb。只读属性 /proc/device-tree/chosen/gts9,boot-timing 保存六个大端 64 位数，依次为计数频率、确认事件、载荷检查结束、画面提交完成、镜像准备完成、缓存维护结束。免解压版无需解码检查，已对齐时还可跳过搬移。

输出单位为毫秒。validate 为确认后的载荷检查，display 为提交最后一帧，prepare_image 包括地址修补和必要的搬移或解压，cache 为缓存维护。total 从消抖确认开始到跳转前为止，不包括此前三星加载、菜单等待或此后 Linux 接管屏幕。应结合完整开机观察和 systemd-analyze 分析。每次执行只保留当次数据。

本版针对平板现有固件 X710ZCU5CYH4、board-id 04 和已核对的 Debian TF 卡。**历史实测 [v0.6.1](../out/dual-menu-v0.6.1/device-test-20261214.txt)。** 此前已测试 v0.5.1。 默认启动 One UI 和手动启动 TF 卡 Debian 均通过。[实机记录](../out/dual-menu-v0.5.1/device-test-20261214.txt)。 2026-12-14 只刷写了 boot 分区。v0.5 无操作进入 One UI，第二轮选择 Linux 时被菜单拦截，随后可启动 Android。[两轮实机记录](../out/dual-menu-v0.5/device-test-20261214.txt)和[对应源码](../out/dual-menu-v0.5/source-v0.5.zip)已保留。

实机 Android 设备树与内置主线设备树的 144 字节内存表一致。v0.5 要求整个菜单镜像按 2 MiB 对齐。用同一设备树在一段 2 MiB 内逐页改变基址，512 个位置中仅首个位置通过。Android 内核代码物理地址随启动变化，与这一推测相符。v0.5 未记录菜单实际基址，无法单凭该提示确定具体失败条件。

## 菜单行为

- 不操作时，5 秒后启动原有 Android。任一音量键有效按下后进入手动选择，取消倒计时和 30 秒上限。电源键确认。
- 选择 Android 时沿用三星传入的设备树、原内核和原 Android ramdisk。
- 选择 Linux 时直接跳转到已内置的 7.3.7-gts9wifi 主线内核，传入独立设备树和专用 initramfs。确认前会检查设备树中的 RAM 范围和实际载入地址。如果不匹配，Linux 不启动，菜单重新选中 Android，等待确认。
- Linux 从 TF 卡第一分区启动 Debian 13.7。卡上已有的内核文件保留。本版使用 boot 中的内核副本，更换卡上 Image 不会更新这个内核。模块必须与内置版本匹配。

## v0.5 系列镜像布局

只生成一个 96 MiB 的 `boot.img`。各偏移相对 arm64 Image 起点，文件头另占 4096 字节。

| 偏移 | 内容 |
| --- | --- |
| `0x0000000` | 位置无关菜单和预合成图形 |
| `0x0180000` | 仅供主线使用的设备树 |
| `0x01f0000` | 64 KiB 栈 |
| `0x0200000` | 原 Android Image，保留 BSS 空间 |
| `0x2cc0000` | gzip 格式的 TF 启动 initramfs |
| `0x2e00000` | Linux Image，未压缩 |
| `0x5f80000` | 两个内核所需运行范围的末端，不含该地址 |

按 [arm64 Linux 启动约定](https://docs.kernel.org/arch/arm64/booting.html) 保留内核运行空间。Linux 路径检查整段位于本机已核对的连续 RAM 区间 `[0xa8000000, 0xb01ff000)`。主线 DTB 的内存映射来自测试设备树的 `/memory/reg`，启动时逐字节比对。保留完整的三星 UH 预留范围，关闭主线 DTB 中的内部 UFS 控制器和 PHY。不修改 ABL 原始设备树。

主线 Image 的 `text_offset` 为零，入口必须按 2 MiB 对齐。v0.5.1 接受按 4 KiB 对齐的菜单基址。仅在电源键确认 Linux 且最后一帧提交成功后，按主线入口距前一个 2 MiB 边界的偏移量向低地址搬移 initramfs 和 Image，更新独立 DTB 的 `linux,initrd-start` 和 `linux,initrd-end`。已对齐时无需搬移。目标区仍在原镜像的内存范围内，最多复用 Android 在 RAM 中副本的末尾 0x1ff000 字节。搬移开始后如遇早期故障，需要重启重新加载 Android。该过程不写分区。

| 菜单提示 | 失败条件 |
| --- | --- |
| E1 | 实机与内置设备树的内存表不一致或缺失 |
| E2 | 镜像超出已核对的 RAM 范围或未按页对齐 |
| E3 | 内置设备树头部或 initramfs 地址占位值异常 |
| E4 | Linux Image 或 gzip 启动包的文件头标记异常 |

## TF 卡和失败处理

已通过只读、禁日志回放的临时挂载核对 TF 卡上的 `/sbin/init`、模块目录和启动文件。卡上 Image、原 DTB 和原 initramfs 的哈希与本地项目构建产物一致。

专用 [PID 1 脚本](tf-init.sh) 只检查 `/dev/mmcblk1p1`，最多等待 20 秒。挂载前读取 ext4 UUID，要求匹配仓库根目录 `.tf-uuid` 中的值。该检查用于避免误选卡，不能鉴别受信任的内容。正常启动后 Debian 会读写这张卡。无需向内部 misc 写入启动标记，也不依赖 TWRP 或 kexec。

缺卡、UUID 不匹配、挂载失败、缺少 init 或匹配的模块目录时，脚本尝试普通重启。下一次不操作即可选择 Android。**这一处理依赖主线内核已执行到 PID 1 且能正常重启。** 早期硬件卡死、ABL 拒绝较大镜像、进入 systemd 后的失败都不在该回退范围内。

## 复现和实机验收

在项目根目录的 WSL 中执行。除原菜单依赖外需要 `fdtget`、`fdtput`、`lz4`、`cpio`。默认从 `~/Samsung/galaxy_tab_s9_linux/out/tf-boot-bundle/boot/gts9-linux` 读取固定哈希版本的构建产物，可用 `--bundle` 指定路径。

```sh
python3 -B android-handoff/build.py --dual
python3 -B android-handoff/build.py --dual --check out/dual-menu-v0.5.1/boot.img
```

主机测试遍历 512 个页偏移并检查 RAM 边界。QEMU 使用模拟按键通道，在五个加载地址下检查 Linux 跳转、设备树、最终画面、栈和参数寄存器。测试版在内核主体入口处替换为检查代码，导出搬移后的整段数据并和测试输入逐字节比对。仅模拟搬移时的测试进程允许写入内核代码段。启动脚本的异常逻辑使用模拟设备和挂载命令测试。离线测试无法证明物理缓存维护、真实 TF 控制器、屏幕、无线固件、系统服务或关机链路已可用。

[v0.5.1 离线测试记录](../out/dual-menu-v0.5.1/validation.txt)包含五个加载地址的实际跳转结果。例如在模拟基址 `0xa81a8000` 下，无操作进入原 Android 入口 `0xa83a8000`，选择 Linux 则进入对齐后的 `0xaae00000`。该基址仅为复现样例。候选镜像 SHA256 为 `f92ad11a42fdcd8cd324c93af731eaa745e66c515b7a587393ba2942868be965`。

实机测试应先验证无按键进入 Android，再选 Linux，检查 `uname -r`、`findmnt /`、`lsblk` 和桌面，最后从 Linux 正常重启验证默认回到 Android。若新版无法进入菜单，已验证的回退镜像是 [v0.3 boot.img](../out/android-menu-v0.3/boot.img)，SHA256 为 `4ca36b81c2ec984d47d10079ffb2b384017b9c86f1928698e228619fa3ec607e`。保留现有独立 recovery。构建和检查命令均不会刷写。

## v0.5.2 触摸候选版

使用现有实测模块运行 python3 -B android-handoff/build.py --dual --touch。输出在 out/dual-menu-v0.5.2，已通过离线测试，尚未刷入。build-touch.sh 记录模块构建方法，依赖本机 WSL 内核构建目录及 gts9wifi-fedora-linux 源码。模块哈希固定，重新编译后若不一致需重新核实。

本版仅在 TF 根分区、init 和模块目录检查通过后尝试加载 FTS1BA90A。加载失败仍继续启动。实机仅在 Debian 桌面已启动后验证过手动加载，未验证早期加载。外部模块未签名，内核会记录 taint。未加入 UPower 或 colord 的隔离调整。当前内核未启用 CONFIG_USER_NS，后续应优先评估启用该功能并重新配套模块。

## v0.6 压缩候选版

各版本的文件均填充至 96 MiB。容量按 avbtool 的最大原始镜像 100,593,664 字节计算，已扣除 AVB 预留。下表的占用包括 4 KiB 启动头、载荷、对齐填充和 16 字节三星尾标记。

| 版本 | 已用字节 | 剩余字节 | 剩余 MiB |
| --- | ---: | ---: | ---: |
| v0.5.2 | 99,532,816 | 1,060,848 | 1.01 |
| v0.6 | 84,656,144 | 15,937,520 | 15.20 |
| v0.6.1 | 84,836,368 | 15,757,296 | 15.03 |

新增依赖为 WSL 的 liblz4.so.1。原 Android Image、主线 DTB 和 initramfs 在文件中的位置不变。启动包固定槽位在 v0.6 中剩 298,389 字节，在 v0.6.1 中剩 297,643 字节。分区总余量不会自动增加该槽位的容量。

1. Linux Image 的前 4 KiB 和 32 MiB 以后的内容保持原样。中间部分用单个 LZ4 块编码并补齐至 4 KiB。构建时先用系统库解压并逐字节核对。
2. 电源键确认 Linux 后先检查压缩流的长度、引用距离和解压边界。结构错误显示 E4，仍可选择 Android。这项检查不能验证压缩流的真实性。
3. 提交 Linux 启动画面后，目标入口为菜单基址加 6 MiB 向下取整到 2 MiB 边界。initramfs 在入口前 0x140000 字节。解压段结束于基址加 38 MiB 或更低，源数据位于 46 MiB 之后。随后向低地址正向复制尾段，维护缓存再交接。全程只复用载入镜像的 RAM。此阶段若硬件异常，需要重启以恢复 Android 的内存副本。
4. [QEMU 验证](../out/dual-menu-v0.6/validation.txt)覆盖五个基址。比对范围包含启动包、已解压内核和测试桩。实机解压用时、驱动初始化及进入桌面仍待测。

```sh
python3 -B android-handoff/build.py --compact
python3 -B android-handoff/build.py --compact --check out/dual-menu-v0.6/boot.img
```

## v0.6.1 桌面实测版

实机 v0.5.1 上，UPower 和 colord 因无法创建用户命名空间启动失败，GNOME 设置记录了 25 秒的 D-Bus 超时。临时停用这两个服务的 PrivateUsers 并重新打开设置后，用户确认滑动恢复流畅。该测试未单独区分每个因素。

本版使用相同的 7.3.7-gts9wifi 发布名。[内核配置差异](../out/userns-7.3.7/config.diff)只有两项，启用 USER_NS 并信任原 TF 发版证书。保留 Debian 服务原有的 PrivateUsers 设置。触摸模块用新内核构建并签名，已离线核对签名及两张内嵌证书。模块签名不改变 boot 的 AVB 配置。[模块检查](../out/userns-7.3.7/module-check.txt)覆盖本地 TF 发版包中的 291 个模块及一个触摸模块，版本标识与 5,751 条符号引用均匹配。未逐个读取实卡文件。实机已验证触摸自动加载，UPower 和 colord 在 PrivateUsers=yes 下正常启动。该版未修改 Docker、充电或 Type-C 服务。

在项目根目录使用已固定哈希的内核和模块重建 [v0.6.1 镜像](../out/dual-menu-v0.6.1/boot.img)。

```sh
python3 -B android-handoff/build.py --userns
python3 -B android-handoff/build.py --userns --check out/dual-menu-v0.6.1/boot.img
```

若需要从源代码另行构建内核，在 WSL 中依次运行 build-userns.sh 和 finish-userns.sh，传入同一个新的绝对目录名。第二步会更新 out/userns-7.3.7，需先保留现有配套文件。全新内核构建会生成不同的签名密钥，镜像和模块哈希随之改变。私钥只留在 WSL 构建目录。核实新产物后才能更新 dual.py 中的哈希。

2026-12-14 实机已通过默认 Android、手动 Linux、Debian 正常重启后默认回到 Android 三轮验证。用户确认触摸位置正确、设置页流畅。「正在启动 Linux」画面等待较长，未单独测量解压时间。内核启动至图形目标为 9.927 秒。Docker 服务及套接字、Type-C 生命周期服务仍失败。此前实机已验证双系统入口的回退镜像为 [v0.5.1](../out/dual-menu-v0.5.1/boot.img)。
