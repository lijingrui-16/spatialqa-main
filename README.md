# SpatialQA

SpatialQA 是城市级空间数据问答 API 服务。

本文档只保留 Demo 联调最需要的内容：接口地址、请求格式、响应格式、可直接执行的示例。

## 启动服务

```bash
cd X-Workspace/SpatialQA
pip install -e .
python -m spatialqa.server
```

默认地址：`http://localhost:8000`

## Authentication

`/chat` 接口需要 Bearer Token 鉴权，通过 `Authorization` header 传递：

```bash
curl -s http://localhost:8000/chat \
  -H 'Authorization: Bearer polly-spatial-xxxxx' \
  -H 'Content-Type: application/json' \
  -d '{"message": "全市200米以上的楼有哪些"}'
```

API Key 通过 `.env` 中的 `SPATIALQA_API_KEY` 配置。留空则关闭鉴权（本地开发模式）。

公开端点（无需鉴权）：`/`、`/health`、`/docs`（Swagger UI）、`/redoc`。

**前端 UI 入口方式：**
- 弹窗输入（推荐）：访问 `/` 后发送消息时自动弹窗
- URL 参数（仅限首次设置）：`/?token=polly-spatial-xxxxx`

> ⚠️ URL 参数中的 token 会出现在 Nginx access log 和浏览器历史中，**仅建议首次设置使用**。生产环境请通过弹窗输入。

## API 一览

- `GET /health`：健康检查
- `POST /chat`：问答主接口（同步 JSON 返回）
- `POST /chat` + `stream=true`：SSE 事件流返回（Demo 阶段为“假流式”，先算完再分块推送）

---

## 1) 健康检查

### 请求

```bash
curl -s http://localhost:8000/health
```

### 响应

```json
{
	"status": "ok"
}
```

---

## 2) Chat（同步模式）

### Endpoint

`POST /chat`

### Request Body

```json
{
	"message": "全市200米以上的楼有哪些",
	"session_id": null,
	"stream": false
}
```

### 字段说明

- `message` (string, required): 用户自然语言问题
- `session_id` (string|null, optional): 多轮对话会话 ID。首次可不传，后续沿用返回值
- `stream` (bool, optional): 是否走 SSE。默认 `false`

### Response Body

```json
{
	"answer": "共查询到 ...",
	"chart_option": {
		"xAxis": {},
		"yAxis": {},
		"series": []
	},
	"geojson": {
		"type": "FeatureCollection",
		"features": []
	},
	"scene_control": [
		{
			"action": "highlight",
			"params": {}
		}
	],
	"ui_actions": null,
	"session_id": "sess_xxx",
	"tool_calls": [
		{
			"id": "call_xxx",
			"name": "query_buildings",
			"arguments": {
				"min_height": 200
			}
		}
	],
	"tool_results": [
		{
			"tool": "query_buildings",
			"count": 8,
			"data": []
		}
	]
}
```

### curl 示例（首轮）

```bash
curl -s http://localhost:8000/chat \
	-H 'Authorization: Bearer polly-spatial-xxxxx' \
	-H 'Content-Type: application/json' \
	-d '{
		"message": "五大投资区域开发完成度排名"
	}'
```

### curl 示例（多轮追问）

先拿到上一步返回的 `session_id`，再继续问：

```bash
curl -s http://localhost:8000/chat \
	-H 'Authorization: Bearer polly-spatial-xxxxx' \
	-H 'Content-Type: application/json' \
	-d '{
		"message": "刚才那个结果，按区域分组看看",
		"session_id": "sess_xxx"
	}'
```

---

## 3) Chat（SSE 模式）

### Endpoint

`POST /chat` with `stream=true`

### 请求示例

```bash
curl -N http://localhost:8000/chat \
	-H 'Authorization: Bearer polly-spatial-xxxxx' \
	-H 'Content-Type: application/json' \
	-d '{
		"message": "距公交站400米外的住宅区有哪些",
		"stream": true
	}'
```

### 事件类型

- `tool_call`: 工具调用信息
- `answer`: 回答文本分片
- `chart`: 图表 JSON
- `geojson`: 地理数据
- `scene_control`: 场景控制指令
- `done`: 完成事件（含 `session_id`）

---

## 4) 常见联调约定

- `chart_option`/`geojson` 可能为 `null`（并非每个问题都返回）
- `scene_control` 总是数组，可能为空
- 多轮必须复用 `session_id`
- 若仅做 Demo 回归，建议先跑：

```bash
pytest tests/ -q
```

## License

Proprietary — 飞渡科技项目交付物
