# Galaxy Tab S9 开机菜单

> 本文是分版本的开发记录。最新构建入口见[项目首页](../README.md)。文中 `out/` 下的镜像、日志和预览仅在原工作区可用。

**[v0.6.3 压缩优化版](../out/dual-menu-v0.6.3-compact/boot.img)已刷入并回读校验，实机启动耗时待确认。** 仍使用 LZ4，boot 可用余量 15.03 MiB。构建命令为 `python3 -B android-handoff/build.py --word-lz4`。参见[优化和实测方法](DUAL.md#v063-压缩启动优化)。

**历史实测版本 [v0.6.2 压缩对照版](../out/dual-menu-v0.6.2-compact/boot.img)。** 实测确认 Linux 后 23.553 秒交接内核，Debian 触摸和设置正常。[免解压版](../out/dual-menu-v0.6.2-fast/boot.img)仅完成离线验证。详见[实机计时](DUAL.md#v062-启动计时)。

当前只针对 SM-X710、board-id 04、X710ZCU5CYH4 的备份及本机已有的解锁和验证配置。构建脚本不连接设备。

**v0.5.1 历史测试。** 默认启动 One UI 和手动启动 TF 卡 Debian 13.7 均通过。 上次 Debian 会话中的触摸和设置修复已随重启失效。最新连接显示 One UI 已启动，期间的重启路径没有直接记录。详见[实机记录](../out/dual-menu-v0.5.1/device-test-20261214.txt)。

**v0.6.1 历史测试。** 默认进入 One UI，选择 Linux 已进入 TF 卡 Debian。触摸自动加载，定位正确，设置页滚动流畅。用户反馈「正在启动 Linux」画面等待较久。[实机记录](../out/dual-menu-v0.6.1/device-test-20261214.txt)。 在 WSL 中使用 `python3 -B android-handoff/build.py --userns`。该版本启用用户命名空间，使用已签名的触摸模块和 LZ4 部分压缩，AVB 允许的镜像余量为 15.03 MiB。保留 v0.6 作为原内核的压缩对照版。详见[版本与布局说明](DUAL.md)。

**v0.5 历史测试。** 只写入了 boot 分区。无人操作时倒计时结束进入 One UI。选择 Linux 后菜单报告内存布局不匹配，重新选中 Android，随后成功进入 One UI。主线内核尚未执行。详见[两轮实机记录](../out/dual-menu-v0.5/device-test-20261214.txt)。

**`--dual` 生成 v0.5.1，已刷入。** 该版在确认 Linux 后将主线内核和 initramfs 移到符合对齐要求的内存地址。请先阅读[双系统布局、验证边界和回退说明](DUAL.md)。下文的 `--menu` 仍构建 v0.4。

**v0.4 尚未刷入。** 第一次有效的音量键操作取消倒计时和进度条，进入手动选择。菜单不再设置 30 秒强制启动期限。实机长时间停留仍待测试。

**v0.3 已通过两轮正常重启测试。** 无操作时可见 5 到 1 倒计时，随后自动进入 One UI。音量键来回切换流畅，短按电源键提前启动。两轮均未复现花屏。这个版本在切换时重置 5 秒倒计时，仍有 30 秒上限。详见[实机记录](../out/android-menu-v0.3/device-test-20261214.txt)。

v0.3 和 v0.4 继续使用三星已配置的显存。主机构建时合成首帧及各状态的差异，把每行连续的同色像素编码为一段。首帧每个像素写一次。选项切换保留卡片底色和文字，更新描边、图标和选中标记。倒计时每秒只更新数字和进度条变化的部分。

**v0.2 未通过实机显示测试。** 菜单曾出现横向彩色噪点、局部缺失和黑屏，一次需要强制重启。音量键可移动选中框，无操作可自动进入 Android，启动时间对比支持电源键提前确认。暂不建议用于日常启动。详见[实机记录](../out/android-menu/device-test-20261214.txt)。

## v0.4 操作

- 启动时默认选中内部存储的 Android。无操作 5 秒后进入原内核。
- 松开开机时按住的键。音量加和音量减在两项之间循环，首次有效操作后显示「已取消自动启动」。切回 Android 也不会恢复计时。长按只生效一次，组合键不确认。
- 电源键确认 Android 后立即交接。TF 卡 Linux 仅为菜单项，确认后显示未接入提示，重新选中 Android 并等待再次确认。程序不访问 TF 卡。
- 无法识别设备树或显存参数时跳过菜单。按键通道故障时，为避免无法确认，自动模式继续原倒计时，手动模式恢复 5 秒后启动 Android。

## 构建与离线验证

在项目根目录的 WSL 环境中运行。需要 Python 3、GCC、AArch64 GNU 工具链、qemu-aarch64、Cairo、fontconfig、Noto Sans CJK SC。脚本默认从 ~/Samsung 读取本机的测试 DTB 和项目里的 AOSP 工具，可用 `--dtb` 和 `--tools` 指定。测试用 DTB 不打包进镜像。

```sh
python3 -B android-handoff/build.py --menu
python3 -B android-handoff/build.py --menu --check out/android-menu-v0.4/boot.img
python3 -B android-handoff/build.py --check out/android-handoff/boot.img
```

菜单版写入 `out/android-menu-v0.4/`，保留 v0.2、v0.3 的镜像和实机记录。三个 PNG 对应默认选中 Android、选中 Linux、交接 Android 的模拟显存内容。无 `--menu` 的构建保留原直通版本。字体和编译器版本变化可能影响镜像哈希。

原 Android Image 完整放在 2 MiB 前缀之后。前缀包含位置无关代码、像素数据和 64 KiB 栈。交接时恢复 SP 和 x0 至 x3，沿用 ABL 传入的设备树和原有 ramdisk。只生成 boot 镜像，AVB 页脚为无签名哈希。无需本程序写入其他分区。

## 硬件验证边界

显示逻辑沿用 ABL 已配置的主 CTL、命令模式 DSI 和 2560 × 1600 线性 32 位显存。只在预留 splash 区间内绘图。按键使用 [SPMI v7 observer](https://github.com/torvalds/linux/blob/master/drivers/spmi/spmi-pmic-arb.c) 读取 PMK8550 PON 和 PM8550 GPIO6 的状态。

绘制前检查 CTL 和活动接口的[写入行指针与自动刷新状态](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/msm/disp/dpu1/dpu_hw_intf.c)。自动刷新时不重复触发，手动模式每次更新只提交一次 [CTL_START](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/msm/disp/dpu1/dpu_hw_ctl.c)。提交后至少等 25 ms 再判断空闲，最后一帧同样等待。单次等待上限约 83 ms，超时或发现新的 [DPU 接口欠载标记](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/msm/disp/dpu1/catalog/dpu_9_0_sm8550.h) 就停止绘制并交接 Android。没有改动时钟、路由、DSI 面板参数或中断使能。

仍为单缓冲。空闲状态是采样结果，无法保证自动刷新不会在写入中途开始。DPU 接口欠载标记也不能涵盖所有 DSI FIFO 异常。局部更新减少 CPU 写入量，面板每次传输的数据量仍由固件配置决定。

主机测试模拟寄存器、键序列和时钟，将局部更新结果与整帧绘制逐像素对比。QEMU 执行镜像中的 ARM64 代码，停在原内核主体的第一条指令之前，并对照主机结果检查首帧和交接帧。它无法验证 ABL 是否保持显示时钟、寄存器访问权限、实际面板刷新和按键电平。硬件总线异常可能在软件回退前中断启动。

实机验收时先观察无人操作是否显示 5 到 1 并进入 One UI，再检查两次音量切换、Linux 提示及电源键提前确认。若仅看到三星标志，记录是否比直通版多停留约 5 秒，便于区分跳过菜单与面板未刷新。保留已验证的直通镜像和原始分区备份。
