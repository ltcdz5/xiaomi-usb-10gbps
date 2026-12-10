# realme-gt5pro

面向真我 GT5 Pro（RMX3888 / SM8650）的 USB 3.2 Gen 2（10Gbps）实验分支，包含校准 DTBO、离线构建脚本与 Host 模式解锁方案。

**适用对象**：具备 fastboot/ADB 操作能力、已备份 dtbo 分区，并接受实验性风险的 GT5 Pro 用户

## 功能

- **Device 模式解锁**：将内层 dwc3 节点的 `maximum-speed` 从 `super-speed` 覆盖为 `super-speed-plus`，使设备模式按 Gen2 初始化。
- **PHY 10G 校准**：把 `qcom,qmp-phy-init-seq` 的四个 RX 均衡寄存器改为小米 14 Pro（同 SM8650）的 10G 值，不再停留在 Qualcomm 5G 基线。
- **原厂 overlay 保留**：不修改原厂 entry 的任何属性，只在末尾追加两个 `target-path` fragment，避免破坏 `__local_fixups__` 偏移。
- **Host 模式方案**：分支内已加入 Realme 设备识别与 `host_only` 审计逻辑；合成目标机 `.ko` 后，通过 kprobe 清除 OPLUS 驱动在 `dwc3_otg_start_host()` 中写入的 `FORCE_GEN1`。
- **离线校验**：构建脚本检查原厂属性、PHY 基线、token 前缀和模拟合并结果，产物不依赖 dtc/fdtput。

## 机型支持

| 机型 | 代号 | 平台 | 状态 |
| --- | --- | --- | --- |
| 真我 GT5 Pro | `RE5C37` / `RMX3888` | SM8650 | 实验（Device 10G + PHY 校准；Host 待模块验证） |

## 原理

### Device 模式

原厂内层 dwc3 节点的 `maximum-speed = "super-speed"`。`dwc3-msm-core.c` 在 probe 时读取该属性并传给 `dwc3_msm_set_max_speed()`，因此设备模式最高为 Gen1。

### Host 模式

OPLUS 驱动在 `dwc3_otg_start_host()` 中检测到 `PHY_HOST_MODE` 后，向 `USB3_PRI_LINK_REGS_LLUCTL(0)`（`0xd024`）的 BIT(10) `FORCE_GEN1_MASK` 写 1，对应源码注释 `/* disable host gen2 */`。该限制不在设备树中，DTBO 无法覆盖。

### PHY 校准

原厂 `qcom,qmp-phy-init-seq` 使用 Qualcomm `pineapple` 基线，四个 RX 寄存器的值为 `0x1578=0x9f`、`0x1580=0x3d`、`0x1978=0x9f`、`0x1980=0x3d`。小米 14 Pro（`shennong`，SM8650）原生 10G，其 165 对序列与基线只有这四个值不同：

| 寄存器 | pineapple 基线 | shennong 10G |
| --- | --- | --- |
| `0x1578`（`RXA_RX_MODE_01_HIGH2`） | `0x9f` | `0x9c` |
| `0x1580`（`RXA_RX_MODE_01_HIGH4`） | `0x3d` | `0x09` |
| `0x1978`（`RXB_RX_MODE_01_HIGH2`） | `0x9f` | `0x9c` |
| `0x1980`（`RXB_RX_MODE_01_HIGH4`） | `0x3d` | `0x09` |

`shennong` 另有两个 PCS TX 项（`PCS_G12S1_TXMGN_V0 = 0x1F`、`PCS_G12S1_TXDEEMPH_M3P5DB = 0x18`），当前候选未包含。`cliffs` 为 SM8635，不属于同平台参照。

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `artifacts/GT5Pro_USB10G_calibrated_UNSIGNED.dtbo` | 校准 DTBO，1,531,904 字节，SHA-256 `BC21BC9A98E883750A1E8E61800879594FCD5D4A0C6E8AB3C8C9C5F392396546` |
| `build_gt5pro_usb_calibrated.py` | DTBO 构建脚本，依赖 `pyfdt` |
| `port-plan.md` | Host 模式 kprobe 移植方案 |
| `harvest-device.ps1` | 采集 `dwc3-msm.ko`、boot 镜像与 live fdt 的脚本 |

## DTBO 说明

每个 entry 在原厂内容末尾追加两个 fragment：

1. dwc3 子节点：`maximum-speed = "super-speed-plus"`；
2. SS PHY 节点：`qcom,qmp-phy-init-seq` 替换为四个 10G RX 值。

采用追加而非直接修改，是因为 `"super-speed"` 变为 `"super-speed-plus"` 会改变属性长度，推移后续结构偏移，使原厂 `__local_fixups__` 中 fragments 65..141 的偏移失效。追加 fragment 可保持原有 20,093 个 token 不变，fixup 偏移继续有效；若 fragment 未被应用，结果回落到原厂 5G，不会破坏原厂 overlay。

构建脚本的自检项：

- 原厂 `maximum-speed` 只出现一次，且为 `super-speed`；
- SS PHY 只有一个 `qcom,usb-ssphy-qmp-dp-combo` 节点；
- 四个 PHY 寄存器为预期基线值；
- 每个 entry 前 20,093 个 token 不变，只新增 12 个 token；
- 模拟合并后的值为 `maximum-speed=super-speed-plus` 和 `0x9c/0x09/0x9c/0x09`。

## 版本差异

仅改速度的旧候选直接把 `maximum-speed` 改成 `super-speed-plus`，可以把链路拉到 10G，但 PHY 仍为原厂 5G 参数，且 entry 经过整体重编：

| 项目 | 仅速度旧候选 | 校准候选 |
| --- | --- | --- |
| 每个 entry 大小 | 762,352 字节 | 763,906 字节 |
| `maximum-speed` | 直接修改 | 原厂值保留，末尾追加覆盖 |
| PHY RX | `0x9f/0x3d` | `0x9c/0x09` |
| overlay 形态 | 整体重编，比原厂少 127 字节 | 原厂前缀不动，只追加 fragment |
| Host 模式 | Gen1 | Gen1 |

## 构建

仓库不包含原厂 DTBO 分区镜像和 base `fdt.dtb`，需要显式传入：

```bash
pip install pyfdt
python realme/build_gt5pro_usb_calibrated.py \
    --stock-dtbo /path/to/dtbo_a.img \
    --base-dt /path/to/fdt.dtb \
    --out realme/artifacts/GT5Pro_USB10G_calibrated_UNSIGNED.dtbo
```

## 验证

1. 备份当前 `dtbo_a`、`dtbo_b` 分区。
2. 将候选刷入当前槽的 `dtbo` 分区。
3. 开机后确认 `su -c 'cat /sys/class/udc/a600000.dwc3/current_speed'` 为 `super-speed-plus`。
4. USBTreeView 应显示 `USB Version 3.2 Gen 2 (10 Gbit/s)` 和 `SuperSpeedPlus`。
5. 在系统空闲时测试吞吐：2 GiB 单流 + 4×512 MiB 并发，与 Gen1 结果对比。
6. Host 模式（接 U 盘）仍为 5G，待 `host_only` 模块移植后验证。

## 注意事项

- Host 模式限制来自 OPLUS 驱动，DTBO 无法解除；需要 `port-plan.md` 中的 kprobe 方案。
- 四个 RX 值为小米 14 Pro 的板级参数，GT5 Pro 的实际信号裕量需真机验证；如出现链路回退或异常，恢复原厂 dtbo。
- 保留原厂 `dtbo_a.img` 与当前 `dtbo_a_now.img` 备份。
- 产物未签名。
