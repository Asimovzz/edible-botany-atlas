# 舌尖上的植物学 · 食植图鉴

面向手机使用的食用植物图鉴和观察标本册课程作品。在线体验：[ediblebotany.icu](https://ediblebotany.icu/)。

## 功能

- 128 张食用植物知识卡，按名称、别名、专题、科和食用部位搜索筛选
- 对照植物卡片，收藏条目
- 拍照或从相册选图，识别植物，也可跳过识别手动记录
- 记录观察照片和笔记，管理个人标本，并分享至班级展厅
- 支持手机触屏浏览，可添加到支持的移动浏览器主屏

## 本地运行

需要 Python 3.11 或更新版本，以及 Node.js 和 npm。首次安装依赖并构建前端，在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe scripts/serve.py --open
```

启动后访问 <http://127.0.0.1:8000/>。Windows 也可双击 `启动图鉴.cmd`，需要在本机配置识图时运行 `填写API并测试.cmd`。Linux 或 macOS 可使用 `.venv/bin/python scripts/serve.py` 启动服务。

## 测试

运行后端回归测试：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests/backend
```

## 项目结构

| 目录或文件 | 用途 |
| --- | --- |
| `backend/` | FastAPI 接口、植物识别、观察标本与 SQLite 数据存储 |
| `frontend/src/` | React 与 TypeScript 手机网页界面 |
| `frontend/public/images/` | 网页使用的植物插画与主题图片 |
| `content/plants.json` | 植物名称、别名、知识卡和课程来源信息 |
| `deploy/tencent/` | 腾讯云 Ubuntu 的 systemd 与 Nginx 配置 |
| `tests/` | 后端接口与浏览器流程测试 |
| `scripts/serve.py` | 本地启动入口 |

## 部署说明

腾讯云部署配置见 [`deploy/tencent/README.md`](deploy/tencent/README.md)。生产环境将应用限制在本机回环地址，由 Nginx 提供网站服务和 HTTPS。识图密钥由服务器管理员单独配置，运行数据和用户照片保存在项目目录之外。
