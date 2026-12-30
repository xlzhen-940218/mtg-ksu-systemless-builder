# MindTheGapps → 自挂载 KernelSU 模块构建器

把官方的 **MindTheGapps 17.0.0 arm64**（recovery 安装包）改造成一个
**自带 overlayfs 挂载的 KernelSU 模块**，用于那些「系统分区已满 + KSU 不做 magic mount」的设备。

> 已在小米 Mi Max 2（`oxygen`，LineageOS 24.0 / Android 17 / arm64-v8a，
> 内核 5.4.302-qgki，KernelSU-Next v3.4.2 legacy）上实测安装成功：
> GMS、Play 商店、GSF、Google SetupWizard 全部被系统识别，Play 商店可正常启动。

---

## 为什么需要它

官方 MindTheGapps 是 recovery 安装器，会直接写 `/system`、`/product`、`/system_ext`。
在这台设备上这条路走不通，而且普通的 Magisk 式 GApps 模块也不work：

| 问题 | 实测情况 |
| --- | --- |
| 分区空间不足 | `/system_ext` 457M 只剩 **1.4M**（100% 已用），`/vendor` 346M **已满**，`/` 只剩 101M；只有 `/product` 有 1.1G、`/data` 有 45G |
| KSU 不做 systemless 挂载 | `ksud module metamodule` → `Error: Unsupported`；带 `system/` 目录的探针模块 `mount=true` 但重启后 **零 overlay、零 bind 挂载**，标记文件全部不可见 |
| GMS 不是普通 APK | 包里 **没有 PrebuiltGmsCore.apk**，GMS 核心装在 `system/product/apex/com.google.android.gmssystem.prodvic.apex`（146MB）里，而 apexd 在 early-init 扫描，早于模块脚本 |

## 方案

1. **展平 APEX**：在设备上用 loop 挂载 APEX 的 EROFS 载荷，把
   `priv-app/PrebuiltGmsCoreVic@*/PrebuiltGmsCoreVic.apk` 和两个 xml
   （`privapp_allowlist_*`、`preinstalled_packages_*`）取出来，
   作为普通 priv-app 放进 `/product/priv-app/PrebuiltGmsCore/`。
   这样绕开 apexd 的扫描时序问题。
2. **自挂载 overlay**：模块自带 `post-fs-data.sh`，用
   `mount -t overlay overlay -o lowerdir=/product,upperdir=<模块>/product,workdir=...`
   覆盖 `/product` 和 `/system_ext`。overlayfs 在该内核可用
   （`CONFIG_OVERLAY_FS=y`，实测 `u:r:ksu:s0` + SELinux Enforcing 下挂载成功），
   下层内容完整保留，上层文件用 `chcon u:object_r:system_file:s0` 打标签。
3. **补属性**：官方 `/product/etc/init/gapps.rc` 里的两个属性由 `resetprop` 在
   post-fs-data 设置（init 那时早已解析完 rc 文件）。

### 与官方安装器的差异

| 项 | 处理 | 原因 |
| --- | --- | --- |
| `product/priv-app/VelvetTitan/` | **删除** | 与 `Velvet` 同包名 `com.google.android.googlequicksearchbox`，官方安装器对非 tangorpro 机型也是删掉它 |
| `product/apex/*.apex` | **展平** | 见上 |
| `product/etc/sysconfig/allowed_apex_*.xml` | 删除 | 只在真实 APEX 存在时有意义 |
| `product/etc/init/gapps.rc` | 删除，改用 `resetprop` | init 已解析完 rc，挂载后不会再生效 |
| `system/addon.d/*`、`build.prop`、`toybox`、`META-INF` | 不打包 | recovery 安装器专用，systemless 不需要 |

---

## 目录结构

```
.
├── build.py                        # 一键构建：下载/校验 → 取 GMS → 打包模块
├── install.py                      # 一键安装：push → ksud module install → 重启 → 验证
├── templates/
│   ├── module.prop
│   ├── post-fs-data.sh             # 模块的核心：overlay 挂载 + resetprop
│   └── uninstall.sh
├── scripts/
│   ├── extract_apex_on_device.sh   # 在设备上以 root 解出 APEX 里的 GMS 文件
│   └── extract_apex_on_host.sh     # 在 Linux 主机上 loop 挂载 EROFS 解出同样三个文件（CI 用）
└── .github/workflows/release.yml   # 自动构建并发布到 Release
```

## 环境要求

- Python 3.8+（仅标准库）
- `adb` 在 PATH 中，设备已连接且 **KernelSU / KernelSU-Next 可用**（`adb shell su -c id` 返回 root）
- 磁盘约 3 GB 空闲（源包 519MB + 成品 768MB + 临时文件）
- 设备上需要 `mount`（支持 `-o loop`）、`busybox`（KSU 自带 `/data/adb/ksu/bin/busybox`）
- 目标设备：Android 17（SDK 37）、arm64-v8a

取 GMS 文件有三条路，任选其一：

| 方式 | 需要 |
| --- | --- |
| 设备提取（默认） | 已 root 的设备 + adb |
| 主机提取 | Linux + root + 内核支持 EROFS（`scripts/extract_apex_on_host.sh`） |
| `--gms-dir` | 已经准备好那三个文件的目录（离线 / 复用） |

## 一键构建

```bash
python build.py
```

它会：

1. 下载官方包并校验 SHA-256
   （`3e4cbb79d9b5caf74ebbbfaacf2097a59c48ad9432eaeff4c879842fda3bbd75`）
2. 把 zip 和 `scripts/extract_apex_on_device.sh` 推到设备，用 root 解出 GMS 的 3 个文件再拉回
3. 打包出 `dist/MindTheGapps-17.0.0-arm64-ksu-systemless.zip`（约 768MB）

常用参数：

```bash
python build.py --src MindTheGapps-17.0.0-arm64.zip      # 用本地包，不下载
python build.py --proxy http://127.0.0.1:7897            # 走代理下载
python build.py --device-zip /sdcard/Download/MindTheGapps-17.0.0-arm64.zip   # 复用设备上已有的包
python build.py --gms-dir ./gms                          # 离线：直接用已取出的 GMS 文件
python build.py --out dist/my-gapps.zip
```

`--gms-dir` 需要的三个文件：

```
PrebuiltGmsCoreVic.apk
privapp_allowlist_com.google.android.gmssystem.xml
preinstalled_packages_com.google.android.gmssystem.xml
```

## GitHub Actions：构建后直接发 Release

`.github/workflows/release.yml` 在 `ubuntu-latest` 上跑完整流程并把包传进 Release，**不需要连手机**：

1. 下载官方 MindTheGapps 并校验 SHA-256
2. `sudo bash scripts/extract_apex_on_host.sh gapps.zip gms`
   —— 在 runner 上 loop 挂载 EROFS 载荷，取出 GMS 的三个文件
3. `python build.py --src gapps.zip --gms-dir gms` 打包
4. 生成 `SHA256SUMS`，并尝试上传 workflow artifact（失败不阻断后续发布）
5. 用 `gh release create` / `gh release upload --clobber` 发布（Release 已存在则覆盖资产）

触发方式：

| 触发 | 行为 |
| --- | --- |
| 推送 `v*` 标签 | 构建并发布到该标签的 Release |
| Actions → **Run workflow** | 可填 tag（留空则用 `build-<run number>`）；`publish` 关掉则只构建不发 Release |

工作流已声明 `permissions: contents: write`，无需额外配置 Secret（用内置 `GITHUB_TOKEN`）。

> CI 走主机侧提取，所以 runner 内核必须支持 EROFS。`ubuntu-latest` 自带；
> `modprobe erofs` 不可用时脚本会直接报错退出。本机没有 Linux/root 环境时，
> 用设备侧脚本（`--device-zip`）或预先准备好的 `--gms-dir`。

## 安装

```bash
python install.py dist/MindTheGapps-17.0.0-arm64-ksu-systemless.zip
```

等价手动步骤：

```bash
adb push dist/MindTheGapps-17.0.0-arm64-ksu-systemless.zip /data/local/tmp/mtg.zip
adb shell "su -c '/data/adb/ksud module install /data/local/tmp/mtg.zip'"
adb reboot
```

## 验证

重启后：

```bash
python install.py --verify-only
```

或者手动（注意：`su -c` 里不要再套引号，必要时把过滤放到主机侧）：

```bash
adb shell "su -c 'cat /data/adb/mtg_gapps.log'"          # 挂载日志
adb shell "su -c 'grep overlay /proc/1/mountinfo'"        # 应看到 /product 与 /system_ext 两条 overlay
adb shell "su -c 'pm list packages'" | grep -E "gms|vending|gsf"
adb shell "su -c 'am start -n com.android.vending/com.android.vending.AssetBrowserActivity'"
```

本机实测结果：

```
overlay /product rc=0
overlay /system_ext rc=0
props: gmsversion=17_202606 opa=true

com.google.android.gms   /product/priv-app/PrebuiltGmsCore          26.11.36 (260400-892401869)
com.android.vending      /product/priv-app/Phonesky                 51.8.09-29 [0] [PR] 927580062
com.google.android.gsf   /system_ext/priv-app/GoogleServicesFramework  17-15555506

Status: ok  →  com.android.vending/com.google.android.finsky.unauthenticated.activity.UnauthenticatedMainActivity
```

首次使用需要在「设置 → 账号」里登录 Google 账号。

## 卸载 / 回滚

```bash
adb shell "su -c '/data/adb/ksud module uninstall mtg_gapps'"
adb reboot
```

重启后 overlay 消失，`/product`、`/system_ext` 恢复原样（挂载只存在于内存，模块文件在 `/data`）。
清理残留可删 `/data/adb/mtg_gapps_work_*` 和 `/data/adb/mtg_gapps.log`。

---

## 工作原理细节

**overlay 挂载**（`templates/post-fs-data.sh`）：

```sh
mount -t overlay overlay \
  -o lowerdir=/product,upperdir=/data/adb/modules/mtg_gapps/product,workdir=/data/adb/mtg_gapps_work_product \
  /product
```

- `lowerdir` 是原始只读分区，内容原样可见
- `upperdir` 就是模块里的 `product/` 目录，新增/修改的文件落在这里
- 挂载前统一 `chown 0:0`、目录 `0755`、文件 `0644`、`chcon u:object_r:system_file:s0`
- 脚本在 init 命名空间执行（`ksud` 由 init 拉起），所以 `/proc/1/mountinfo` 也能看到

**为什么不用 KSU 自带的挂载**：这台机器的 KernelSU-Next 是 `legacy` 分支，
内核侧没有任何 magic mount / overlay 实现（vendored 源码里搜不到 overlay），
`ksud module metamodule` 返回 Unsupported，因此模块的 `system/` 目录永远不会被挂上去。
用模块脚本自己挂 overlay 就不依赖这条路径。

## 已知限制

- **设备未认证**：解锁 bootloader + 自制 ROM，Play 完整性（Play Integrity）大概率不过，
  依赖强校验的 App（银行、部分游戏）可能无法使用。
- **GMS 不再是 APEX**：Play 商店无法走 APEX 静默更新通道，GMS 只能按普通系统应用更新。
- **系统更新**：刷入新 ROM 后需要重新安装本模块（模块本身在 `/data`，OTA 不影响）。
- **overlay 让 `/product`、`/system_ext` 变为可写**：运行时的写入会落到模块目录，
  极端情况下可能持续增长，卸载模块即可释放。
- **两个 SetupWizard**：LineageOS 自带 `LineageSetupWizard`，与 Google 的
  `com.google.android.setupwizard` 并存；本机 `user_setup_complete=1`，未出现卡引导，
  但全新刷机后可能需要手动完成 Google 向导。
- 仅适配 **Android 17 / SDK 37 / arm64**；换版本请同时更换 MindTheGapps 包与本仓库的
  `templates/post-fs-data.sh` 里的 `ro.com.google.gmsversion`。

## 常见问题

**Q：构建时卡在设备提取？**
A：确认 `adb shell su -c id` 是 root；确认设备上 `mount -o loop` 可用；
也可以先手动跑一次 `sh extract_apex_on_device.sh <zip> <outdir>` 看报错。

**Q：装完没有 Google 应用？**
A：先看 `/data/adb/mtg_gapps.log`。如果 `overlay /product rc` 非 0，
通常是 `/data` 尚未就绪或 SELinux 拒绝；确认模块没有被 KSU 禁用。

**Q：`pm list packages` 里没有 `com.google.android.gms`？**
A：抓 `logcat -b main | grep -i PackageManager`，多半是 privapp 权限缺失。
本模块已同时提供 `privapp-permissions-google-product.xml` 与 APEX 内的
`privapp_allowlist_com.google.android.gmssystem.xml`。

## 发布到 GitHub

`.gitignore` 已排除 `dist/`、`*.zip` 等产物，仓库里只会提交脚本和模板：

```bash
git init
git add .
git commit -m "MindTheGapps 17 systemless KSU module builder"
git remote add origin git@github.com:<you>/mtg-ksu-systemless-builder.git
git push -u origin main
```

推上去之后即可用 Actions 发包（无需本机参与）：

```bash
git tag v17.0.0 && git push origin v17.0.0     # 自动构建并发布到 v17.0.0
```

或者在 Actions 页面点 **Run workflow** 手动触发。

## 许可与来源

- GApps 内容来自 [MindTheGapps](https://github.com/MindTheGapps) 官方 release，本仓库**不包含**任何 Google 应用文件。
- 本仓库只包含构建脚本与模块模板。