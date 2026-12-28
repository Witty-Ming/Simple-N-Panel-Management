# Simple N-Panel Management

A compact icon launcher for third-party add-on side panels in Blender. It brings frequently used N-panel entries into a tidy, customizable grid and opens a managed panel only when you select it, reducing sidebar clutter and making add-ons quicker to reach.

**Version:** 1.0.2 · **Author / Maintainer:** WittyMing · **License:** GPL-3.0-or-later

**Languages:** [English](#english) · [简体中文](#简体中文)

![Simple N-Panel Management on the English interface](preview.webp)

![Simple N-Panel Management on the Simplified Chinese interface](preview-detail.webp)

*Actual Blender screenshots. Third-party add-ons and local settings shown in the images are demonstrations only and are not distributed with the extension.*

---

## English

### Overview

Simple N-Panel Management is a Blender add-on extension for the **3D Viewport**, **Node Editor**, and **Image Editor**. Each editor has its own compact launcher in the N sidebar, with native Blender icon buttons for **Rescan**, **Arrange**, and **Settings**.

The launcher manages third-party add-ons and intentionally excludes Blender's own N-panel classes. It does not replace Blender's properties editor or built-in controls.

### Features

- Compact icon grid of enabled, visible, managed add-on panels available in the current editor.
- On-demand display: selecting an entry toggles its managed panel underneath the launcher; selecting another entry switches the active source.
- Per-item controls for real add-on enable/disable, hiding from the launcher, excluding from management, and returning the add-on to its own native sidebar category.
- Favorites, customizable display names and icons, drag-and-drop reordering, fixed slots, adjustable columns, and custom profiles.
- Arrangement editor with a self-drawn card, drag reordering, width adjustment, automatic scrolling, a native icon picker, and inline renaming through Blender text controls so the system input method can be used.
- Save, apply, update, and delete profiles; export and import launcher settings; restore native UI; and undo the latest saved configuration changes.
- Automatic adaptation for the tested **QAddons Manager V2** panels. When a managed source is hidden, excluded, disabled, or removed, its own native panel is restored.
- English and Simplified Chinese interface, following Blender's interface language.
- Automatic cleanup of references to uninstalled or deleted add-ons in the launcher, settings, and saved profiles. Installed add-ons that are merely disabled are kept as disabled entries.
- All launcher state is stored in the add-on's own user configuration; enabling or disabling a third-party add-on uses Blender's actual add-on preferences.

### Compatibility

| Item | Requirement / status |
| --- | --- |
| Extension type | Official Blender add-on extension, extension ID `panel_manager_v3` |
| Blender | Minimum declared version 4.2.0; built and tested with Windows Blender 5.3.1 |
| Interface languages | English, Simplified Chinese |
| Other versions and platforms | Blender 4.2–5.2 and macOS/Linux were not individually tested |
| Built-in N panels | Not listed, not managed, and not saved as launcher entries |

### Installation

1. Open the [latest release](https://github.com/Witty-Ming/Simple-N-Panel-Management/releases/latest) and download `panel_manager_v3-1.0.2.zip`. Do not extract it manually.
2. In Blender, open **Preferences → Get Extensions** and choose **Install from Disk** from the top-right menu. Select the downloaded ZIP.
3. Enable **Simple N-Panel Management** under **Preferences → Add-ons** if it is not already enabled, then save your preferences.
4. In the 3D Viewport, press `N` to open the sidebar and select **Simple N-Panel**. The shorter Chinese label **简易 N 面板** appears in the Chinese interface; the add-on name remains **Simple N-Panel Management**.

Version **1.0.2** removes the duplicate text buttons below the settings list, keeping visibility and management controls on each row, and shortens the sidebar tab to **Simple N-Panel** in English or **简易 N 面板** in Chinese. The extension ID `panel_manager_v3`, configuration format 6, and existing settings remain unchanged. Save your work, quit Blender completely, then install `panel_manager_v3-1.0.2.zip` to replace an older version. Do not overwrite files in a running Blender process or enable two copies of the extension at once.

If you are migrating from an older extension build or the legacy add-on installation, disable the old installation before enabling this package. Existing valid settings are retained; obsolete settings are cleaned during synchronization.

### Quick start

- **Open a panel:** click an icon in the launcher. The selected add-on's managed panel appears under the same sidebar tab. Click it again to collapse it, or click another icon to switch sources.
- **Rescan:** use the circular-arrow icon in the launcher header to rediscover add-ons and reflect enable/disable or registration changes while retaining valid slots and appearance settings.
- **Arrange:** use the A→Z icon to open the self-drawn arrangement card. Click to select, drag past the threshold to reorder, scroll or drag near an edge to navigate long lists, drag the left border to adjust width, right-click for appearance options, and double-click to rename or change the icon. Press `Esc` or **Done** to finish; cancelling a drag leaves the saved order unchanged.
- **Change appearance:** rename an entry or choose a different native Blender icon from the icon grid. For inline renaming, `Enter` confirms and `Esc` cancels. In the appearance card, commit changes with **Save**; previews are not applied until saved.
- **Settings:** use the gear icon to manage individual add-ons. Use the eye and cross/check icons at the right of each row; changes apply to that row directly. The per-row controls distinguish:
  - **Disable:** actually disables the add-on through Blender and records it in the inactive list so it can be enabled again later.
  - **Hide:** keeps the add-on enabled and managed but removes its launcher entry; hidden items can be restored.
  - **Exclude:** returns the add-on to its own native panel and stops managing it without disabling or uninstalling it. Including it again brings back a still-enabled add-on.
- **Favorites and profiles:** favorite available, managed, visible entries; save reusable layouts as profiles with a name; apply, update, or delete them. Configuration backup exports only launcher settings, not project files, credentials, or add-on code.
- **Restore native:** temporarily pauses the launcher and returns all managed native panels to Blender while retaining configuration. Re-enable the launcher from the pause page.

### Deleted add-ons and background messages

When an installed third-party add-on is disabled normally, it remains visible in the settings list as a disabled entry and its slot is preserved. If an add-on is uninstalled or deleted outside this extension, its stale references are removed from the launcher, settings, favorites, exclusions, hidden entries, and saved profiles on synchronization. Other valid entries are preserved. Clicking a stale entry before cleanup is intercepted, cleaned immediately, and reported without attempting to import a missing module.

The source-watch timer treats `KeyboardInterrupt` as an interruption and continues running instead of emitting a background traceback. This applies only to this extension's own callbacks. Tracebacks printed by timers owned by other add-ons, such as Blender Bridge, Side Add Nodes, MP7Tools, Bezier Curve Editor, Max2All, or other installed extensions, originate outside this project and are not suppressed by it.

### Permissions and data

- `files`: stores launcher settings and accesses local files only when you choose to import or export configuration or diagnostics.
- `clipboard`: accesses the clipboard when you request actions such as copying diagnostic information.
- No network permission is requested.

Configuration is stored under Blender's user configuration directory in `panel_manager_v3` as versioned JSON files. Keep backups before upgrading. Diagnostic reports may include the extension version, managed add-on names, local module paths, and failure details; review them before sharing publicly.

### Build from source

The extension source is at the repository root. Build and validate it with the official Blender extension commands:

```text
blender --command extension validate .
blender --command extension build --source-dir . --output-dir <output-directory>
```

The manifest is [blender_manifest.toml](blender_manifest.toml). Do not zip the source directory manually. Caches, hidden repository metadata, and ZIP files are excluded by the manifest; personal Blender configurations and test fixtures must not be added to the repository or package.

### Verification and known limitations

- Uses `blender_manifest.toml` as its authoritative extension metadata and keeps the compatibility `bl_info` in sync. Licensed under GPL-3.0-or-later; the full license is in [LICENSE](LICENSE).
- Tested in an isolated Windows Blender 5.3.1 installation. Compatibility with every Blender version from the declared minimum of 4.2.0, and with macOS or Linux, is not claimed.
- Only one enabled copy of this extension is supported per Blender process. Overwriting loaded code or hot-reloading another copy is not supported.
- The tested QAddons Manager V2 version is the only specially adapted native lifecycle. Unrecognized versions or other custom lifecycles safely fall back to Blender's own panels and are not forcibly taken over.
- The launcher is editor UI, not an always-on-top operating-system window. Very short editor regions or very narrow windows can clip self-drawn controls; enlarge the editor or use the settings list instead.
- The self-drawn arrangement session is a single in-process session. Finish one arrangement session before starting another Blender window's session.
- The self-drawn overlay cannot host the operating system's input-method composition window directly. Renaming uses a Blender native text field and mirrors the edited text into the card. System input methods and candidate windows are provided by Blender and the operating system; not every IME, focus sequence, or platform was exhaustively tested.
- Crashes in a third-party add-on itself, external preference-write failures, full backup disks, and concurrent processes writing the same configuration are outside what this extension can recover automatically. If a broken unregister leaves inconsistent Blender state, restart Blender instead of repeatedly forcing uninstall.

### License

Copyright 2026 WittyMing. Licensed under the GNU General Public License v3.0 or later. See [LICENSE](LICENSE) for the full text.

---

## 简体中文

### 简介

Simple N-Panel Management 是一款适用于 Blender **3D 视图、节点编辑器和图像编辑器**的侧栏插件启动器。每个编辑器都有独立的紧凑入口，并在 N 面板标题栏提供 **重新扫描、布置、设置**三个原生图标按钮。

本插件只管理可独立启停的第三方插件，有意排除 Blender 自带 N 面板类；不替代 Blender 的属性编辑器或内置控件。

### 主要功能

- 以紧凑图标网格列出现已启用、可见、由本插件管理且支持当前编辑器的插件面板。
- 按需显示：点击入口后，在启动器下方展开该插件的受管面板；再点收起，点击另一入口则切换活动来源。
- 每一行支持真实启停插件、从启动器隐藏、排除管理并归还原生侧栏。
- 收藏、自定义显示名称和图标、拖动排序、固定槽位、每行列数及自定义方案。
- 自绘布置卡片支持拖拽排序、拖动边界调宽、长列表自动滚动、原生图标网格和行内改名；名称输入使用 Blender 原生文本控件，可使用系统输入法。
- 保存、应用、更新、删除方案；导出和导入启动器配置；全部恢复原生界面；在已保存的配置间撤销。
- 对实测版本的 **QAddons Manager V2** 按需接管，隐藏、排除、停用或移除后归还其自身原生面板。
- 英文和简体中文界面，跟随 Blender 的界面语言切换。
- 自动清理已卸载或删除插件在启动器、设置和方案中遗留的引用；仍安装但暂时停用的插件保留为停用项。
- 启动器状态保存在本插件自己的用户配置中；第三方插件的真实启停通过 Blender 插件偏好完成。

### 兼容性

| 项目 | 要求／状态 |
| --- | --- |
| 扩展类型 | Blender 官方 Add-on Extension，扩展 ID `panel_manager_v3` |
| Blender 版本 | 清单最低要求 4.2.0；已在 Windows 版 Blender 5.3.1 构建并实测 |
| 界面语言 | 英文、简体中文 |
| 其他版本和平台 | 未逐版验证 Blender 4.2–5.2，也未在 macOS／Linux 实机测试 |
| Blender 内置 N 面板 | 不列入启动器、不受管理，也不保存为本插件条目 |

### 安装

1. 打开[最新发布版本](https://github.com/Witty-Ming/Simple-N-Panel-Management/releases/latest)，下载 `panel_manager_v3-1.0.2.zip`，不要自行解压。
2. 在 Blender 中进入 **偏好设置 → 获取扩展**，点击右上角菜单中的 **从磁盘安装**，选择下载的 ZIP。
3. 如有需要，在 **偏好设置 → 插件** 中启用 **Simple N-Panel Management**，并保存偏好设置。
4. 在 3D 视图按 `N` 打开侧栏，点击 **简易 N 面板**（英文界面为 **Simple N-Panel**）标签即可使用。插件全名保持 **Simple N-Panel Management** 不变。

**1.0.2** 版移除了设置列表下方重复的整行文字按钮，将显示和托管控制保留在各行右侧；同时将侧栏标签精简为英文 **Simple N-Panel**、中文 **简易 N 面板**。扩展 ID `panel_manager_v3`、配置格式 6 和已有设置保持不变。请先保存工程、完全退出 Blender，再安装 `panel_manager_v3-1.0.2.zip` 替换旧版本；不要在运行中的 Blender 上直接覆盖文件，也不要同时启用两份本扩展。

如果从较早的扩展版本或传统插件安装迁移，请先停用旧安装，再启用本包。原有有效设置会保留，失效设置会在同步时清理。

### 快速上手

- **打开面板**：点击启动器中的图标，所选插件的受管面板会显示在同一个侧栏标签下方。再次点击可收起，点击另一图标可切换来源。
- **重新扫描**：点击标题栏的环形箭头，重新发现插件并反映启停或注册变化，同时保留仍有效的槽位和外观设置。
- **布置**：点击 A→Z 图标打开自绘布置卡片。单击选中，拖过阈值后排序；用滚轮或拖到上下边缘滚动长列表；拖动左边框调宽；右键打开外观选项，双击可改名或更换图标。按 `Esc` 或 **完成**退出；取消尚未提交的拖动不会改写已保存顺序。
- **修改外观**：可以改名，也可以从原生图标网格选择其他 Blender 图标。行内改名按 `Enter` 确认、按 `Esc` 取消；外观卡中的选择只更新预览，须点击 **保存**才生效。
- **设置**：点击齿轮图标逐行管理第三方插件。直接点击每行右侧的眼睛和叉号／对勾图标即可作用于该行；列表下方不再重复显示整行文字按钮。注意三种操作的区别：
  - **关闭**：通过 Blender 真实停用该插件，并记入停用列表，之后可再次启用。
  - **隐藏**：插件仍启用并受本插件管理，只是不显示启动器入口，可恢复显示。
  - **排除**：把插件归还原生面板并退出托管，但不会关闭或卸载；重新纳入后，如果插件仍启用就回到启动器。
- **收藏与方案**：可收藏当前可用、受管且可见的入口；以自定义名称保存、应用、更新或删除布局方案。导出的配置只包含启动器设置，不包含工程、凭据或插件代码。
- **全部恢复原生**：暂停本插件，将所有受管面板归还 Blender，同时保留配置和方案；需要时在暂停页点击 **启用启动器**恢复。

### 删除插件与后台报错

正常停用的第三方插件仍保留在「停用插件」中，原有槽位不变。如果插件已在本插件之外卸载或删除，下次同步会自动清理启动器、设置、收藏、排除、隐藏和已保存方案中的旧引用，并保留其他有效条目。若在自动清理前点击旧条目，本插件会拦截加载并立即清理和提示，不再尝试导入不存在的模块。

源监视计时器把 `KeyboardInterrupt` 视为暂时中断并继续运行，本插件自己的回调不再因此输出后台 traceback。该修复仅覆盖本插件回调。Blender Bridge、Side Add Nodes、MP7Tools、Bezier Curve Editor、Max2All 或其他已安装扩展自己的计时器打印的 traceback 来自其他项目，本插件不会屏蔽或修复它们。

### 权限与数据

- `files`：保存启动器设置，并仅在用户主动导入或导出配置、诊断时访问所选本地文件。
- `clipboard`：仅在用户请求复制诊断等信息时访问剪贴板。
- 不申请网络权限。

配置保存在 Blender 用户配置目录下的 `panel_manager_v3` 中，使用带版本号的 JSON 文件。升级前建议备份配置目录及其中的布局导出。诊断报告可能包含扩展版本、受管插件名称、本地模块路径和失败细节；对外分享前请自行检查。

### 从源码构建

扩展源码位于仓库根目录，可使用 Blender 官方扩展命令构建和验证：

```text
blender --command extension validate .
blender --command extension build --source-dir . --output-dir <输出目录>
```

扩展清单为 [blender_manifest.toml](blender_manifest.toml)。不要手动压缩源码目录；清单已排除缓存、隐藏仓库元数据和 ZIP 文件，个人 Blender 配置和测试夹具不应加入仓库或扩展包。

### 验证与已知边界

- 以 `blender_manifest.toml` 作为权威扩展元数据，并同步保留兼容性 `bl_info`。许可证为 GPL-3.0-or-later，全文见 [LICENSE](LICENSE)。
- 已在隔离的 Windows Blender 5.3.1 环境中测试；不声称已兼容从最低声明 4.2.0 起的每个 Blender 版本，也不声称已在 macOS 或 Linux 实机验证。
- 同一个 Blender 进程只支持启用一份本扩展；不支持覆盖已加载代码或热重载另一副本。
- 仅对实测版本的 QAddons Manager V2 做专用生命周期适配。无法识别的版本或其他自定义生命周期会安全回退到 Blender 原生面板，不会被强制接管。
- 启动器位于 Blender 编辑器内部，不是操作系统置顶窗口。极矮的编辑区域或极窄窗口可能裁切自绘控件；请加高区域或改用设置列表。
- 自绘布置是进程内单例，请结束一个窗口的布置会话后，再在另一窗口打开。
- 自绘界面无法直接承载操作系统的输入法组合窗口。改名通过 Blender 原生文本框接收输入，再同步显示到自绘卡片。系统输入法和候选窗由 Blender 和操作系统提供，未穷举所有输入法、焦点时序或平台。
- 第三方插件自身崩溃、外部偏好保存失败、备份磁盘写满，以及多个进程并发写入同一配置，超出本扩展可自动恢复的范围。若异常的注销使 Blender 状态不一致，请重启 Blender，不要反复强制卸载。

### 许可证

Copyright 2026 WittyMing。本项目按 GNU General Public License v3.0 or later 许可发布，完整条款见 [LICENSE](LICENSE)。
