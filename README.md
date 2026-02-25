# 📖 Word Fog 单词迷雾

> 一个前后端分离的英语生词学习系统：**iOS 快捷指令** 捕获 → **FastAPI + LLM** 处理 → **Notion** 复习

---

## 快速开始

### 1. 安装依赖

```bash
cd /Users/shoukami/Desktop/English
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，填入你的真实 Key：

| 变量 | 说明 |
|------|------|
| `NOTION_API_KEY` | 在 [My Integrations](https://www.notion.so/my-integrations) 创建 Internal Integration 获取 |
| `NOTION_PARENT_PAGE_ID` | 在 Notion 中创建一个空白页面，从 URL 中提取 Page ID（32位十六进制）|
| `LLM_API_KEY` | 你的 LLM API Key（OpenAI / Gemini / 其他兼容平台）|
| `LLM_MODEL` | 模型名，如 `gpt-4o`、`gemini-2.0-flash` |
| `LLM_BASE_URL` | API 端点，如 `https://api.openai.com/v1` |

> **获取 Notion Page ID**：打开页面 → 右上角 `...` → `Copy link`，URL 格式为  
> `https://www.notion.so/Your-Page-Title-<32位ID>?...`  
> 其中 32 位十六进制字符串就是 Page ID。

> **重要**：记得把 Notion 页面**分享**给你的 Integration！  
> 页面右上角 `...` → `Connections` → 添加你的 Integration。

### 3. 启动服务

```bash
source .venv/bin/activate
python main.py
```

首次启动会自动在你指定的 Notion 页面下创建 `📖 Word Fog` 数据库。

启动后访问 http://localhost:8000/docs 可查看交互式 API 文档。

### 4. 测试 API

```bash
curl -X POST http://localhost:8000/capture \
  -H "Content-Type: application/json" \
  -d '{"word": "ephemeral", "guess": "短暂的"}'
```

---

## iOS 快捷指令配置

在 iPhone 上打开 **快捷指令** App，新建一个快捷指令，按以下步骤配置：

### 步骤一览

| # | 操作 | 配置 |
|---|------|------|
| 1 | **Ask for Input** | Prompt: `📝 输入生词`，Type: Text |
| 2 | **Set Variable** | Name: `word`, Value: (步骤1的结果) |
| 3 | **Ask for Input** | Prompt: `🤔 你觉得它是什么意思？`，Type: Text |
| 4 | **Set Variable** | Name: `guess`, Value: (步骤3的结果) |
| 5 | **Get Contents of URL** | URL: `http://<你的电脑IP>:8000/capture` |
|   | | Method: **POST** |
|   | | Headers: `Content-Type: application/json` |
|   | | Request Body: JSON |
|   | | - `word` → Variable `word` |
|   | | - `guess` → Variable `guess` |
| 6 | **Get Dictionary Value** | Key: `status` from (步骤5的结果) |
| 7 | **If** | (步骤6) is `ok` |
| 8 | **Show Notification** | `✅ 已捕获！` |
| 9 | **Otherwise** |  |
| 10 | **Show Notification** | `❌ 捕获失败，请检查网络` |
| 11 | **End If** |  |

### 进阶：从 Share Sheet 捕获上下文

你也可以设置快捷指令接受 **Share Sheet** 输入（文本），这样：
1. 在任意 App 中选中一段文字
2. 点分享 → 选你的快捷指令
3. 选中的文字自动作为 `context` 传入

在步骤 5 的 JSON Body 中增加 `context` 字段，值为 **Shortcut Input**。

### 网络访问

- **局域网**：手机和电脑在同一 WiFi 下，使用电脑的局域网 IP (如 `192.168.x.x`)
- **公网**：使用 ngrok、Cloudflare Tunnel 等工具穿透内网
  ```bash
  # ngrok 示例
  ngrok http 8000
  ```
  然后把生成的公网 URL 填入快捷指令。

---

## Notion 复习体验

数据库创建后，建议配置 **Gallery View**：

1. 打开 `📖 Word Fog` 数据库
2. 点击视图切换 → **Gallery**
3. 设置 Card Preview 为 **None**（纯文字卡片更清爽）
4. Card Content 显示 `Level 1 Fog` + `Review Status`
5. 按 `Capture Date` 降序排列

### 复习流程

1. 📱 打开 Notion iOS App → 进入 Gallery View
2. 🌫️ 看到卡片上的 Level 1 轻雾提示
3. 🧠 尝试回忆单词含义
4. 👆 点击卡片，依次查看 Level 2 → Level 3
5. 🔗 点击 Synonyms Relation 跳转到近义词页面
6. ✅ 掌握后将 Review Status 改为 `✅ Mastered`

---

## API 文档

启动后访问：
- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

### `POST /capture`

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `word` | string | ✅ | 目标单词 |
| `guess` | string | ✅ | 你的猜测 |
| `context` | string | ❌ | 遇到单词时的上下文 |

### 响应示例

```json
{
  "status": "ok",
  "word": "ephemeral",
  "guess_accuracy": "correct",
  "notion_url": "https://www.notion.so/...",
  "synonyms_linked": ["transient"],
  "synonyms_unlinked": ["fleeting", "momentary", "brief"]
}
```
