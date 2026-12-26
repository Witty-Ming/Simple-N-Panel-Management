# Simple N-Panel Management

一款为 Blender 打造的紧凑侧栏插件启动器。它把常用的第三方插件入口整理成可自定义的图标网格，点击后再按需显示对应的 N 面板，让侧栏更清爽、插件切换更直接。

当前版本：**1.0.0** · 作者／维护者：**WittyMing** · 许可：**GPL-3.0-or-later**

![Simple N-Panel Management 英文界面实拍](preview.webp)

![Simple N-Panel Management 中文界面实拍](preview-detail.webp)

## 主要功能

- 在 3D 视图、节点编辑器和图像编辑器中提供紧凑的图标启动器，按当前编辑器筛选可用插件。
- 单击入口才展开对应的受管面板，可随时切换、隐藏或归还给 Blender 原生侧栏。
- 支持逐行启用、停用、隐藏、排除、收藏、固定槽位、修改显示名称与图标。
- 支持搜索、拖动排序、调整卡片宽度与每行列数，设置会自动保存。
- 提供收藏区、自定义方案、配置备份、导入导出与恢复原生界面等维护功能。
- 仅管理可独立启停的第三方插件；Blender 自身内置的 N 面板不进入启动器或设置。
- 对 QAddons Manager V2 提供按需接管与生命周期适配，停用、排除或移除后恢复其自身界面。
- 支持英文与简体中文界面，随 Blender 语言切换；布置卡片使用原生输入控件，支持中文输入法。
- 自动清理已卸载或删除插件的失效条目，以及方案中的失效引用，同时保留仍有效的设置。

## 安装

1. 打开仓库的 [Releases](https://github.com/Witty-Ming/Simple-N-Panel-Management/releases) 页面，下载 `panel_manager_v3-1.0.0.zip`。
2. 启动 Blender，打开 **偏好设置 → 扩展（Get Extensions）**。
3. 点击右上角菜单，选择 **从磁盘安装（Install from Disk）**，选中下载的 ZIP 文件，不需要自行解压。
4. 确认扩展 **Simple N-Panel Management** 已启用，并在需要时保存偏好设置。
5. 在 3D 视图中按 `N` 打开侧栏，点击 **Simple N-Panel Management** 标签即可看到启动器。

> 本版本与先前构建的 `1.0.0` 版本号相同，但包含失效条目清理与后台计时器修复。如果已经安装过旧构建，请先保存工程并完全退出 Blender，再以本次发布包替换旧扩展；不要依赖自动更新，也不要在运行中的 Blender 上直接覆盖文件。现有设置格式未变，首次同步会自动清理失效条目。

详细安装、界面操作、设置项和已知边界见 [使用说明](使用说明.md)。

## 兼容性与权限

| 项目 | 说明 |
| --- | --- |
| 扩展类型 | Blender 官方 Add-on Extension，扩展 ID 为 `panel_manager_v3` |
| Blender 版本 | 最低 4.2.0；本版本在 Windows、Blender 5.3.1 完成构建与实际运行验证，未在其他版本或平台逐版测试 |
| 界面语言 | 英文、简体中文 |
| `files` 权限 | 保存启动器设置，并访问用户主动选择或导入导出的本地文件 |
| `clipboard` 权限 | 仅在用户请求复制诊断等信息时访问剪贴板 |
| 许可证 | GNU General Public License v3.0 or later，完整文本见 [LICENSE](LICENSE) |

本插件不要求网络访问。图中出现的第三方插件与本机配置仅用于演示，不随扩展包分发；第三方插件的名称、图标和界面仍归各自权利人。

## 从源码构建

源码位于仓库根目录，扩展清单为 [blender_manifest.toml](blender_manifest.toml)。可使用 Blender 官方扩展构建命令：

```text
blender --command extension build --source-dir . --output-dir <输出目录>
```

也可以直接用 Blender 的 `extension validate` 命令验证源码或发布包。请不要把 `__pycache__`、个人配置或测试文件加入扩展包；清单已排除缓存和 ZIP 文件。

## 发布与校验

每个正式版本通过 GitHub Releases 发布，并附官方构建的扩展 ZIP 与对应的 SHA-256 校验文件。校验文件中的一行可直接用于核对下载的安装包：

```text
sha256sum -c panel_manager_v3-1.0.0.sha256
```

Windows PowerShell 可使用 `Get-FileHash -Algorithm SHA256 <安装包路径>` 对照校验值。

## 许可证

本项目采用 [GNU General Public License v3.0 or later](LICENSE) 许可，版权声明为 `2026 WittyMing`。
