# realme-gt5pro

## ADB 实验模块

[下载 KernelSU 模块 v0.1（mb15 + 512 KiB）](artifacts/GT5Pro-adbd-mb15-512k-v0.1.zip) · 作者 `ltcdz5`

适用于真我 GT5 Pro（RMX3888）。在 KernelSU 管理器中选择 ZIP 安装并重启，安装时会校验设备型号和 adbd 版本。需要恢复时，在管理器中停用模块并重启。

面向真我 GT5 Pro（RMX3888 / SM8650）的 USB 3.2 Gen 2（10Gbps）实验分支，包含速度 DTBO、离线构建脚本与 Host 模式解锁方案。

**适用对象**：具备 fastboot/ADB 操作能力、已备份 dtbo 分区，并接受实验性风险的 GT5 Pro 用户

## 结论

- 硬件支持 USB 3.2 Gen 2（10Gbps）。设备模式刷入速度 DTBO 后协商为 `super-speed-plus`。
- ADB 吞吐的剩余限制在用户态 `adbd`：原厂 `com.android.adbd` 的 SS 端点 `bMaxBurst = 0`；AOSP 与 Find N5 均为 4，同机 MTP 为 6。
- Device 模式的限制在设备树：原厂内层 `dwc3` 节点 `maximum-speed = "super-speed"`。
- Host 模式的限制在 OPLUS 驱动：`dwc3_otg_start_host()` 写入 `FORCE_GEN1`，DTBO 无法覆盖。
- PHY 的 `qcom,qmp-phy-init-seq` 覆盖会被 ABL 拒绝，带 PHY 覆盖的 DTBO 会回 fastboot。当前可用产物只改速度。

## 功能

- **Device 模式解锁**：在内层 dwc3 节点追加 `maximum-speed = "super-speed-plus"`，使设备模式按 Gen2 初始化。
- **原厂 overlay 保留**：不修改原厂 entry 的任何属性，fragment 插入 `__symbols__` 之前，target 走原厂 `__fixups__` 的 `usb0` phandle。
- **Host 模式方案**：分支内已加入 Realme 设备识别与 `host_only` 审计逻辑；合成目标机 `.ko` 后，通过 kprobe 清除 OPLUS 驱动在 `dwc3_otg_start_host()` 中写入的 `FORCE_GEN1`。
- **离线校验**：构建脚本检查原厂属性、fragment 编号与模拟合并结果，产物不依赖 dtc/fdtput。

## 机型支持

| 机型 | 代号 | 平台 | 状态 |
| --- | --- | --- | --- |
| 真我 GT5 Pro | `RE5C37` / `RMX3888` | SM8650 | 实验（Device 10G 已实机验证；Host 待模块验证） |

## 原理

### Device 模式

原厂内层 dwc3 节点的 `maximum-speed = "super-speed"`。`dwc3-msm-core.c` 在 probe 时读取该属性并传给 `dwc3_msm_set_max_speed()`，因此设备模式最高为 Gen1。速度 DTBO 只覆盖这一项。

### Host 模式

OPLUS 驱动在 `dwc3_otg_start_host()` 中检测到 `PHY_HOST_MODE` 后，向 `USB3_PRI_LINK_REGS_LLUCTL(0)`（`0xd024`）的 BIT(10) `FORCE_GEN1_MASK` 写 1，对应源码注释 `/* disable host gen2 */`。该限制不在设备树中，DTBO 无法覆盖。

真我 6.1.157 把这段写成了一个独立尾块，由一条 `tbnz w8, #0, fn+0x7ac` 跳进去，块内只有副作用：

```
readl  →  orr BIT(10)  →  writel  →  readl ×2  →  dev_info("Turn on host: FORCE_GEN1_MASK = %d")
```

块尾 `b` 回到主路径，不包含任何 Host 初始化。分支之后的下一条指令会重新载入被测寄存器。因此 hook 这条 `tbnz` 并清掉被测寄存器，即可安全跳过整块。该形态在合成器里记为 Pattern D，校验项见 `port-plan.md`。

### PHY 校准（参考）

原厂 `qcom,qmp-phy-init-seq` 使用 Qualcomm `pineapple` 基线，四个 RX 寄存器的值为 `0x1578=0x9f`、`0x1580=0x3d`、`0x1978=0x9f`、`0x1980=0x3d`。小米 14 Pro（`shennong`，SM8650）原生 10G，其 165 对序列与基线只有这四个值不同：

| 寄存器 | pineapple 基线 | shennong 10G |
| --- | --- | --- |
| `0x1578`（`RXA_RX_MODE_01_HIGH2`） | `0x9f` | `0x9c` |
| `0x1580`（`RXA_RX_MODE_01_HIGH4`） | `0x3d` | `0x09` |
| `0x1978`（`RXB_RX_MODE_01_HIGH2`） | `0x9f` | `0x9c` |
| `0x1980`（`RXB_RX_MODE_01_HIGH4`） | `0x3d` | `0x09` |

`shennong` 另有两个 PCS TX 项（`PCS_G12S1_TXMGN_V0 = 0x1F`、`PCS_G12S1_TXDEEMPH_M3P5DB = 0x18`）。`cliffs` 为 SM8635，不属于同平台参照。

这些值只作为分析记录。任何带 PHY 覆盖的 DTBO 在 GT5 Pro 上都会被 ABL 拒绝，不能作为可刷产物。
速度 DTBO 保留原厂 PHY；审计仅对 `RE5C37` / `RMX3888` 且
`maximum-speed = "super-speed-plus"` 的状态放行，其他 SM8650 机型仍要求 PHY 校准。
Host 模式的信号裕量仍需实测。

## 真机验证

| 项目 | 结果 |
| --- | --- |
| 设备 | RMX3888（GT5 Pro），SM8650 |
| 链路速度 | `super-speed-plus`（USB 3.2 Gen 2，10 Gbit/s） |
| ADB push 512 MiB（疑似零填充） | 0.66 秒，776 MiB/s；受 ADB 压缩影响，不能作为裸吞吐依据 |
| ADB pull 单流 | 78.6–81.2 MiB/s（真实随机文件）；零填充 43–82；delayed ACK 约 135 MiB/s |
| ADB pull 单流（adbd `bMaxBurst = 4` 运行时测试） | 83.7–106.1 MiB/s |
| ADB pull 4 并发（真实随机文件） | 原厂 61.6–73.9 MiB/s；mb4 191.7–207.0 MiB/s |
| `adb exec-out` | 16.7 MiB/s |
| 设备端读文件 | 约 1 GB/s |
| MTP 大文件（Gen2 写入） | 峰值约 479.7 MiB/s |

链路协商为 Gen2。MTP 写入和 ADB pull 方向相反，Bulk IN 的瓶颈仍需按请求测量。

512 MiB push 的 776 MiB/s 按源文件大小计算。可压缩数据的成绩不能用于判定总线吞吐或协商速率。

### ADB 吞吐限制

原厂 adbd（`com.android.adbd` 37.0.0）的 SS 端点描述符 `bMaxBurst = 0`：

- AOSP Android 12–16：`bMaxBurst = 4`；
- OPPO Find N5 的 Google 原版 adbd：`bMaxBurst = 4`；
- 同机 MTP `libmtp.so`：`bMaxBurst = 6`。

DWC3 把 `maxburst = bMaxBurst + 1` 写入 `DEPCFG_BURST_SIZE`，因此 ADB 的最大突发为 1 KiB，MTP 为 7 KiB。16 KiB 的 adbd 请求在 GT5 Pro 的 6.1 内核上还会走 `vmalloc + SG`（`f_fs.c` 的 `data_len > PAGE_SIZE` 分支）。

固定设备端请求块为 512 KiB，真实文件 pull 的多轮记录如下。速度单位为 MiB/s，四并发按合计吞吐计。

| 端点突发参数 | 单流 | 四并发 |
| --- | --- | --- |
| 6 | 119–126 | 353 / 203 / 362 |
| 8 | 129–159 | 两轮 344–374，另一次约 200 |
| 15 | 128–151，中位约 137 | 386–438，中位约 419 |

当前实验版采用 15 + 512 KiB。RMX3888 已验证 KernelSU 模块重启挂载，运行中 adbd 的 SHA-256 为 `a962df76bf48d19e4c1caf830ab6d29f9c1dc4d10fccf4a19b938df7595a9869`。表中吞吐来自同一实验二进制的前期测试。

Windows adb 37.0.3 的 WinUSB 读调用将请求长度作为参数传入。实际包长、同时在途请求数和完成间隔仍待采样。后续以同一批真实文件交错复测原厂与实验版，每组至少三轮并校验文件；再对齐主机 Bulk IN 与设备端 FunctionFS/DWC3 的提交和完成时间，判断空档出现在何处。

模块方式必须在 bind mount 后执行 `mount -o remount,suid`，否则 SELinux 的 `nosuid_transition` 会拒绝 `init` → `adbd` 域切换，adbd 不会启动。不要改 `tx-fifo-max-num = 16`，片上 TX RAM 只有 27,696 字节，最多设 8。

## DTBO 版本

| 版本 | 布局 | 结果 |
| --- | --- | --- |
| v1 target-path | fragment 追加在 `__local_fixups__` 之后 | bootloader 拒绝，进 fastboot |
| v2 speed | fragment 插在 `__symbols__` 前，target 用 `__fixups__` 的 `usb0` phandle | 能启动，`super-speed-plus` 已验证 |
| v2 full | v2 speed + PHY 覆盖 | bootloader 拒绝，进 fastboot |

恢复时优先刷 25 MB 的完整 `dtbo` 备份。只刷约 1.5 MB 的小镜像时，如果上一次是失败镜像，可能仍停在 fastboot。

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `artifacts/GT5Pro_USB10G_speed_UNSIGNED.dtbo` | 速度 DTBO，1,527,808 字节，SHA-256 `B93AB8015F02167B2AB66855733C848624AD9FCE0DCD68F77949E5B009D25A36` |
| `build_gt5pro_usb_v2.py` | DTBO 构建脚本，`--mode speed` / `--mode full`，依赖 `pyfdt` |
| `build_gt5pro_usb_calibrated.py` | 旧 v1 构建器，保留给 v2 复用解析函数 |
| `port-plan.md` | Host 模式 kprobe 移植方案 |
| `harvest-device.ps1` | 采集 `dwc3-msm.ko`、boot 镜像与 live fdt 的脚本 |
| `backup-dtbo.ps1` | 在 fastboot 模式备份当前槽或 A/B 两槽的 `dtbo` |
| `restore-dtbo.ps1` | 校验镜像摘要并把备份刷回当前 `dtbo` |
| `verify_artifacts.py` | 校验已发布 DTBO 的摘要、entry 与 overlay 布局 |

## DTBO 说明

v2 每个 entry 在原厂 762,479 字节的基础上增加 5 字节，插入一个 `fragment@142`：

1. `target` 是 `0xFFFFFFFF`，由原厂 `__fixups__` 的 `usb0` 解析为 dwc3 节点；
2. `__overlay__/a600000.dwc3` 只包含 `maximum-speed = "super-speed-plus"`。

fragment 必须插在 `__symbols__` 之前。v1 把 `target-path` fragment 追加在 `__local_fixups__` 之后，布局不被 GT5 Pro 的 bootloader 接受。

构建脚本的自检项：

- 原厂 `maximum-speed` 只出现一次，且为 `super-speed`；
- 每个 entry 的 fragment 编号和覆盖属性符合预期；
- 模拟合并后的值为 `maximum-speed=super-speed-plus`。

`--mode full` 额外检查 SS PHY 只有一个 `qcom,usb-ssphy-qmp-dp-combo` 节点，
且四组 RX 寄存器符合原厂基线。

## 构建

仓库不包含原厂 DTBO 分区镜像和 base `fdt.dtb`，需要显式传入：

```bash
pip install pyfdt
python realme/build_gt5pro_usb_v2.py --mode speed \
    --stock-dtbo /path/to/dtbo_a.img \
    --base-dt /path/to/fdt.dtb \
    --out realme/artifacts/GT5Pro_USB10G_speed_UNSIGNED.dtbo
```

`--mode full` 仅用于实验，产物会被当前 bootloader 拒绝。

原厂输入不入库，因此仓库外的使用者可以校验已发布镜像的摘要与结构，
但不能在缺少对应 ROM 原厂输入时独立重建同一镜像。

## 验证

1. 备份当前 `dtbo_a`、`dtbo_b` 分区。
2. 将速度 DTBO 刷入当前槽的 `dtbo` 分区。
3. 开机后确认 `su -c 'cat /sys/class/udc/a600000.dwc3/current_speed'` 为 `super-speed-plus`。
4. USBTreeView 应显示 `USB Version 3.2 Gen 2 (10 Gbit/s)` 和 `SuperSpeedPlus`。
5. 在系统空闲时用真实文件测试 MTP/ADB，记录方向、压缩设置、实际字节数与总耗时。
6. Host 模式（接 U 盘）仍为 5G，待 `host_only` 模块移植后验证。

### 校验已发布产物

```bash
pip install pyfdt
python realme/verify_artifacts.py
```

校验脚本逐项检查：

- 文件摘要与 `artifacts/SHA256SUMS` 一致；
- DTBO 包含 2 个 entry；
- 每个 entry 恰好包含一个 `maximum-speed = "super-speed-plus"`；
- 新增 fragment 的 `target` 使用外部 fixup；
- fragment 位于 `__symbols__` 之前；
- `__fixups__/usb0` 引用新增 fragment。

### 备份与恢复

设备进入 fastboot 后，备份当前槽：

```powershell
.\realme\backup-dtbo.ps1
```

备份 A/B 两槽：

```powershell
.\realme\backup-dtbo.ps1 -Both
```

恢复时传入完整备份：

```powershell
.\realme\restore-dtbo.ps1 -Image .\realme\backup\dtbo_a.img
```

脚本会在刷入前打印镜像 SHA-256。恢复应使用完整的原厂 `dtbo` 备份；
约 1.5 MB 的实验镜像不能代替原厂备份。

## 注意事项

- Host 模式限制来自 OPLUS 驱动，DTBO 无法解除；需要 `port-plan.md` 中的 kprobe 方案。
- PHY 覆盖会导致 ABL 回 fastboot，不要把它放进要日常使用的 DTBO。
- 保留原厂 `dtbo_a.img` 与当前 `dtbo_a_now.img` 备份。
- 产物未签名。
- Pattern D 来自真我 6.1.157 的指令形态。换用其他 ROM 或 OPLUS 驱动版本后，
  合成器应因特征不匹配而拒绝，不能放宽校验强行生成模块。
- Device 模式已验证不代表 Host 模式已验证。原厂 PHY 参数下 Host 侧的
  信号裕量、吞吐与长期稳定性仍待实测。
