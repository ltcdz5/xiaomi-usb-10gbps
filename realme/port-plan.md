# GT5 Pro Host 模式移植方案

## 目标

在不替换内核的前提下，给真我 GT5 Pro 解锁 **OTG Host 模式**的 USB 3.2
Gen 2（10 Gbps）。Device 模式由 `artifacts/` 里的速度 DTBO 负责；剩下的
锁在 OPLUS 驱动里。

## 为什么只需要 host-only

刷入速度 DTBO 后：

- 内层 dwc3 节点的 `maximum-speed = "super-speed-plus"`；
- `mdwc->max_hw_supp_speed`、`dwc->maximum_speed` 和 gadget 速度都在 probe
  时从该属性初始化；
- 因此 Device 模式不需要任何运行时 hook 就能训练到 Gen2。

剩下唯一的硬锁在 `dwc3_otg_start_host()`：

```c
#ifdef OPLUS_FEATURE_CHG_BASIC
	/* disable host gen2 */
	if (mdwc->ss_phy->flags & PHY_HOST_MODE) {
		dwc3_msm_write_reg_field(mdwc->base,
			USB3_PRI_LINK_REGS_LLUCTL(0), FORCE_GEN1_MASK, 1);
	}
#endif
```

`USB3_PRI_LINK_REGS_LLUCTL(0)` 是 `0xd024`，`FORCE_GEN1_MASK` 是 BIT(10)
（`0x400`）。小米模块的 `host_only` 模式正好 hook
`dwc3_otg_start_host`，在 `PHY_HOST_MODE` 时清掉这一位。对 GT5 Pro 来说，
`dual_role_enable` 可以保持 0：Device 侧的锁已经被 DTBO 解掉。

## 本分支已应用的审计改动

`src/usb_10g_dt.h` 现在识别 `RE5C37` / `RMX3888`，并且当 live DT 的
`maximum-speed = "super-speed-plus"` 时，把它归类为
`UNLOCK_HOST_FORCE_GEN1`，而不是 `ALREADY_NATIVE_10G`：

```c
	static const char *const realme_gt5pro_devices[] = {
		"RE5C37", "RMX3888", NULL
	};
	...
	if (is_realme_gt5pro && p_maxspd &&
	    strcmp((const char *)p_maxspd->val, "super-speed-plus") == 0)
		is_realme_speed_plus = 1;
	...
	if (!tuned && !is_realme_speed_plus) {
		res->status = DT_REJECT_UNCALIBRATED_PHY;
		...
	}
	...
	if (is_realme_speed_plus) {
		res->status = DT_UNLOCK_HOST_FORCE_GEN1;
		...
	}
```

## 设计冲突：PHY 校准门槛 vs PHY 覆盖

现有 SM8650 分支的审计要求 PHY 已经过 10G 校准（`0x1578 != 0x9f`），而 GT5
Pro 上可启动的速度 DTBO 不包含 PHY 覆盖，PHY 仍是原厂 `0x9f`。带 PHY 覆盖的
v2 full DTBO 会被 ABL 拒绝并回 fastboot，因此 `host_only` 模块在 GT5 Pro 上
无法同时满足“PHY 已校准”与“DTBO 可启动”两个条件。

可选路线：

1. 对 GT5 Pro 放宽 PHY 门槛，接受原厂 PHY 参数。设备模式实测 `super-speed-plus`
   且 push 吞吐超过 Gen1，说明原厂 PHY 在该速率下可用；Host 模式的信号裕量仍需
   实测确认。
2. 修改 `vendor_boot` 里的 base DTB，替换 PHY 初始化序列。改动范围大于 DTBO，
   需要重新打包并验证启动。
3. 在模块运行时通过 PHY 驱动的 debugfs/寄存器接口完成校准，再启动 Host。
   依赖具体内核驱动实现，移植成本最高。

本分支已采用路线 1：仅当机型为 `RE5C37` / `RMX3888` 且 live DT 的
`maximum-speed = "super-speed-plus"` 时，审计允许原厂 PHY；其他 SM8650 机型
仍要求 PHY 校准。设备模式 10G 已在真机验证；Host 模式的信号裕量与吞吐仍需
后续实测。

## 需要从目标机采集的输入

合成器需要目标 ROM 的三样东西：

1. `/vendor/lib/modules/dwc3-msm.ko`（或 `/vendor_dlkm/lib/modules/...`）；
2. 当前槽的 boot 镜像（或原始 kernel `Image`）；
3. live 设备树（`/sys/firmware/fdt`），用于审计。

`harvest-device.ps1` 会把它们收集到 `realme/harvest/`，并生成 SHA-256
清单。它只为 dump boot 分区往 `/data/local/tmp` 写一个临时文件，随后删除；
不会刷任何分区。

## 合成命令

`usb_10g_ko_synth` 可以同时把 `dwc3-msm.ko` 当作 donor 和目标：

```bash
usb_10g_ko_synth synth \
    --boot realme/harvest/boot_a.img \
    --donor realme/harvest/dwc3-msm.ko \
    --dwc3 realme/harvest/dwc3-msm.ko \
    --dt realme/harvest/fdt \
    --device RE5C37 \
    --mode host_only \
    --out realme/harvest/usb_10g_otg.ko
```

donor 必须提供与目标 Image 匹配的 `module_layout` 和 `_printk` CRC；
`dwc3-msm.ko` 是最直接的候选。如果它缺少所需的 `__versions` 项，就改用
同 ROM 里的一个 GKI 模块作为 `--donor`。

## 主要技术风险：指令特征

`src/usb_10g_elf.h` 里的 `analyze_dwc3_msm_ko()` 从
`dwc3_otg_start_host` 的 AArch64 指令里推导 `dwc3_msm` / `dwc3` 结构体
偏移。它有四种模式：

| 模式 | 条件分支形态 | 适用 |
| --- | --- | --- |
| A | `tst` + `b.eq` | 小米 6.1 |
| B | `cmp` + `b.eq` | 小米 6.12 |
| C | `cbnz` | 小米 6.6 |
| D | `tbnz wR, #0, <FORCE_GEN1 块>` | 真我 6.1.157 |

A/B/C 都要求分支前面是"读 `ss_phy->flags`、比较、跳到 RMW"的内联形态。
真我 6.1.157 把 `FORCE_GEN1` 写成了一个独立的尾块，由一条
`tbnz w8, #0, fn+0x7ac` 跳进去，前三种模式都不适用。

Pattern D 的严格校验项：

- 函数内唯一的 `movz w*, #0xd024`（`USB3_PRI_LINK_REGS_LLUCTL(0)`）；
- 分支目标是 `base_insn_off`，且测试位为 bit0；
- `flags` 字节加载（`ldrb wR, [xB, #imm]`）直接喂给被测寄存器；
- 回溯到 `ldr xB, [x{mdwc}, #ssphy_off]`，且中途没有任何指令改写 `xB`；
- 块内 `add xR, x{base}, x{d024}` 唯一命中；
- 块内存在 `mov x0, xR` → `bl readl` 与 `mov x1, xR` → `bl writel` 成对调用。

块边界取 `bit10_off + 8`。跳过语义是安全的：该块只做
`readl → orr BIT(10) → writel → readl ×2 → dev_info`，末尾
`b` 回主路径，不包含任何 Host 初始化；分支之后的下一条指令会重新载入
被测寄存器，清寄存器没有副作用。

如果合成失败，错误信息会指出没匹配上的点（例如
`expected 1 mov w*, #0xd024`、`failed to prove ss_phy->flags->tbz`）。
正确做法是反汇编采集到的 `dwc3-otg-start-host`，针对真我的指令序列加模式，
而不是盲目绕过校验。

## 加载与验证

1. 生成 `.ko`，检查 `vermagic`、`__versions`、kCFI preamble 是否匹配目标内核。
2. push 到 `/data/local/tmp`，`insmod`，看 `dmesg` 是否出现
   `usb_10g_otg: armed 1 probe(s) (mode=host_only)`。
3. 接 USB 3.2 Gen 2 的 SSD/扩展坞，检查 Host 链路速度。
4. `rmmod usb_10g_otg` 立即恢复原厂 Host 行为。
5. 有任何异常直接重启；模块不改任何分区。

## 安全事项

- 保留原厂 `dtbo_a.img` 和当前 `dtbo_a_now.img` 备份。
- 不要在原厂、未校准的 DT 上加载模块；审计会拒绝，强行跑等于让 Gen2
  工作在 5G 的 RX 参数上。
- kprobe 挂在 Host 启动热路径上，偏移错了可能把 USB 控制器打挂；
  测试时准备好卸载路径，不要在重要工作期间启用。
