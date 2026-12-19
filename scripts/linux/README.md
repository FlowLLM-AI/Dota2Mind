# Linux 运行环境

用普通用户在 x86_64 Linux 上运行。需要 Bash、Docker、curl、tar 和 flock。脚本优先使用当前用户的 Docker 权限，也支持免密 `sudo docker`。容器内以当前 UID 运行 SteamCMD。游戏资源、登录缓存与 Git 仓库分开。

从项目根目录执行，选择有足够空间的独立目录。已有目录须归自己所有且权限为 700。

```bash
export DOTA2_HOME="$HOME/.local/share/dota2mind"
bash scripts/linux/dota.sh prepare
bash scripts/linux/dota.sh install
bash scripts/linux/dota.sh check
```

- `prepare` 构建 Ubuntu 22.04 镜像，下载并初始化 SteamCMD。需要换源时可设置 `APT_MIRROR`，例如 `http://mirrors.aliyun.com/ubuntu`。
- `install` 在终端提示输入 Steam 登录名，密码和验证只交给 SteamCMD。选择已添加 Dota 2 的账号。首次下载较大，建议在 tmux 中运行。再次执行可检查更新并验证文件。
- `check` 不登录，检查 Linux 可执行文件、游戏配置和资源包。只有可执行文件时仍会失败。通过后还要实际开局验证地图、机器人及结算。

`$DOTA2_HOME/login` 包含私人登录状态，不提交、不共享、不挂载给对局容器。`$DOTA2_HOME/game` 是 Steam 安装根目录。切换账号或更换服务器时应单独管理登录状态。

[设计文档](../../docs/design.md) · [SteamCMD](https://developer.valvesoftware.com/wiki/SteamCMD) · [Dota 2 Linux 容器参考](https://github.com/Passerby/dota2-env/blob/ef92a74357bf88fe88128cdb0186f9f5291da172/docs/DOCKER.md)
