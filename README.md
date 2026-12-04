# 客服意图自动分拣台

客服人员将用户咨询文本输入分拣台，系统基于本地规则匹配和文本相似度计算自动预测意图分类，低置信度转人工复核，复核结果回流参与下一次匹配优化。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              业务模块配置（含词库验收报告）
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 咨询登记 | `inquiry` | 咨询记录 | 用户编号、咨询内容、咨询渠道 |
| 意图预测 | `intent_predict` | 预测结果 | 原始咨询、预测分类、置信度分数 |
| 人工复核 | `human_review` | 复核记录 | 原预测分类、人工判定、修正原因 |
| 意图分类 | `category` | 意图类别 | 类别名称、关键词集、优先级 |
| 关键词库 | `keyword_lib` | 关键词 | 关键词、所属类别、匹配权重 |
| 相似案例 | `similar_case` | 历史案例 | 参考咨询、参考分类、相似度分值 |
| 用户反馈 | `feedback` | 反馈记录 | 关联咨询、反馈类型、反馈日期 |
| 转接路由 | `routing` | 路由规则 | 意图类别、目标坐席、转接条件 |
| 模型统计 | `model_stats` | 统计指标 | 统计日期、总预测量、准确率 |
| 批量导入 | `batch_load` | 导入批次 | 数据来源、导入数量、导入日期 |
| 坐席管理 | `agent` | 坐席信息 | 坐席姓名、技能组、在线状态 |
| 升级报送 | `escalation` | 升级记录 | 咨询编号、升级原因、当前处理 |
| 应答模板 | `template_reply` | 话术模板 | 模板名称、适用类别、话术内容 |
| 响应时效 | `sla` | 时效记录 | 咨询编号、首次响应、解决时长 |
| 质检抽样 | `quality` | 质检记录 | 被检咨询、质检标准、抽检评分 |
| 知识条目 | `knowledge` | 知识库 | 条目标题、所属分类、内容摘要 |
| 标注工具 | `label_tool` | 标注数据 | 原始文本、标注类别、标注人员 |
| 阈值配置 | `threshold` | 配置参数 | 参数名称、当前阈值、生效时间 |
| 词库验收报告 | `word_acceptance` | 验收报告 | 词包名称、词包版本、来源、退款/到账范围、当前阶段 |

## 词库验收报告

售后词包不能直接交给其他班组：先在「词库验收报告」登记交换包，再由主管对照客户
原话分别试算退款、到账两个范围。试算只读线上词库，不改变原词条或优先级；只有
某个范围验收通过并单独上架后，线上关键词库才更新为词包版本。流程要点：

- 交换包每条词要能对照出词号、类别、出处和原权重。缺权重、缺出处或使用已停用
  类别的行只登记为排除行，不参与试算和发布。
- 退款与到账各自独立试算、验收和上架，退款不能借用同报告里到账的验收结论。
- 验收会冻结该范围“实际词条资格”作基线。待发布期间线上词条（例如退款使用的
  K9）被替换，该范围退回「须重新试算」，另一个范围的上架不受影响。
- 发布后写入生效证据（报告编号、词包版本、上架词条）；意图预测记录命中词号、
  命中来源和验收报告编号，旧预测的命中来源在发布后仍可回查。
- 同一词包的重复上传、授权恢复只登记同一来源，不改变上架状态；已撤回的上架不
  能通过重试、重复上传或授权恢复重新生效。

程序接口在 `/api/word_acceptance`：

| 接口 | 说明 |
| --- | --- |
| `POST /api/word_acceptance/packs` | 导入交换包（明细随请求体） |
| `GET /api/word_acceptance/{id}/scopes` | 查看退款/到账的可用范围与冲突 |
| `POST /api/word_acceptance/{id}/trial` | 用客户原话试算指定范围 |
| `POST /api/word_acceptance/{id}/accept` | 验收指定范围 |
| `POST /api/word_acceptance/{id}/publish` | 上架指定范围并写生效证据 |
| `POST /api/word_acceptance/{id}/cancel` | 撤回上架 |
| `POST /api/word_acceptance/{id}/restore` | 授权恢复（只登记同一来源） |
| `POST /api/word_acceptance/{id}/duplicate` | 重复上传（只登记同一来源） |
| `POST /api/word_acceptance/{id}/check` | 检查哪些范围可用、哪些须重新试算 |

共享工作台里也可以直接在「词库验收报告」登记：备注说明粘贴交换包明细 JSON 即
触发导入。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 工作台使用

分类器在本机用带标签的反馈样本构建 TF-IDF 向量，按余弦相似度寻找邻近样本。样本不足或类别分数接近时转人工复核，复核记录会进入后续预测。无需模型密钥。
