# 云端自动化平台如何通过公网 IP 登录

2026-12-25 部署记录 · Ubuntu 22.04 · Git 分支 `codex/cloud`

**日常使用** 打开桌面《云端自动化平台公网使用说明》中的 HTTPS 网址，双击「复制云端平台登录密码.cmd」，在浏览器输入操作员账号并粘贴密码。只要服务器在线，就不需要启动本地 Python、Jenkins 或 SSH 隧道。复制工具依赖原 Windows 账号加密保存的凭据，单独复制脚本到其他电脑无效。

## 一次访问经过哪些地方

~~~text
浏览器 → https://公网IPv4/ → Nginx 443 → 云端 FastAPI 127.0.0.1:8000
                                    ↓
                            校验账号、来源和请求频率
~~~

| 组件 | 实际作用 |
| --- | --- |
| Nginx | 接收 HTTPS，检查登录、Host 和 Origin。校验通过后清除网关凭据，按应用已有的本机地址转发 |
| Certbot | 向 Let's Encrypt 申请公网 IP 证书，验证时短暂监听 80 |
| systemd | 管理网关、平台、Jenkins 和证书检查任务，重启后自动启动 |
| SSH 隧道 | 保留云端平台备用入口 19000 和 Jenkins 管理入口 19080 |

云端的 8000 和 18080 都只监听回环地址。电脑上的 8000 是独立本地版。两个平台仍可能使用同一上游业务账号，切换前先确认另一边没有正在执行的写入任务。

**权限范围** 当前只给内部操作员使用，登录后可操作正式环境。不要把账号或复制工具当作报告链接发给同事。另一个 [Caddy 模板](README.md) 中的只读账号与共享下载目录尚未部署。

## 怎样搭建

以下步骤说明如何在已有云端平台的专用服务器上增加公网入口。线上已完成，不要重复申请证书或覆盖现有配置。实际 IP、口令、哈希、私钥和 Windows 凭据文件均不入库。

### 1. 确认基础服务

通过云控制台进入服务器。部署时临时授权了限时 SSH 密钥，完成后已撤销。以下命令在 Ubuntu 上运行。

~~~bash
systemctl is-active megashot megashot-ci
sudo ss -lnt | grep -E ':(80|443|8000|18080) '
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/
~~~

先确认平台返回 200，80 和 443 没有被其他站点占用。云防火墙需要允许 443 和证书验证用的 80。不要直接开放 8000 和 18080。新实例应核对[接入商的备案说明](https://help.aliyun.com/zh/icp-filing/basic-icp-service/support/not-for-the-record-shall-not-provide-non-operational-internet-information-services)。

### 2. 申请 IP 证书

在独立虚拟环境安装 Certbot，避免改变业务项目依赖。本次版本为 5.11.0。按 [Let's Encrypt 的 IP 证书说明](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)选择短期证书，使用 standalone 模式应答验证。首次运行需要按提示确认协议。

~~~bash
read -r -p '服务器公网 IPv4: ' PUBLIC_IP
sudo python3 -m venv /opt/megashot-cert
sudo /opt/megashot-cert/bin/pip install 'certbot==5.11.0'
sudo /opt/megashot-cert/bin/certbot certonly --standalone \
  --preferred-profile shortlived --ip-address "$PUBLIC_IP" --cert-name megashot-ip
~~~

证书和私钥保存在 `/etc/letsencrypt/live/megashot-ip/`。更换公网 IP 后要为新地址重新签发，并同步更新网关。

### 3. 安装网关和独立账号

本次轻量包不支持 `limit_req_zone`，最终使用 `nginx-core`。新机器安装时应避免默认站点占用 80。下面只适用于未安装 Nginx 的专用实例。

~~~bash
sudo systemctl mask --runtime nginx.service
sudo apt-get install nginx-core
sudo systemctl unmask --runtime nginx.service
if test -L /etc/nginx/sites-enabled/default; then
  sudo mv /etc/nginx/sites-enabled/default /etc/nginx/default.disabled
fi
~~~

网关使用 HTTP Basic 登录，仅通过 HTTPS 访问。服务器文件 `/etc/nginx/megashot.users` 每行是用户名、冒号和密码哈希。本次使用 OpenSSL 的 SHA-512 crypt，文件属主为 root、属组为 www-data、权限为 0640。以下示例仅用于首次创建，交互输入独立强密码，避免写入命令历史。

~~~bash
sudo bash -ec '
  set -C
  umask 077
  hash=$(openssl passwd -6)
  printf "operator:%s\n" "$hash" > /etc/nginx/megashot.users
  chown root:www-data /etc/nginx/megashot.users
  chmod 0640 /etc/nginx/megashot.users
'
~~~

将以下配置保存到 `/etc/nginx/sites-available/megashot`。把示例地址 192.0.2.10 全部换成实际公网 IP，正则中的点保留 `[.]` 写法。来源检查在转发前完成，避免第三方网页借用浏览器保存的账号提交写请求。

~~~nginx
limit_req_zone $binary_remote_addr zone=qa:1m rate=20r/s;
map "$request_method:$http_origin" $qa_denied {
    default 1;
    ~^(GET|HEAD):$ 0;
    ~^(GET|HEAD|POST|PUT|PATCH|DELETE):https://192[.]0[.]2[.]10$ 0;
}
server {
    listen 443 ssl default_server;
    server_name 192.0.2.10;
    ssl_certificate /etc/letsencrypt/live/megashot-ip/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/megashot-ip/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    if ($host != 192.0.2.10) { return 403; }
    if ($qa_denied) { return 403; }
    auth_basic "Megashot Internal";
    auth_basic_user_file /etc/nginx/megashot.users;
    auth_delay 500ms;
    limit_req zone=qa burst=80 nodelay;
    limit_req_status 429;
    server_tokens off;
    access_log off;
    add_header Cache-Control "private, no-store" always;
    add_header X-Frame-Options SAMEORIGIN always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy no-referrer always;
    location ~ ^/(docs|redoc|openapi[.]json|jenkins)(/|$) { return 404; }
    location / {
        client_max_body_size 25m;
        proxy_read_timeout 600s;
        proxy_set_header Host 127.0.0.1:8000;
        proxy_set_header Origin http://127.0.0.1:8000;
        proxy_set_header Authorization "";
        proxy_set_header Proxy-Authorization "";
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto http;
        proxy_pass http://127.0.0.1:8000;
        proxy_redirect http://127.0.0.1:8000/ https://192.0.2.10/;
    }
}
~~~

~~~bash
sudo ln -s /etc/nginx/sites-available/megashot /etc/nginx/sites-enabled/megashot
sudo nginx -t && sudo systemctl enable --now nginx
~~~

已运行的网关更新配置时使用 `sudo nginx -t && sudo systemctl reload nginx`。

### 4. 自动续期

[IP 证书有效期为 160 小时](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability)。每 6 小时检查一次，到期前由 Certbot 判断是否续签。成功后重载 Nginx，让新连接使用新证书。

保存为 `/etc/systemd/system/megashot-cert.service`。

~~~ini
[Unit]
Description=Renew Megashot IP certificate
After=network-online.target
[Service]
Type=oneshot
ExecStart=/opt/megashot-cert/bin/certbot renew --quiet --cert-name megashot-ip --deploy-hook "/usr/bin/systemctl reload nginx"
~~~

保存为 `/etc/systemd/system/megashot-cert.timer`。

~~~ini
[Unit]
Description=Check Megashot certificate every six hours
[Timer]
OnCalendar=*-*-* 00,06,12,18:00:00
Persistent=true
RandomizedDelaySec=300
[Install]
WantedBy=timers.target
~~~

~~~bash
sudo systemctl daemon-reload
sudo systemctl enable --now megashot-cert.timer
systemctl list-timers megashot-cert.timer
sudo /opt/megashot-cert/bin/certbot renew --cert-name megashot-ip --dry-run \
  --no-random-sleep-on-renew --deploy-hook '/usr/bin/systemctl reload nginx' --run-deploy-hooks
~~~

## 如何验收和排障

在服务器以外的电脑上测试，使用实际公网地址，不跳过证书校验。以下是本次上线时的实测结果，未执行业务写入。

| 检查项 | 结果 | 怎么理解 |
| --- | --- | --- |
| 未登录访问首页和 /api/cases | 401 | 网关已响应，正在要求身份验证 |
| 登录后访问首页、/api/environments、/api/cases | 200 | 已确认云端首页标识和只读数据可加载 |
| /jenkins/ 和 /docs | 404 | 公网入口已屏蔽这两条路径 |
| 续期演练 | 通过 | 测试签发和重载成功，实际续期仍需查看日志 |

- **证书告警** 停止输入密码。检查公网 IP 是否变化、80 是否被占用，并用 `sudo journalctl -u megashot-cert.service -n 50` 查看续期记录。
- **403** 检查访问的 IP 和请求 Origin。**429** 降低请求频率。**502** 检查 `systemctl status megashot` 和服务器本机 8000。
- **紧急关闭公网** 仅在本项目独占网关时执行 `sudo systemctl disable --now nginx megashot-cert.timer`。原 SSH 入口与 Windows 本地版仍保留。重新开放前确认当前证书有效。

## Git 和部署的区别

云端目录使用 `codex/cloud`，本地稳定版使用 `main`。提交文档会更新 GitHub 记录，不会自动执行上述服务器命令。变更配置后先校验，再重载、从外网验收，最后同步记录实际结果。
