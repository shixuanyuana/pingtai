# 云端平台公网接入准备

本页是未上线的 Caddy 域名模板。实际运行的公网 IP 网关见 [Nginx 部署记录](IP-DEPLOYMENT.md)。现有 SSH 入口和 Windows 本地版保持原样。

## 先理解访问路径

同事浏览器 → HTTPS 443 → Caddy 校验账号 → 云端平台 127.0.0.1:8000。平台仍只监听本机。Caddy 把校验过来源的请求转成平台已有的本机格式，不向应用传递公网登录凭据。Jenkins 的 18080 和应用的 8000 不对公网开放。

| 身份 | 入口 | 权限 |
| --- | --- | --- |
| 操作员 | 域名首页 | 平台全部功能，包括正式环境、账号配置、写入、删除和触发云端冒烟。仅给可信维护人 |
| 报告读者 | /shared/文件名.pdf 等完整链接 | 仅可下载单独发布的文件，不能进入平台。所有读者共享同一批文件 |

两类账号使用不同用户名和独立随机长密码。HTTP Basic 登录由浏览器缓存，公用电脑请用隐私窗口，用后关闭全部隐私窗口。它不提供多因素认证和应用内逐人审计。上线前应结合团队要求配置访问限速或公司统一认证。不要把操作员账号发给只看报告的人。

## 有域名后再做

1. 确认北京实例的备案和接入资格，核对 [阿里云使用限制](https://help.aliyun.com/zh/simple-application-server/product-overview/usage-notes)。购买时长含续费要达到 3 个月才能申请这类实例的备案服务号。先核对资格，再决定是否续费。
2. 使用独立子域名，将 A 记录指向服务器公网 IP。没有配置 IPv6 时不要设置 AAAA。按 [Caddy 官方安装说明](https://caddyserver.com/docs/install) 安装，核对 80、443 端口现有服务，备份现有配置。有其他站点时合并站点块，保留原站点。只给 Web 入口开放必要的 80 和 443，保留原 SSH 管理规则。
3. 把模板中所有 qa.example.invalid 换成同一个全小写完整域名，不带协议和路径。Caddy 负责 [HTTPS 证书签发和续期](https://caddyserver.com/docs/automatic-https)。未成功签发时不要用明文登录。
4. 在 Ubuntu 创建账号文件和报告目录。以下命令按 Caddy 官方服务用户 caddy 编写。

~~~bash
sudo install -d -m 0750 -o root -g caddy /etc/caddy/megashot /srv/megashot-public
sudo touch /etc/caddy/megashot/{operators,readers}
sudo chown root:caddy /etc/caddy/megashot/{operators,readers}
sudo chmod 0640 /etc/caddy/megashot/{operators,readers}
caddy hash-password
sudoedit /etc/caddy/megashot/operators /etc/caddy/megashot/readers
~~~

每人单独运行一次 hash-password，交互输入密码。按 [basic_auth 格式](https://caddyserver.com/docs/caddyfile/directives/basic_auth) 每行填写用户名、空格和完整 bcrypt 哈希。两个文件都要存在，至少配置一位操作员。只在服务器保存这些文件，禁止提交到仓库。撤销权限时移除对应行，校验后重载。

5. 将改好域名的站点块放入 /etc/caddy/Caddyfile，在服务器上执行以下检查。校验失败时停止发布。

~~~bash
sudo -u caddy caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
sudo systemctl reload caddy
sudo systemctl is-active caddy megashot megashot-ci
~~~

6. 用外部网络确认 HTTPS 证书有效、未登录首页返回 401、读者无法进入首页、操作员能进入云端首页。用无敏感数据的样例验证下载。不要通过触发真实任务来验证访问权限。

## 发布报告和回退

先核对报告内容并脱敏，尤其注意请求头、响应、凭证和个人信息。只复制审核通过的普通文件到 /srv/megashot-public，文件名主体限英文字母、数字、下划线和连字符，扩展名为小写 pdf、xlsx、zip。禁止使用软链接或直接映射整个 data 目录。例如发布 smoke-001.pdf 后，把 https://qa.example.invalid/shared/smoke-001.pdf 换成实际域名后分享。钉钉不会自动发布这些文件。撤回时将文件移出该目录。

若公网访问异常，恢复备份配置并校验、重载 Caddy。独占的新增网关也可以直接停用。通过原桌面快捷方式访问云端，或在 Windows 本地稳定版运行 py .\run.py。两套环境的数据各自独立。

## 在开发机复查

在此目录运行 python check_gateway.py /path/to/caddy。脚本生成临时账号并校验模板，在回环地址上使用模拟后端检查访问权限。不会连接云服务器、签发公网证书或执行业务用例。

## 不买域名能否用 IP

技术上可以。北京实例对外提供互联网信息服务前，需要向接入商确认纯 IP 备案和接入条件。[阿里云备案说明](https://help.aliyun.com/zh/icp-filing/basic-icp-service/support/not-for-the-record-shall-not-provide-non-operational-internet-information-services)也涵盖仅通过 IP 访问的网站。

此模板默认使用域名。若改用固定公网 IP，需同步修改站点地址和允许的 Origin，配置包含该 IP 的受信任证书、自动续期与重载，并从外部浏览器验收。仅替换域名不能保证证书受信任。[Let’s Encrypt 的 IP 证书](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability)有效期为 160 小时。当前公网 IP 入口由 Nginx 独立提供。
