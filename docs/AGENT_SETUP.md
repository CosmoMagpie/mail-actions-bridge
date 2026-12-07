# 给其他 Agent 的部署说明

目标：在仓库所有者明确要求下，将项目部署到其本人拥有的独立 GitHub **私有个人仓库**。组织仓库需要额外的权限设计，当前不受支持。不要读取、打印、复制或索取用户邮箱密码和其他项目的私钥；不要替用户确认或发送真实邮件。

## 前提

- GitHub CLI 已安装并已由仓库所有者登录；CLI 需能访问并管理目标仓库的 Secrets、Actions 变量及 Issues。由用户确认创建或写入 GitHub 仓库。
- Python 3.10+，运行 `python -m pip install -r requirements.txt`。目标仓库默认分支使用 `main`。
- 目标仓库为该登录用户拥有的私有个人仓库，代码已复制到仓库工作目录，不能复用原仓库的私钥或现成 `public_key.pem`。

源码分享仓库只提供代码，不含可用的邮箱配置或加密公钥。先将源码复制到用户自己的工作目录；让 GitHub CLI 创建一个新的私有个人仓库，默认分支为 `main`，并将代码推送到该仓库。然后在该工作目录运行下面的初始化命令，提交并推送新生成的公钥。不要在公开源码仓库中配置 Secrets 或邮件任务。

## 初始化独立实例

在新仓库工作目录执行（将 `OWNER/REPO` 换成明确的目标）：

```text
python scripts/init_private_instance.py --repo OWNER/REPO
```

脚本核验私有性和所有者，发现已有桥梁私钥、关键配置或控制 Issue 时停止，不覆盖。它在内存生成新的密钥对，将私钥直接交给 GitHub CLI 写入目标仓库 Actions Secret，仅将公钥写入当前工作目录。随后创建并关闭总开关 Issue，设置 `BRIDGE_CONTROL_ISSUE` 和默认关闭的 `BRIDGE_AUTO_ENABLED=false`。如中途失败，不要反复强行运行；检查已创建的 Secret、Issue 和变量，再由仓库所有者决定如何恢复。

检查本地差异：公开提交的是代码和新公钥，绝不包含密码、私钥、邮件、附件或令牌。经仓库所有者授权后将代码与 `public_key.pem` 推送到新仓库 `main`。确认 Actions 有效，GitHub App 只授予目标私有仓库所需权限。

## 邮箱配置和验证

请用户自行在目标仓库 Secrets 中填写 `TSINGHUA_MAIL_USER`、`TSINGHUA_MAIL_PASSWORD`；QQ 邮箱填写 `QQ_MAIL_USER`、`QQ_MAIL_PASSWORD`；Gmail 主账号填写 `GMAIL_PRIMARY_USER`、`GMAIL_PRIMARY_PASSWORD`，备用账号填写 `GMAIL_SECONDARY_USER`、`GMAIL_SECONDARY_PASSWORD`。Gmail 密码需由对应用户开启两步验证后自行生成应用专用密码。不要索取或输出密码。不需要的账号可省略；新增账号的一半配置不会影响已有完整账号。密钥输入和实际邮件发信分别需要用户同意。

未指定发件人时使用主 Gmail；其他账号须由用户显式指定。Agent 应从用户处确定实际完整邮箱地址并在确认前展示，用该地址生成加密草稿与摘要。仓库 Secret 不提供读取明文的接口。参见 README 中的调用方式。使用 Gmail SMTP 不要求 Agent 安装 Gmail 插件；客户端仍需要执行加密及访问私有 GitHub 仓库的能力。IMAP 读取、搜索和回复尚未实现。

`Gmail SMTP and IMAP connectivity probe` 不携带凭据；`Gmail primary SMTP authentication check`、`Gmail secondary SMTP authentication check` 分别验证对应账号的 SMTP 登录，均不发邮件。

运行单元测试以及不携带邮箱凭据的 `Automatic mode safety tests`、TLS 探测；邮箱持有人完成授权后可手动运行对应的 SMTP 登录检查，此检查不发送邮件。完成无凭据验证后，明确告知用户自动模式的身份边界，只有在用户授权后才打开控制 Issue 或设置 `BRIDGE_AUTO_ENABLED=true`。默认额度可用 `BRIDGE_PER_DAY`（1–100）与 `BRIDGE_PER_MINUTE`（1–10）调整。

自动模式通过两个独立步骤创建加密 Issue 和提交匹配摘要的确认评论，但 GitHub 无法独立证明评论之前的人类聊天确认。客户端能否在手机上生成加密载荷取决于 Agent 是否具备执行 Python/加密操作的能力，应实际验证；不能把这个能力写成无条件可用。附件密文会保存在私有 Git 对象中。每封真实邮件先在聊天中展示完整内容及附件，获得用户明确确认后才提交；发送结果不确定时不自动重试。

## 排查

- 若总开关失效，核对 `BRIDGE_CONTROL_ISSUE` 指向由仓库所有者创建、标题精确为 `[mail-bridge-control]` 的 Issue；关闭代表暂停所有发信。
- 若新部署测试失败，检查 Actions 的 `GITHUB_REPOSITORY` 和 `GITHUB_REPOSITORY_OWNER_ID`、`main` 默认分支以及 GitHub App 对该私有仓库的授权。
- 邮件服务商可能限制来自 GitHub Runner 的客户端或地址；TLS 连接通过不等于授权登录或投递通过。
- 任务和额度引用 `bridge-claimed/`、`bridge-quota/` 是持久化记录，不要随意删除或覆写。
