# SR-C3 openpilot（HaiT C3 / tici）

面向 **HaiT C3（comma three / tici）** 的 SR openpilot 定制仓库。  
`zyswht/agnos-builder-hait` 构建的 SR AGNOS 在首次设置时会默认安装本仓库的 **`c3` 分支** 到 `/data/openpilot`。

本仓库独立托管于 CNB，不是 Fork。

## 配套仓库

| 仓库 | 用途 |
| --- | --- |
| [zyswht/agnos-builder-hait](https://cnb.cool/zyswht/agnos-builder-hait) | SR C3 的 AGNOS 系统镜像、全量/OTA 刷机清单（当前 `agnos-20.8.2-sr8`） |
| [zyswht/flash](https://cnb.cool/zyswht/flash) | flash 刷机工具（Windows 单文件 exe；macOS/Linux 也有 release） |
| [SR_C3_FLASH_GUIDE.md](https://cnb.cool/zyswht/agnos-builder-hait/-/blob/master/SR_C3_FLASH_GUIDE.md) | SR C3 刷机、OTA 升级和已有 GitHub 安装迁移到 CNB 的完整步骤 |

## 分支与兼容性

- 默认（也是当前唯一）分支：**`c3`**
- 配套 AGNOS：`zyswht/agnos-builder-hait` 的版本 release（[Releases](https://cnb.cool/zyswht/agnos-builder-hait/-/releases)）
- 本仓 `launch_env.sh` 中 `AGNOS_VERSION="18.5"`，与 `agnos-builder-hait` 的 `userspace/agnos_compat_version` 对齐

## 刷机 / 安装

### 首次安装（会清空数据）

1. 按 [SR_C3_FLASH_GUIDE.md](https://cnb.cool/zyswht/agnos-builder-hait/-/blob/master/SR_C3_FLASH_GUIDE.md) 用 `zyswht/flash` 工具刷 SR AGNOS；
2. 首次设置引导中选择默认的 **SR C3**；
   - 默认源：`https://cnb.cool/zyswht/openpilot.git`
   - 默认分支：`c3`
3. 工具会从本仓 `c3` 分支克隆 openpilot 并安装到 `/data/openpilot`，首次编译约 10 分钟。

### 已有 SR：OTA 升级

AGNOS 的「OTA 系统升级」只更新系统分区，**保留 `/data/openpilot` 和用户数据**，当前 SR openpilot 会继续使用。

### 从其他 openpilot 源切换到本仓（保留数据）

仅当 `/data/openpilot` 工作区干净、可以丢弃本地改动时（详细步骤见刷机指南）：

```sh
cd /data/openpilot
git remote set-url origin https://cnb.cool/zyswht/openpilot.git
git fetch origin c3
git checkout -B c3 origin/c3
git branch --set-upstream-to=origin/c3 c3
rm -f /data/params/d/UpdaterTargetBranch
sync
```

刷/切后可 SSH 到 C3 确认：

```sh
cd /data/openpilot
git remote -v              # 应包含 cnb.cool/zyswht/openpilot
git branch --show-current   # c3
```
