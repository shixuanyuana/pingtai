# 云端与本地分开维护

日常在 Windows 打开「接口自动化」运行本地版。开发云端功能时打开旁边的「接口自动化-云端」。两个目录各自保存文件、暂存区和当前分支，共享 Git 历史和远程仓库。不要在本地运行目录执行切换分支或云端安装命令。

| 用途 | 本地稳定版 | 云端版 |
| --- | --- | --- |
| Git 分支 | main | codex/cloud |
| Windows 目录 | 接口自动化 | 接口自动化-云端 |
| 平台入口 | http://127.0.0.1:8000/ | [公网 IP 直连](public-access/IP-DEPLOYMENT.md)，备用隧道 http://127.0.0.1:19000/ |
| Jenkins | 本机 18080，megashot-smoke | 隧道 19080，cloud-smoke |
| 数据与报告 | 本地项目的 data 目录 | 服务器 /srv/megashot/site/data |
| 触发方式 | 本机平台手动，或模拟仓库提交触发本机 Jenkins | 已部署网页的云端冒烟按钮，只跑 9022 |

## 第一次如何分开

在原仓库的 PowerShell 中执行过以下步骤。工作树已经创建，下面的创建命令只需执行一次。

~~~powershell
git status -sb
git remote -v
git ls-remote --heads origin
git worktree add -b codex/cloud ..\接口自动化-云端 ed3be03
git worktree list
~~~

1. status 检查当前分支和未提交文件。remote 和 ls-remote 分别核对仓库地址及 GitHub 上已有的分支。
2. worktree add 从已验证的本地版本 ed3be03 创建新分支，同时把文件检出到另一目录。未跟踪的文件不会自动带过去，因此本次单独转移了四个云端脚本。
3. 在新目录按文件名暂存，检查差异后创建本地提交。首次 push 使用 -u 关联远程同名分支。

~~~powershell
Set-Location ..\接口自动化-云端
git branch --show-current
git add -- cloud/queue.groovy cloud/site_entry.py cloud/cloud_build.py cloud/install_site.py cloud/README.md
git diff --cached --name-only
git diff --cached --check
git diff --cached
git commit -m "独立保存云端平台入口、Jenkins 队列与 Linux 报告适配"
git push -u origin codex/cloud
~~~

## 下次只改云端怎么做

在「接口自动化-云端」打开终端。先确认第一行输出是 codex/cloud。以修改队列为例，只暂存实际改过的文件。看到差异分页时按 q 退出。

~~~powershell
git branch --show-current
git status -sb
git pull --ff-only
# 编辑并保存 cloud/queue.groovy 后执行
git diff -- cloud/queue.groovy
py -m pytest tests -q -p no:cacheprovider --disable-warnings --tb=short
git add -- cloud/queue.groovy
git diff --cached --stat
git diff --cached
git commit -m "调整云端 Jenkins 排队逻辑"
git push origin codex/cloud
git fetch origin
git diff --name-status origin/main...origin/codex/cloud
git log -1 --oneline origin/main
~~~

暂存错文件可以用 git restore --staged -- 文件名，工作中的修改会保留。推送遇到分支冲突时先停下核对历史，避免强制推送。不要上传 data、个人指南、密钥、机器人配置、密码摘要或 Jenkins 主目录。

## 从代码到运行

推送只更新 GitHub。当前服务器没有自动拉取这个分支。要发布时先选定提交号，备份服务器数据，在新的 Linux 发布副本上完成适配并测试。不要在本地工作树或正在运行的站点上直接运行 install_site.py。

- install_site.py 针对全新解压的 /srv/megashot/site 做一次性修改，包括测试环境默认选择、云端按钮、中文字体、openpyxl 导出与独立通知配置。需要预装 openpyxl、文泉驿正黑字体和 Allure CLI。
- site_entry.py 放到服务器站点根目录，云端使用 site_entry:app。本地仍使用 py .\run.py 和 app.main:app。
- queue.groovy 由云端专用 Jenkins 的 init.groovy.d 加载。它会调整初始化状态及执行器数，只能用于云端专用实例。已有任务的构建命令需另行核对。
- cloud_build.py 放到服务器站点根目录，调用 JenkinsDemo/run_smoke.py。发布时核对服务的 REVISION 是实际部署版本。verify-only 标记仅用于离线检查，须在真实运行前移除。
- 这些文件是现有云端适配代码，不含完整服务器镜像、系统服务配置或凭据。代码回退也不会自动回退服务器数据。

## 云端故障时

先核对云端构建和测试订单状态。隧道中断时服务器上的任务可能仍在执行。确认没有重复写入风险后，打开本地 8000 平台，选择测试环境，使用一键冒烟或本地 Jenkins。云端和本地各有自己的数据库，但共用上游业务环境及部分账号，登录可能互相影响。上游服务中断时切换平台无法恢复上游。两边报告分别查看。

只有确实要共享的修复才单独评审、测试并合入另一分支。不要因为 GitHub 提示 Compare & pull request 就把整个云端分支合并到 main。

第一次看项目可以先读[从一条接口用例到云端自动化测试](LEARNING.md)。
全文部署过程见[公网 IP、Nginx 和证书续期](public-access/IP-DEPLOYMENT.md)。另有未上线的 [Caddy 域名方案](public-access/README.md)。
