# 腾讯云公网部署

此目录保存腾讯云 Ubuntu 服务器使用的 systemd 和 Nginx 配置。服务仅在本机 `127.0.0.1:8000` 监听，Nginx 负责域名入口和 HTTPS。

部署包只包含程序、课程内容和构建后的网页，不包含本机 `data/`、数据库、用户照片、二维码或 Windows DPAPI 凭据。

公网前置条件是 DNS A 记录指向服务器公网 IPv4，腾讯云实例防火墙允许 TCP 80/443，且大陆服务器已完成 ICP 备案。识图 API 路径在 Nginx 侧按来源 IP 限制为每分钟 6 次并允许短时突发 2 次。

## 识图密钥

照片识别使用百炼 DashScope 的 `DASHSCOPE_API_KEY`，当前调用 `qwen3.8-max`，需要在百炼北京地域拥有对应模型权限。Qwen Image 绘图 API 凭据不一定适用于照片识别。

首次部署不复制已有机器上的密钥。管理员应通过安全的远程管理流程将 `DASHSCOPE_API_KEY` 配置到服务器的 `/etc/edible-botany/recognition.env`，将文件设为 root 所有且权限 `0600`，再重启 `edible-botany.service`。可以先执行不上传照片的纯文本模型连通性验证。不要把密钥写入项目文件、Git、命令行参数或聊天记录。

## HTTPS

Nginx 站点配置先以 HTTP 方式启动，待 DNS、云防火墙 80/443 端口和备案状态确认后，再用 Certbot 为 `ediblebotany.icu` 与 `www.ediblebotany.icu` 申请证书并启用 HTTPS 重定向。当前证书注册使用不填写邮箱的模式，Certbot 定时器仍负责自动续期，但不会发送到期提醒邮件。
