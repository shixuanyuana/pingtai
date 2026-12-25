# 从一条接口用例到云端自动化测试

这份笔记适合第一次接手平台的人。先读前四节，再按兴趣点开提交。只想学一个例子，就从“创建直播”开始。

## 一、先分清两个选择

| 你在选什么 | 选项 | 影响 |
| --- | --- | --- |
| 测试程序运行在哪台电脑 | Windows 本地或阿里云 | 决定谁执行任务，报告存到哪里 |
| 请求发往哪个业务系统 | 测试环境 9022 或正式环境 | 决定会读写哪边的业务数据 |

例如，坐在自己的电脑前点击「云端冒烟 · 9022」，执行程序在云服务器，业务请求发到测试环境。关掉浏览器不会取消已提交的云端任务。本地平台也能访问正式环境，所以运行前要看右上角。

## 二、我们怎样把手工测试做成自动化

| 做过的事 | 你可以学到什么 | 去看哪次提交 |
| --- | --- | --- |
| 用 FastAPI 建网页和接口，用 SQLite 保存用例和记录 | 前端收集参数，后端发请求并保存结果 | [5fcd7f1](https://github.com/shixuanyuana/pingtai/commit/5fcd7f1e4766a19afa5d7980f904274c080743fd) |
| 整理接口、GET 排前面、标注超管权限 | 先按业务和权限选用例。GET 也要核对实际行为 | [38787bf](https://github.com/shixuanyuana/pingtai/commit/38787bfdc95f01df11c00e1c4d2a6fff0436fdff) |
| 用 pytest 管理测试，生成 Allure 报告 | pytest 负责执行和断言，Allure 帮你找到失败步骤 | [622d5a4](https://github.com/shixuanyuana/pingtai/commit/622d5a4914645fa0e458334105ad63f48ee21226) |
| 用 fixture 准备前置数据，给用例标风险 | 缺少设备或场地就说明原因，避免填一个随意的 ID | [b0123ff](https://github.com/shixuanyuana/pingtai/commit/b0123ff68c04bbb5e7205a68faf0a4e2ed086565) |
| 从浏览器 HAR 还原直播、录像和集锦流程 | 学会找请求顺序，以及哪个响应给下个请求提供参数 | [27325cb](https://github.com/shixuanyuana/pingtai/commit/27325cbbca008060ccf323bf300daf65ad46acec) |
| 按环境查询场地和录像，页面显示名称 | 同名场地在不同环境的 ID 可能不同，选名称后再传对应的 ID | [01dad1e](https://github.com/shixuanyuana/pingtai/commit/01dad1ea556dfb83f92d238382c29e0ff08bb4d0) |
| 先创建再关联清理用户、角色等资源 | 只清理本轮创建的对象，上游失败时跳过依赖操作 | [9338e8e](https://github.com/shixuanyuana/pingtai/commit/9338e8e8858c42c0ebb9e953630897fb90bbfd26) |
| 自动续期 Token，同时保留临时登录 | 认证解决“你是谁”，角色权限决定“你能做什么” | [0962958](https://github.com/shixuanyuana/pingtai/commit/09629583d03dc043b92fd83be90af8f951c0bbec) |
| 从模拟提交触发 Jenkins，到全量冒烟 | 区分一次构建、一个场景和场景中的多次请求 | [dc100ef](https://github.com/shixuanyuana/pingtai/commit/dc100effb7fb41ac9e8039b65ccabf1b90a0bc9d)、[c417123](https://github.com/shixuanyuana/pingtai/commit/c417123847b242495b00077157488d18d4a2c83c) |
| 限流时暂停写入，检查归档是否对应本轮 | 失败要保留证据，旧报告不能当成本次结果 | [40a5911](https://github.com/shixuanyuana/pingtai/commit/40a591164148fc7453c58a25d7dd06d00fcfbbb2) |
| 钉钉个人通知附 PDF、Excel | PDF 快速看失败，Excel 对照参数和响应。报告可能含敏感业务数据 | [8ad2f49](https://github.com/shixuanyuana/pingtai/commit/8ad2f490cf1fe2c69852ed80a0c8f23f8e5f67f8)、[bbfb8ec](https://github.com/shixuanyuana/pingtai/commit/bbfb8ec4e612f2c85cc1ff40523268417b6e5484) |
| 做桌面模拟推送和后台检查 | 用提交号把一次推送与对应构建匹配 | [ed3be03](https://github.com/shixuanyuana/pingtai/commit/ed3be03d1dc7d864cecd894b36565bb239d9f38d) |
| 分出 Linux 入口、任务队列和报表适配 | 让云端和本地独立启动、各自保存数据 | [8a109be](https://github.com/shixuanyuana/pingtai/commit/8a109bed0e8cca1685c8372db8449fcc200286e0) |

### 用创建直播理解接口关联

1. 在浏览器开发者工具的「网络」里记录一次正常操作并导出 HAR。先看请求方法、路径和顺序。原始 HAR 可能带登录信息，不要提交进 Git。
2. 找到登录、创建预约订单、创建直播、查询直播列表等关键请求。用本轮预约返回的授权信息创建直播，再用本轮结果核对列表，避免照抄历史 ID。
3. 单接口测试关注一个请求。场景测试还要核对几个步骤是否指向同一场直播。HTTP 200 只说明收到了成功的 HTTP 响应。若响应正文 code 为 400，正常用例应判失败。
4. 预约失败时先排查这一项。后面没有本轮直播 ID，删除步骤应跳过。不要随便找一条历史记录代替。

**读报告的小练习**：早期 Jenkins 的 28/28 是网页查询中的接口统计。后续一次全量构建纳入 23 个场景，16 个通过、3 个失败、4 个跳过。先找 3 个失败项的第一处错误，再回头看哪些跳过项依赖它们。这两个数字统计的对象不同。

## 三、部署是怎么做的

可以把部署理解成把程序和它依赖的运行环境放到另一台电脑上，并让它能自己启动。

1. **准备机器。** 阿里云 Ubuntu 22.04 的内存只有 1 GB。使用 Python 虚拟环境、Java 和 systemd，增加交换空间并限制 Jenkins 并发。交换空间不能替代物理内存。
2. **放置程序。** 把选定版本的源码放到服务器，单独初始化数据库。Linux 使用中文字体和 openpyxl 生成附件，Windows 保留自己的报表工具。账号和钉钉配置单独迁移，不写入仓库。
3. **启动与访问。** systemd 管理网站和 Jenkins。可直接通过 HTTPS 登录。备用桌面快捷方式建立加密隧道，所以备用入口显示 127.0.0.1。这个地址只在配置过的电脑上有用。具体 IP 和登录方法看私人使用指南。
4. **接通任务。** 云端网页提交请求，Jenkins 的 cloud-smoke 任务执行已部署代码。测试结果写入报告，再由钉钉机器人通知本人。云端第 1 次成功构建是离线自检，验证了报表和归档，未验证全部真实业务或钉钉收件。

| 操作 | 实际发生什么 |
| --- | --- |
| 桌面「GitHub 模拟推送」 | 给模拟仓库写一条提交，本地 Jenkins 检测后执行测试 |
| 把平台源码推到 codex/cloud | 代码保存在 GitHub 的云端分支，服务器仍运行原版本 |
| 网页「云端冒烟 · 9022」 | 在服务器上测试当前已安装版本，不会推送 GitHub 或自动部署 |

## 四、为什么保留两套，怎样练习 Git

main 保留本地稳定版，codex/cloud 保存云端适配。git worktree 让两个目录同时存在，改云端时不用把正在运行的本地目录切到另一份代码。两边共用业务账号和上游服务，如果云端断线，先确认旧任务不再写入，再回本地重跑。

**第一次练习只读命令即可。** 在「接口自动化-云端」目录打开 PowerShell，依次执行下面四行，不会改变文件或触发构建。

~~~powershell
git worktree list
git status -sb
git log --oneline -5
git diff --stat main...codex/cloud
~~~

第一行看两个目录在哪，第二行看自己站在哪个分支，第三行查最近谁做了什么，第四行看云端多了哪些文件。再试试 `git show --stat 27325cb`，找到 HAR 改造涉及的文件。

下次真正修改代码时，按“先看分支 → 修改 → 测试 → 暂存选定文件 → 检查差异 → 本地提交 → 推送指定分支”的顺序。具体命令和回退注意事项见[分支操作指南](README.md)。

## 五、历史提交索引

以下按时间从早到晚列出本次整理之前的提交。点击编号可以看当时修改的代码。服务器上配置的启动项、账号迁移和密钥管理不属于 Git 提交。


- [5fcd7f1](https://github.com/shixuanyuana/pingtai/commit/5fcd7f1e4766a19afa5d7980f904274c080743fd) 初始化接口自动化平台
- [ad9c24e](https://github.com/shixuanyuana/pingtai/commit/ad9c24e134dd18e980a35985e50bfe0123c4a134) 独立token保存和新增用例
- [a7a8eb3](https://github.com/shixuanyuana/pingtai/commit/a7a8eb3e8d87fc2cdc4a9ad39d7bcc1752bfe965) 更新创建预约直播，创建预约，创建录像，删除录像三个场景接口关联用例
- [880bb7c](https://github.com/shixuanyuana/pingtai/commit/880bb7cb0ef9795c13b1ba45b6c99bcdfd2a8f05) 完善删除直播场景并优化界面
- [98ec71d](https://github.com/shixuanyuana/pingtai/commit/98ec71d6c15412dccd4d8f0ac78767c217f06a7a) 新增球馆和场地创建、删除关联场景
- [878c436](https://github.com/shixuanyuana/pingtai/commit/878c4368eb74458cb406d297912b95bf4eb438cf) feat: 新增删除设备场景
- [12f88d6](https://github.com/shixuanyuana/pingtai/commit/12f88d669deda17c51858ca7905944e2a21f22b6) feat: 补齐核心业务接口用例并修正直播查询参数
- [622d5a4](https://github.com/shixuanyuana/pingtai/commit/622d5a4914645fa0e458334105ad63f48ee21226) 引入了allure和pytest去管理用例
- [7ca2181](https://github.com/shixuanyuana/pingtai/commit/7ca21816f6d41dd06f567e7b89c4b32f28edf54b) 优化了冒烟测试的自动值，修复了取消录像的用例
- [e703577](https://github.com/shixuanyuana/pingtai/commit/e7035771f423af9f29ce604e7a365b6535e29682) 添加集锦场景
- [bd68356](https://github.com/shixuanyuana/pingtai/commit/bd683569583ce927ef5bbfd26300a845ca1ca2a1) 总的去整理接口，通过研发的接口文档和让GPT自己登录测试环境去整理所有的接口用例
- [8cc7d6d](https://github.com/shixuanyuana/pingtai/commit/8cc7d6d7b9de42fe0fce9f285d3861d137b1e236) 新增了平台新增和删除等接口
- [3b20887](https://github.com/shixuanyuana/pingtai/commit/3b2088702b66b277e59d9fa0ff13e19706ffdb9f) 修改样式和小程序接口自动化一致样式
- [38787bf](https://github.com/shixuanyuana/pingtai/commit/38787bfdc95f01df11c00e1c4d2a6fff0436fdff) 整理GET接口并标注超管权限
- [b0123ff](https://github.com/shixuanyuana/pingtai/commit/b0123ff68c04bbb5e7205a68faf0a4e2ed086565) 接入 pytest 用例数据关联和风险标记，修复删除场景报告记录
- [27325cb](https://github.com/shixuanyuana/pingtai/commit/27325cbbca008060ccf323bf300daf65ad46acec) 按 HAR 请求顺序补全直播、录像与打点集锦场景，优化参数填写和回显
- [324539a](https://github.com/shixuanyuana/pingtai/commit/324539a1611c1713e51fbe7fb99c900931258cf9) 补齐普通用户服务器创建和删除、球馆单删、集锦删除及页面查询场景
- [9338e8e](https://github.com/shixuanyuana/pingtai/commit/9338e8e8858c42c0ebb9e953630897fb90bbfd26) 补齐群组、面板、角色、用户和单独球馆场景，按创建 ID 联动删除
- [b22fafc](https://github.com/shixuanyuana/pingtai/commit/b22fafc8374b542e7379a89e885d1c7c7c957606) 调整集锦场景顺序：先创建，再查看，最后删除
- [544d70f](https://github.com/shixuanyuana/pingtai/commit/544d70fdb460f21e4cb64ee3cc2ce7f7cb476dae) 直播和录像场景改用右上角刷新全部，保留已填写参数和可用场地
- [2c70749](https://github.com/shixuanyuana/pingtai/commit/2c70749a2055703bf7ad0932fff5271e746ea334) 统一场景执行结果样式，分步展示状态和关联信息，支持折叠格式化响应
- [29d9de6](https://github.com/shixuanyuana/pingtai/commit/29d9de6e272588c5104cc90e5951105463b76b69) 统一场景刷新按钮至标题右侧，刷新删除列表时保留有效选择
- [4599e44](https://github.com/shixuanyuana/pingtai/commit/4599e444ff6feab0171e31567fb1c96ec1300682) 移除单独创建和删除球馆的场景入口，保留球馆场地联动
- [a49431d](https://github.com/shixuanyuana/pingtai/commit/a49431d8ca3e2015c6e4c9ef2a54a67e47d19618) 收起下拉框下方空白 ID 输入框，重排服务器表单并统一手填校验
- [40c3847](https://github.com/shixuanyuana/pingtai/commit/40c3847b40ede54cf615188ed8ba84aece7594d9) 统一冒烟场景命名与排序，完善角色权限选择和创建参数默认值
- [951dab1](https://github.com/shixuanyuana/pingtai/commit/951dab1e78b6828e0383bbc4ac02098aeecba269) 为 Allure 冒烟执行记录和历史报告增加独立删除功能
- [3b57f5b](https://github.com/shixuanyuana/pingtai/commit/3b57f5b524d7a19209329a8c10d6d88b2362675d) 添加一键冒烟测试流程
- [01dad1e](https://github.com/shixuanyuana/pingtai/commit/01dad1ea556dfb83f92d238382c29e0ff08bb4d0) 一键冒烟支持正式环境、自动查询凭证和场地录像联动下拉
- [6c3a089](https://github.com/shixuanyuana/pingtai/commit/6c3a089e94c2a0b0a9084b44b3da5fe8ab4b963f) 新增录像添加面板并打点场景，接入一键冒烟和集锦流程
- [dc100ef](https://github.com/shixuanyuana/pingtai/commit/dc100effb7fb41ac9e8039b65ccabf1b90a0bc9d) 接入 Jenkins 自动冒烟，模拟项目提交后触发测试环境查询并归档报告
- [c417123](https://github.com/shixuanyuana/pingtai/commit/c417123847b242495b00077157488d18d4a2c83c) Jenkins 在 9022 测试环境执行全部冒烟场景并归档报告
- [0962958](https://github.com/shixuanyuana/pingtai/commit/09629583d03dc043b92fd83be90af8f951c0bbec) 正式环境自动续期 Token，支持临时登录测试权限和恢复默认账号
- [40a5911](https://github.com/shixuanyuana/pingtai/commit/40a591164148fc7453c58a25d7dd06d00fcfbbb2) 控制网页查询节奏，限流时中止冒烟写入并校验 Jenkins 报告
- [8ad2f49](https://github.com/shixuanyuana/pingtai/commit/8ad2f490cf1fe2c69852ed80a0c8f23f8e5f67f8) Jenkins 冒烟测试接入钉钉个人通知，支持单聊配对与断线重连
- [bbfb8ec](https://github.com/shixuanyuana/pingtai/commit/bbfb8ec4e612f2c85cc1ff40523268417b6e5484) 完善 Jenkins 冒烟报告，钉钉单聊附送 PDF 和 Excel 接口明细
- [ed3be03](https://github.com/shixuanyuana/pingtai/commit/ed3be03d1dc7d864cecd894b36565bb239d9f38d) 新增 GitHub 模拟推送桌面客户端，支持 Jenkins 后台启动和钉钉报告跟踪
- [8a109be](https://github.com/shixuanyuana/pingtai/commit/8a109bed0e8cca1685c8372db8449fcc200286e0) 独立保存云端平台入口、Jenkins 队列与 Linux 报告适配
## 从 SSH 隧道到公网 HTTPS（准备阶段）

原来的 19000 是电脑上的隧道入口。早期模板计划由 Caddy 处理 HTTPS 和登录，平台与 Jenkins 仍监听回环地址。操作员能调用业务接口，报告读者只能下载单独审核发布的文件。这样可以分享报告，又不用分享测试账号。这套分级访问方案仍为备选。

[部署说明](public-access/README.md)讲解上线与回退。[网关模板](public-access/Caddyfile)负责认证和转发。[验证脚本](public-access/check_gateway.py)用临时账号与模拟服务检查访问边界。验证脚本通过只代表配置符合预期，正式上线还要通过外部网络验收。

## 2026-12-25 云端 IP 管理入口

[查看实际部署步骤、配置和故障排查](public-access/IP-DEPLOYMENT.md)

本次实际上线使用 Ubuntu nginx-core 和 Certbot 的 IP 证书。此前的 Caddy 域名配置和报告读者角色仍是备选模板。内部操作员从桌面双击「复制云端平台登录密码.cmd」，在使用指南中的 HTTPS 地址输入 operator 并粘贴密码。此账号有正式环境操作权限，请勿共享。SSH 隧道仍可使用，Jenkins 保持私有。

运维检查可用 nginx -t、systemctl status nginx megashot-cert.timer 和 journalctl -u megashot-cert.service。证书每六小时检查一次，续期时临时使用 80，成功后重载 Nginx。停用公网入口可在该独立实例执行 sudo systemctl disable --now nginx megashot-cert.timer。验证时未登录返回 401，登录后首页、环境和用例列表返回 200，证书续期演练通过。未触发业务测试。
